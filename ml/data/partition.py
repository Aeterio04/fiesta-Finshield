"""Deterministic target-independent LPT 4-bank partitioning and invariant auditor (PRD §3)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from ml.data.download_manifest import compute_sha256
from ml.data.entity_index import NORMALIZATION_VERSION

CONSORTIUM_CLIENTS = ["bank_A", "bank_B", "bank_C", "bank_D"]
LPT_ALGORITHM_VERSION = "lpt_originated_tx_count_lex_tiebreak_v1"
TIE_BREAK_POLICY = (
    "sort_by_desc_originated_tx_count_then_asc_normalized_bank_id;"
    "assign_to_min_accumulated_load_then_asc_client_index"
)


def _read_partition_seed(seeds_config_path: Path = Path("configs/seeds.yaml")) -> int:
    if not seeds_config_path.exists():
        return 42
    cfg = yaml.safe_load(seeds_config_path.read_text(encoding="utf-8")) or {}
    return int(cfg.get("components", {}).get("partition", cfg.get("primary_seed", 42)))


def compute_lpt_mapping(
    tx_keyed: pl.DataFrame,
    accounts_keyed: pl.DataFrame | None = None,
    clients: list[str] | None = None,
) -> pl.DataFrame:
    """Assign every normalized source bank ID deterministically via target-independent LPT.

    NOTE: Never reads is_laundering, entity_id, entity_name, or Patterns.txt.
    """
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    if len(client_list) < 2:
        raise ValueError("Consortium must contain at least 2 clients.")

    # Target-independent workload: originated transaction count by normalized From Bank.
    origin_counts = (
        tx_keyed.group_by("src_bank_norm")
        .len()
        .rename({"src_bank_norm": "normalized_bank_id", "len": "originated_tx_count"})
    )
    workload_map: dict[str, int] = {
        str(bank_id): int(cnt) for bank_id, cnt in origin_counts.iter_rows()
    }

    # Universe of bank IDs = union(From Bank, To Bank, accounts metadata Bank ID).
    all_bank_ids: set[str] = set(workload_map.keys())
    all_bank_ids.update(tx_keyed["dst_bank_norm"].unique().to_list())
    if accounts_keyed is not None:
        all_bank_ids.update(accounts_keyed["bank_id_norm"].unique().to_list())

    # Deterministic descending workload sort with lexicographical bank-ID tie-break.
    ordered_banks = sorted(all_bank_ids, key=lambda b: (-workload_map.get(b, 0), b))

    loads = [0 for _ in client_list]
    rows: list[dict[str, Any]] = []
    for bank_id in ordered_banks:
        weight = workload_map.get(bank_id, 0)
        best_idx = min(range(len(client_list)), key=lambda i: (loads[i], i))
        loads[best_idx] += weight
        rows.append(
            {
                "normalized_bank_id": bank_id,
                "client_id": client_list[best_idx],
                "originated_tx_count": weight,
            }
        )

    return pl.DataFrame(
        rows,
        schema={
            "normalized_bank_id": pl.Utf8,
            "client_id": pl.Utf8,
            "originated_tx_count": pl.Int64,
        },
    ).sort("normalized_bank_id")


def load_persisted_mapping(mapping_csv: Path) -> pl.DataFrame:
    """Load persisted source_bank_to_client.csv strictly preserving normalized_bank_id as Utf8."""
    df = pl.read_csv(
        mapping_csv,
        schema_overrides={
            "normalized_bank_id": pl.Utf8,
            "client_id": pl.Utf8,
            "originated_tx_count": pl.Int64,
        },
    )
    required = {"normalized_bank_id", "client_id"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Persisted mapping {mapping_csv} missing required columns: {sorted(missing)}")
    return df


def attach_partition_ownership(tx_keyed: pl.DataFrame, mapping_df: pl.DataFrame) -> pl.DataFrame:
    """Attach owner_client (From Bank) and dst_client (To Bank) without duplicating rows."""
    owner_map = mapping_df.select(
        [
            pl.col("normalized_bank_id").alias("src_bank_norm"),
            pl.col("client_id").alias("owner_client"),
        ]
    )
    dst_map = mapping_df.select(
        [
            pl.col("normalized_bank_id").alias("dst_bank_norm"),
            pl.col("client_id").alias("dst_client"),
        ]
    )
    out = tx_keyed.join(owner_map, on="src_bank_norm", how="left").join(
        dst_map, on="dst_bank_norm", how="left"
    )
    return out.with_columns((pl.col("owner_client") != pl.col("dst_client")).alias("is_cross_consortium"))


def compute_cross_consortium_matrix(
    tx_owned: pl.DataFrame,
    clients: list[str] | None = None,
) -> pl.DataFrame:
    """Compute source-client x destination-client transaction & laundering counts."""
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    agg = (
        tx_owned.group_by(["owner_client", "dst_client"])
        .agg(
            [
                pl.len().alias("transaction_count"),
                (pl.col("is_laundering") == 1).sum().cast(pl.Int64).alias("laundering_count"),
            ]
        )
    )
    grid = pl.DataFrame(
        [(src, dst) for src in client_list for dst in client_list],
        schema=["owner_client", "dst_client"],
        orient="row",
    )
    return (
        grid.join(agg, on=["owner_client", "dst_client"], how="left")
        .with_columns(
            [
                pl.col("transaction_count").fill_null(0).cast(pl.Int64),
                pl.col("laundering_count").fill_null(0).cast(pl.Int64),
            ]
        )
        .sort(["owner_client", "dst_client"])
    )


def compute_partition_run_summary(
    tx_owned: pl.DataFrame,
    mapping_df: pl.DataFrame,
    accounts_owned: pl.DataFrame | None = None,
    clients: list[str] | None = None,
) -> pl.DataFrame:
    """Build per-client summary table matching PRD §3.4."""
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    rows: list[dict[str, Any]] = []
    for client_id in client_list:
        n_banks = int(mapping_df.filter(pl.col("client_id") == client_id).height)
        sub = tx_owned.filter(pl.col("owner_client") == client_id)
        tx_cnt = int(sub.height)
        pos_cnt = int(sub.filter(pl.col("is_laundering") == 1).height)
        acc_cnt = (
            int(accounts_owned.filter(pl.col("owner_client") == client_id).height)
            if accounts_owned is not None
            else 0
        )
        rows.append(
            {
                "client_id": client_id,
                "assigned_source_bank_ids": n_banks,
                "owned_transaction_rows": tx_cnt,
                "laundering_positive_rows": pos_cnt,
                "laundering_prevalence": float(pos_cnt / tx_cnt) if tx_cnt > 0 else 0.0,
                "account_metadata_rows": acc_cnt,
            }
        )
    return pl.DataFrame(rows)


def validate_partition_invariants(
    tx_keyed: pl.DataFrame,
    tx_owned: pl.DataFrame,
    mapping_df: pl.DataFrame,
    matrix_df: pl.DataFrame,
    accounts_keyed: pl.DataFrame | None = None,
    accounts_owned: pl.DataFrame | None = None,
    clients: list[str] | None = None,
    mapping_sha256: str = "",
) -> dict[str, Any]:
    """Verify all 10 PRD §3.10 partition acceptance invariants."""
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    universe: set[str] = set(tx_keyed["src_bank_norm"].unique().to_list()) | set(
        tx_keyed["dst_bank_norm"].unique().to_list()
    )
    if accounts_keyed is not None:
        universe |= set(accounts_keyed["bank_id_norm"].unique().to_list())

    map_banks = mapping_df["normalized_bank_id"].to_list()
    map_bank_set = set(map_banks)
    map_clients_valid = set(mapping_df["client_id"].unique().to_list()).issubset(set(client_list))

    # Invariant 1: Every normalized bank ID appears exactly once in mapping.
    inv_1 = (
        len(map_banks) == len(map_bank_set)
        and universe.issubset(map_bank_set)
        and map_bank_set == universe
        and map_clients_valid
    )

    # Invariant 2: Every tx row maps to exactly one owner via src_bank_norm & resolves dst_client.
    inv_2 = (
        tx_owned.height == tx_keyed.height
        and tx_owned["owner_client"].null_count() == 0
        and tx_owned["dst_client"].null_count() == 0
    )

    # Invariant 3: No raw transaction row duplicated across client transaction partitions.
    seen_ids: set[int] = set()
    duplicate_across_clients = False
    client_row_sum = 0
    client_pos_sum = 0
    for c in client_list:
        part = tx_owned.filter(pl.col("owner_client") == c)
        ids = part["raw_row_id"].to_list()
        if len(ids) != len(set(ids)) or (seen_ids & set(ids)):
            duplicate_across_clients = True
        seen_ids.update(ids)
        client_row_sum += part.height
        client_pos_sum += int(part.filter(pl.col("is_laundering") == 1).height)
    inv_3 = not duplicate_across_clients

    # Invariant 4: Sum of client row counts == source row count.
    inv_4 = client_row_sum == tx_keyed.height

    # Invariant 5: Sum of client positive counts == source positive count.
    source_pos = int(tx_keyed.filter(pl.col("is_laundering") == 1).height)
    inv_5 = client_pos_sum == source_pos

    # Invariant 6: Every src/dst account resolves to a non-null composite account key.
    inv_6 = (
        tx_owned["src_entity_key"].null_count() == 0
        and tx_owned["dst_entity_key"].null_count() == 0
    )

    # Invariant 7: Account metadata assignment uses normalized Bank ID and preserves account strings.
    if accounts_keyed is not None and accounts_owned is not None:
        inv_7 = (
            accounts_owned.height == accounts_keyed.height
            and accounts_owned["owner_client"].null_count() == 0
            and accounts_owned["account_number"].dtype == pl.Utf8
            and accounts_owned["bank_id_norm"].dtype == pl.Utf8
        )
    else:
        inv_7 = True

    # Invariant 8: Recomputing LPT produces deterministic identical mapping (checked on generated or matching map).
    recomputed = compute_lpt_mapping(tx_keyed, accounts_keyed=accounts_keyed, clients=client_list)
    inv_8 = recomputed.select(["normalized_bank_id", "client_id"]).equals(
        mapping_df.sort("normalized_bank_id").select(["normalized_bank_id", "client_id"])
    )

    # Invariant 9: Recomputed cross-consortium matrix sums match source totals and stored matrix.
    recomputed_matrix = compute_cross_consortium_matrix(tx_owned, clients=client_list)
    inv_9 = (
        int(matrix_df["transaction_count"].sum()) == tx_keyed.height
        and int(matrix_df["laundering_count"].sum()) == source_pos
        and recomputed_matrix.equals(matrix_df.sort(["owner_client", "dst_client"]))
    )

    # Invariant 10: Mapping hash recorded for downstream lineage.
    inv_10 = bool(mapping_sha256)

    checks = {
        "inv_01_bank_id_bijection": inv_1,
        "inv_02_single_owner_per_tx": inv_2,
        "inv_03_no_duplicate_tx_across_clients": inv_3,
        "inv_04_row_count_conservation": inv_4,
        "inv_05_positive_label_conservation": inv_5,
        "inv_06_composite_account_key_resolution": inv_6,
        "inv_07_account_metadata_norm_and_string_preservation": inv_7,
        "inv_08_deterministic_lpt_reproducibility": inv_8,
        "inv_09_cross_consortium_matrix_reconciliation": inv_9,
        "inv_10_mapping_hash_present": inv_10,
    }
    all_passed = all(checks.values())
    return {
        "all_passed": all_passed,
        "checks": checks,
        "details": {
            "universe_bank_ids": len(universe),
            "mapped_bank_ids": len(map_bank_set),
            "missing_from_mapping": sorted(universe - map_bank_set),
            "extra_in_mapping": sorted(map_bank_set - universe),
            "source_rows": int(tx_keyed.height),
            "client_row_sum": int(client_row_sum),
            "source_positives": source_pos,
            "client_positive_sum": int(client_pos_sum),
            "matrix_tx_sum": int(matrix_df["transaction_count"].sum()),
            "matrix_positive_sum": int(matrix_df["laundering_count"].sum()),
        },
    }


def run_partition(
    tx_keyed: pl.DataFrame,
    accounts_keyed: pl.DataFrame | None = None,
    output_dir: Path = Path("artifacts/data"),
    raw_file_hashes: dict[str, str] | None = None,
    force_repartition: bool = False,
    clients: list[str] | None = None,
    seeds_config_path: Path = Path("configs/seeds.yaml"),
) -> tuple[pl.DataFrame, pl.DataFrame | None, dict[str, Any]]:
    """Run or reuse persisted LPT 4-bank partitioning, emit all PRD §3.9 artifacts, and validate invariants."""
    output_dir.mkdir(parents=True, exist_ok=True)
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    mapping_csv = output_dir / "source_bank_to_client.csv"

    if mapping_csv.exists() and not force_repartition:
        mapping_df = load_persisted_mapping(mapping_csv)
        mapping_source = "persisted"
    else:
        mapping_df = compute_lpt_mapping(tx_keyed, accounts_keyed=accounts_keyed, clients=client_list)
        mapping_df.write_csv(mapping_csv)
        mapping_source = "generated"

    mapping_sha256 = compute_sha256(mapping_csv)
    tx_owned = attach_partition_ownership(tx_keyed, mapping_df)

    # Partition accounts metadata (local-only; Entity ID/Name never shared to server).
    accounts_owned: pl.DataFrame | None = None
    account_partition_hashes: dict[str, str] = {}
    if accounts_keyed is not None:
        accounts_owned = accounts_keyed.join(
            mapping_df.select(
                [
                    pl.col("normalized_bank_id").alias("bank_id_norm"),
                    pl.col("client_id").alias("owner_client"),
                ]
            ),
            on="bank_id_norm",
            how="left",
        )
        for client_id in client_list:
            part_path = output_dir / f"{client_id}_accounts.parquet"
            accounts_owned.filter(pl.col("owner_client") == client_id).write_parquet(part_path)
            account_partition_hashes[str(part_path)] = compute_sha256(part_path)

    matrix_df = compute_cross_consortium_matrix(tx_owned, clients=client_list)
    matrix_csv = output_dir / "cross_consortium_matrix.csv"
    matrix_df.write_csv(matrix_csv)

    summary_df = compute_partition_run_summary(
        tx_owned, mapping_df, accounts_owned=accounts_owned, clients=client_list
    )
    summary_csv = output_dir / "partition_run_summary.csv"
    summary_df.write_csv(summary_csv)

    report = validate_partition_invariants(
        tx_keyed=tx_keyed,
        tx_owned=tx_owned,
        mapping_df=mapping_df,
        matrix_df=matrix_df,
        accounts_keyed=accounts_keyed,
        accounts_owned=accounts_owned,
        clients=client_list,
        mapping_sha256=mapping_sha256,
    )
    report_path = output_dir / "partition_validation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    cross_tx = int(tx_owned.filter(pl.col("is_cross_consortium")).height)
    cross_pos = int(
        tx_owned.filter(pl.col("is_cross_consortium") & (pl.col("is_laundering") == 1)).height
    )
    total_pos = int(tx_owned.filter(pl.col("is_laundering") == 1).height)

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "normalization_version": NORMALIZATION_VERSION,
        "lpt_algorithm_version": LPT_ALGORITHM_VERSION,
        "tie_break_policy": TIE_BREAK_POLICY,
        "target_independent": True,
        "seed": _read_partition_seed(seeds_config_path),
        "clients": client_list,
        "mapping_source": mapping_source,
        "raw_file_hashes": raw_file_hashes or {},
        "artifacts": {
            "source_bank_to_client_csv": {
                "path": str(mapping_csv),
                "sha256": mapping_sha256,
            },
            "partition_run_summary_csv": {
                "path": str(summary_csv),
                "sha256": compute_sha256(summary_csv),
            },
            "cross_consortium_matrix_csv": {
                "path": str(matrix_csv),
                "sha256": compute_sha256(matrix_csv),
            },
            "partition_validation_report_json": {
                "path": str(report_path),
                "sha256": compute_sha256(report_path),
            },
            "account_partitions": account_partition_hashes,
        },
        "cross_consortium_summary": {
            "total_transactions": int(tx_owned.height),
            "cross_consortium_transactions": cross_tx,
            "cross_consortium_tx_share": float(cross_tx / tx_owned.height) if tx_owned.height > 0 else 0.0,
            "total_laundering_transactions": total_pos,
            "cross_consortium_laundering_transactions": cross_pos,
            "cross_consortium_laundering_share": float(cross_pos / total_pos) if total_pos > 0 else 0.0,
        },
        "invariants_passed": report["all_passed"],
        "invariant_checks": report["checks"],
    }

    manifest_path = output_dir / "partition_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if not report["all_passed"]:
        failed = [k for k, v in report["checks"].items() if not v]
        raise AssertionError(f"Partition invariants failed: {failed}. See {report_path}")

    return tx_owned, accounts_owned, manifest
