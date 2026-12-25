"""Unit tests for HI-Small ingestion, entity normalization, LPT partitioning, and chronological splitting."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
import yaml

from ml.data.download_manifest import compute_sha256, verify_raw_files
from ml.data.entity_index import (
    enrich_accounts_with_keys,
    enrich_transactions_with_keys,
    make_composite_account_key,
    normalize_bank_id,
)
from ml.data.partition import (
    CONSORTIUM_CLIENTS,
    attach_partition_ownership,
    compute_lpt_mapping,
    run_partition,
)
from ml.data.prepare_aml import prepare_aml
from ml.data.profile_hi_small import (
    load_raw_accounts_strict,
    load_raw_transactions_strict,
    profile_and_audit_tail,
)
from ml.data.split import (
    FORBIDDEN_LEAKAGE_COLUMNS,
    assign_split_labels,
    load_split_boundaries,
    run_chronological_split,
)

TX_HEADER = (
    "Timestamp,From Bank,Account,To Bank,Account,Amount Received,"
    "Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering"
)
ACC_HEADER = "Bank Name,Bank ID,Account Number,Entity ID,Entity Name"


def _write_synthetic_dataset(base_dir: Path) -> tuple[Path, Path, Path, Path]:
    raw_dir = base_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    tx_path = raw_dir / "HI-Small_Trans.csv"
    acc_path = raw_dir / "HI-Small_accounts.csv"
    pat_path = raw_dir / "HI-Small_Patterns.txt"

    tx_rows = [
        # Train (1-6 Sep)
        "2022/09/01 00:05,00010,00123,00020,00123,100.50,US Dollar,100.50,US Dollar,ACH,0",
        "2022/09/02 12:00,10,00123,000,00999,0.00012345,Bitcoin,0.00012345,Bitcoin,Bitcoin,1",
        "2022/09/03 08:30,00020,00456,00030,00789,250.00,Euro,260.00,US Dollar,Wire,0",
        "2022/09/04 14:15,00030,00789,00040,00321,500.00,US Dollar,500.00,US Dollar,Cash,1",
        "2022/09/05 18:00,00040,00321,00050,00654,75.00,US Dollar,75.00,US Dollar,Cheque,0",
        "2022/09/06 23:59,00050,00654,00010,00123,40.00,US Dollar,40.00,US Dollar,Credit Card,0",
        # Exact upper endpoint of train -> MUST go into val!
        "2022/09/07 00:00,00010,00123,00030,00789,120.00,US Dollar,120.00,US Dollar,ACH,1",
        "2022/09/08 10:00,00020,00456,00040,00321,80.00,US Dollar,80.00,US Dollar,ACH,0",
        # Exact upper endpoint of val -> MUST go into test!
        "2022/09/09 00:00,00030,00789,00010,00123,90.00,US Dollar,90.00,US Dollar,Wire,0",
        "2022/09/10 23:59,00040,00321,00020,00456,110.00,US Dollar,110.00,US Dollar,Wire,1",
        # Self-transfer inside test
        "2022/09/10 12:00,00010,00123,10,00123,15.00,US Dollar,15.00,US Dollar,Reinvestment,0",
        # Anomalous post-window tail (>= 2022-09-11)
        "2022/09/11 00:00,00010,00123,00020,00456,999.00,US Dollar,999.00,US Dollar,ACH,1",
        "2022/09/14 05:30,00030,00789,00040,00321,55.00,US Dollar,55.00,US Dollar,ACH,0",
    ]
    tx_path.write_text(TX_HEADER + "\n" + "\n".join(tx_rows) + "\n", encoding="utf-8")

    acc_rows = [
        "Bank Ten,00010,00123,E1,Alice Corp",
        "Bank Twenty,00020,00123,E1,Alice Corp",  # Same account string, different bank, shared Entity ID
        "Bank Zero,000,00999,E2,Bob LLC",
        "Bank Thirty,00030,00789,E3,Carol Ltd",
        "Bank Forty,00040,00321,E4,Dave Inc",
        "Bank Fifty,00050,00654,E5,Eve Org",
        "Bank Meta Only,00099,00001,E6,Meta Only Co",  # Metadata-only bank ID
    ]
    acc_path.write_text(ACC_HEADER + "\n" + "\n".join(acc_rows) + "\n", encoding="utf-8")

    pat_content = "\n".join(
        [
            "BEGIN LAUNDERING ATTEMPT - FAN-OUT: Max 2-degree Fan-Out",
            tx_rows[1],  # BTC high-precision row
            tx_rows[3],
            "END LAUNDERING ATTEMPT - FAN-OUT",
            "",
        ]
    )
    pat_path.write_text(pat_content, encoding="utf-8")

    pin_path = base_dir / "dataset_pin.yaml"
    pin_cfg = {
        "dataset_name": "IBM AML-Data HI-Small (synthetic fixture)",
        "synthetic_data": True,
        "files": {
            "transactions": {"path": str(tx_path), "sha256": compute_sha256(tx_path)},
            "accounts": {"path": str(acc_path), "sha256": compute_sha256(acc_path)},
            "patterns": {"path": str(pat_path), "sha256": compute_sha256(pat_path)},
        },
    }
    pin_path.write_text(yaml.safe_dump(pin_cfg), encoding="utf-8")
    return tx_path, acc_path, pat_path, pin_path


def test_normalize_bank_id_and_composite_keys() -> None:
    assert normalize_bank_id("00070") == "70"
    assert normalize_bank_id("  000  ") == "0"
    assert normalize_bank_id("0") == "0"
    assert normalize_bank_id("100") == "100"

    with pytest.raises(ValueError):
        normalize_bank_id("   ")

    # Account leading zeroes must NOT be stripped; same account across banks must stay distinct.
    k1 = make_composite_account_key("00010", "00123")
    k2 = make_composite_account_key("00020", "00123")
    assert k1 == "10::00123"
    assert k2 == "20::00123"
    assert k1 != k2
    assert make_composite_account_key("10", "00123") == k1


def test_positional_duplicate_header_and_string_ids(tmp_path: Path) -> None:
    tx_path, _, _, _ = _write_synthetic_dataset(tmp_path)
    tx_raw, audit = load_raw_transactions_strict(tx_path)

    assert audit["raw_header"][2] == "Account"
    assert audit["raw_header"][4] == "Account"
    assert "src_account" in tx_raw.columns
    assert "dst_account" in tx_raw.columns
    assert tx_raw["raw_from_bank"].dtype == pl.Utf8
    assert tx_raw["src_account"].dtype == pl.Utf8
    assert tx_raw["dst_account"].dtype == pl.Utf8
    assert tx_raw["src_account"][0] == "00123"
    assert tx_raw["raw_from_bank"][0] == "00010"


def test_header_mismatch_fails_loudly(tmp_path: Path) -> None:
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text("Wrong,Header,Columns\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected CSV header"):
        load_raw_transactions_strict(bad_csv)


def test_verify_raw_files_detects_hash_tampering(tmp_path: Path) -> None:
    tx_path, _, _, pin_path = _write_synthetic_dataset(tmp_path)
    tx_path.write_text(tx_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_raw_files(pin_config_path=pin_path, manifest_out_path=None)


def test_lpt_is_deterministic_and_target_independent(tmp_path: Path) -> None:
    tx_path, acc_path, _, _ = _write_synthetic_dataset(tmp_path)
    tx_raw, _ = load_raw_transactions_strict(tx_path)
    acc_raw, _ = load_raw_accounts_strict(acc_path)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    acc_keyed = enrich_accounts_with_keys(acc_raw)

    map_1 = compute_lpt_mapping(tx_keyed, accounts_keyed=acc_keyed)
    # Flip every label and verify mapping is completely identical.
    tx_flipped = tx_keyed.with_columns((1 - pl.col("is_laundering")).alias("is_laundering"))
    map_2 = compute_lpt_mapping(tx_flipped, accounts_keyed=acc_keyed)
    assert map_1.equals(map_2)
    # Zero-originating metadata-only bank "99" must still be mapped.
    assert "99" in map_1["normalized_bank_id"].to_list()
    assert "0" in map_1["normalized_bank_id"].to_list()


def test_partition_invariants_and_tail_audit(tmp_path: Path) -> None:
    tx_path, acc_path, _, _ = _write_synthetic_dataset(tmp_path)
    tx_raw, header_audit = load_raw_transactions_strict(tx_path)
    acc_raw, _ = load_raw_accounts_strict(acc_path)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    acc_keyed = enrich_accounts_with_keys(acc_raw)

    out_dir = tmp_path / "out"
    profile, tail_df = profile_and_audit_tail(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        header_audit=header_audit,
        tx_sha256="abc123",
        profile_out_path=out_dir / "dataset_profile.json",
        tail_out_path=out_dir / "tail_audit.parquet",
    )
    assert tail_df.height == 2
    assert profile["tail_audit"]["tail_positive_count"] == 1
    assert profile["entity_cardinalities"]["self_transfer_rows"] == 1

    tx_owned, acc_owned, manifest = run_partition(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        output_dir=out_dir,
    )
    assert manifest["invariants_passed"] is True
    assert all(manifest["invariant_checks"].values())
    assert tx_owned.height == tx_keyed.height
    assert acc_owned is not None and acc_owned.height == acc_keyed.height

    # Persisted mapping is reused deterministically on rerun.
    _, _, manifest_rerun = run_partition(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        output_dir=out_dir,
        force_repartition=False,
    )
    assert manifest_rerun["mapping_source"] == "persisted"
    assert (
        manifest_rerun["artifacts"]["source_bank_to_client_csv"]["sha256"]
        == manifest["artifacts"]["source_bank_to_client_csv"]["sha256"]
    )


def test_half_open_chronological_boundaries_and_no_leakage_columns(tmp_path: Path) -> None:
    tx_path, acc_path, _, _ = _write_synthetic_dataset(tmp_path)
    tx_raw, _ = load_raw_transactions_strict(tx_path)
    acc_raw, _ = load_raw_accounts_strict(acc_path)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    acc_keyed = enrich_accounts_with_keys(acc_raw)
    mapping_df = compute_lpt_mapping(tx_keyed, accounts_keyed=acc_keyed)
    tx_owned = attach_partition_ownership(tx_keyed, mapping_df)

    boundaries = load_split_boundaries(Path("configs/mlops_schedule.yaml"))
    labeled = assign_split_labels(tx_owned, boundaries)
    by_ts = {row[0]: row[1] for row in labeled.select(["raw_timestamp", "split"]).iter_rows()}

    assert by_ts["2022/09/06 23:59"] == "train"
    assert by_ts["2022/09/07 00:00"] == "val"  # Exact upper train bound goes to val
    assert by_ts["2022/09/08 10:00"] == "val"
    assert by_ts["2022/09/09 00:00"] == "test"  # Exact upper val bound goes to test
    assert by_ts["2022/09/10 23:59"] == "test"
    assert by_ts["2022/09/11 00:00"] == "tail_audit"

    out_dir = tmp_path / "split_out"
    split_manifest = run_chronological_split(tx_owned, output_dir=out_dir)
    assert split_manifest["reconciliation"]["rows_reconciled"] is True
    assert split_manifest["reconciliation"]["positives_reconciled"] is True

    # Ensure zero leakage columns in any bank split parquet.
    for client_id in CONSORTIUM_CLIENTS:
        for split_name in ("train", "val", "test"):
            df = pl.read_parquet(out_dir / f"{client_id}_{split_name}.parquet")
            assert not (set(df.columns) & FORBIDDEN_LEAKAGE_COLUMNS)


def test_end_to_end_prepare_aml_synthetic(tmp_path: Path) -> None:
    _, _, _, pin_path = _write_synthetic_dataset(tmp_path)
    out_dir = tmp_path / "artifacts_data"
    result = prepare_aml(pin_config=pin_path, output_dir=out_dir)

    assert result["download_manifest"]["all_verified"] is True
    assert result["partition_manifest"]["invariants_passed"] is True
    assert result["pattern_report"]["join_reconciliation"]["unmatched_entries"] == 0
    assert result["pattern_report"]["positive_label_reconciliation"]["positive_rows_without_pattern_membership"] == 3
    assert result["split_manifest"]["reconciliation"]["rows_reconciled"] is True

    for expected_file in (
        "download_manifest.json",
        "dataset_profile.json",
        "tail_audit.parquet",
        "entity_index.parquet",
        "source_bank_to_client.csv",
        "partition_run_summary.csv",
        "cross_consortium_matrix.csv",
        "partition_manifest.json",
        "partition_validation_report.json",
        "pattern_memberships.parquet",
        "pattern_reconciliation_report.json",
        "split_manifest.json",
    ):
        assert (out_dir / expected_file).exists(), f"Missing output artifact: {expected_file}"

    # Verify cross-consortium entity stats captured E1 across banks 10 and 20 if mapped differently.
    ent_stats = json.loads((out_dir / "entity_index_stats.json").read_text(encoding="utf-8"))
    assert ent_stats["multi_source_bank_entities"] == 1
    assert ent_stats["distinct_entity_ids"] == 6
