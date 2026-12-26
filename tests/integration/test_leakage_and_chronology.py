"""Integration leakage, chronology, partition & tail audit on REAL HI-Small artifacts (ML-1 Day 4).

Sprint Plan Day 4 ML-1 requirement:
  - Zero test-label leakage across scalers, calibrators, thresholds, and LR fusion stackers.
  - Zero future rolling features (recomputed directly on real HI-Small transactions).
  - Exact raw CSV -> 4-bank split + tail_audit reconciliation (zero drops, zero duplicates).
  - Pattern sidecar exact join reconciliation.
  - Live-data readiness check for incoming BE-1 M6 cross-bank hints.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ml.features.cross_bank_features import (
    CROSS_BANK_FEATURE_COLUMNS,
    join_m6_hints_locally,
)
from ml.features.local_graph_features import LOCAL_GRAPH_COLUMNS
from ml.features.schema import (
    CONSORTIUM_CLIENTS,
    SHARED_CORE_COLUMNS,
    assert_no_forbidden_columns,
)
from shared.schemas.messages import CorroborationBand, M6CrossBankHint

DATA_DIR = Path("artifacts/data")
FEAT_DIR = Path("artifacts/data/features")
MODELS_DIR = Path("artifacts/models")
EXP_DIR = Path("artifacts/experiments")
RAW_TRANS = Path("data/raw/hi_small/HI-Small_Trans.csv")

HAS_REAL_ARTIFACTS = (
    (DATA_DIR / "bank_A_train.parquet").exists()
    and (DATA_DIR / "tail_audit.parquet").exists()
    and (FEAT_DIR / "bank_A_train_shared.parquet").exists()
)

SPLIT_BOUNDS = {
    "train": (
        dt.datetime(2022, 9, 1, 0, 0, tzinfo=dt.timezone.utc),
        dt.datetime(2022, 9, 7, 0, 0, tzinfo=dt.timezone.utc),
    ),
    "val": (
        dt.datetime(2022, 9, 7, 0, 0, tzinfo=dt.timezone.utc),
        dt.datetime(2022, 9, 9, 0, 0, tzinfo=dt.timezone.utc),
    ),
    "test": (
        dt.datetime(2022, 9, 9, 0, 0, tzinfo=dt.timezone.utc),
        dt.datetime(2022, 9, 11, 0, 0, tzinfo=dt.timezone.utc),
    ),
}
TAIL_START = dt.datetime(2022, 9, 11, 0, 0, tzinfo=dt.timezone.utc)


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_exact_partition_and_tail_reconciliation_real_hi_small() -> None:
    """Every raw transaction row lands in exactly one bank split or tail_audit (zero drops/dupes)."""
    seen_ids: list[pl.Series] = []
    total_rows = 0

    for bank_id in CONSORTIUM_CLIENTS:
        for split in ("train", "val", "test"):
            df = pl.read_parquet(
                DATA_DIR / f"{bank_id}_{split}.parquet",
                columns=["raw_row_id", "owner_client", "timestamp_utc", "is_laundering"],
            )
            assert (df["owner_client"] == bank_id).all(), f"Misrouted owner_client in {bank_id}_{split}"
            lo, hi = SPLIT_BOUNDS[split]
            assert (df["timestamp_utc"] >= lo).all(), f"Row before {split} start in {bank_id}"
            assert (df["timestamp_utc"] < hi).all(), f"Row on/after {split} end in {bank_id}"
            # Monotonically non-decreasing timestamps inside every split file.
            ts = df["timestamp_utc"]
            assert (ts.diff().drop_nulls() >= dt.timedelta(0)).all(), f"Out-of-order timestamp in {bank_id}_{split}"
            seen_ids.append(df["raw_row_id"])
            total_rows += df.height

    tail = pl.read_parquet(DATA_DIR / "tail_audit.parquet", columns=["raw_row_id", "timestamp_utc"])
    assert (tail["timestamp_utc"] >= TAIL_START).all(), "tail_audit contains pre-Sep-11 rows!"
    seen_ids.append(tail["raw_row_id"])
    total_rows += tail.height

    all_ids = pl.concat(seen_ids)
    assert all_ids.n_unique() == total_rows, "Duplicate raw_row_id detected across partitions/tail!"

    if RAW_TRANS.exists():
        # Line count minus 1 header line must match exactly.
        with RAW_TRANS.open("rb") as fh:
            raw_data_rows = sum(1 for _ in fh) - 1
        assert total_rows == raw_data_rows, f"Row mismatch: partitioned+tail={total_rows}, raw={raw_data_rows}"

    profile = json.loads((DATA_DIR / "dataset_profile.json").read_text(encoding="utf-8"))
    assert int(profile["row_count"]) == total_rows


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_pattern_sidecar_reconciliation_real_hi_small() -> None:
    """Every pattern membership row reconciles with zero unmatched entries and is_laundering==1."""
    pm = pl.read_parquet(
        DATA_DIR / "pattern_memberships.parquet",
        columns=["raw_row_id", "owner_client", "join_status", "is_in_tail"],
    )
    assert pm["join_status"].str.starts_with("matched").all(), "Found unmatched pattern_memberships rows!"

    non_tail_pm = pm.filter(~pl.col("is_in_tail")).select(["raw_row_id", "owner_client"]).unique()
    for bank_id in CONSORTIUM_CLIENTS:
        bank_pm = non_tail_pm.filter(pl.col("owner_client") == bank_id)
        if bank_pm.height == 0:
            continue
        tx_pos = pl.concat(
            [
                pl.read_parquet(
                    DATA_DIR / f"{bank_id}_{sp}.parquet",
                    columns=["raw_row_id", "is_laundering"],
                )
                for sp in ("train", "val", "test")
            ],
            how="vertical",
        )
        joined = bank_pm.join(tx_pos, on="raw_row_id", how="left")
        assert joined["is_laundering"].null_count() == 0, f"Missing pattern raw_row_id in {bank_id}"
        assert (joined["is_laundering"] == 1).all(), f"Pattern row labeled is_laundering!=1 in {bank_id}"


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_zero_forbidden_columns_and_schema_hash_parity() -> None:
    """All 4 banks share identical schema SHA-256 and zero target/ID/USD columns."""
    assert_no_forbidden_columns(SHARED_CORE_COLUMNS)
    assert_no_forbidden_columns(LOCAL_GRAPH_COLUMNS)

    manifest = json.loads((DATA_DIR / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_sha256_all_banks_match"] is True
    expected_cols = ["raw_row_id", "is_laundering", *SHARED_CORE_COLUMNS]
    banks_by_id = {entry["bank_id"]: entry for entry in manifest["banks"]}
    for bank_id in CONSORTIUM_CLIENTS:
        assert banks_by_id[bank_id]["schema_sha256"] == manifest["schema_sha256"]
        for sp in ("train", "val", "test"):
            sh = pl.read_parquet(FEAT_DIR / f"{bank_id}_{sp}_shared.parquet")
            assert sh.columns == expected_cols, f"Column mismatch in {bank_id}_{sp}_shared.parquet"
            # Verify all numeric features are finite.
            mat = sh.select(SHARED_CORE_COLUMNS).to_numpy()
            assert np.all(np.isfinite(mat)), f"Non-finite values in {bank_id}_{sp}_shared.parquet"


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_zero_test_label_leakage_in_scalers_calibrators_and_fusion() -> None:
    """Scalers fit strictly on train; calibrators & LR fusion heads fit strictly on val."""
    cc = json.loads((DATA_DIR / "currency_scaling_constants.json").read_text(encoding="utf-8"))
    assert cc["fit_split"] == "train"
    assert cc["allow_silent_usd_conversion"] is False

    ms = json.loads((DATA_DIR / "mlp_feature_scaler.json").read_text(encoding="utf-8"))
    assert ms["fit_split"] == "train"

    for bank_id in CONSORTIUM_CLIENTS:
        cal = json.loads((MODELS_DIR / f"calibration_{bank_id}.json").read_text(encoding="utf-8"))
        for model_key in ("local_xgboost", "local_xgboost_shared_only", "local_only_mlp"):
            assert cal[model_key]["calibrator"]["fit_split"] in {"val", "validation"}

        gcal_path = MODELS_DIR / f"global_mlp_e2_calibration_{bank_id}.json"
        if gcal_path.exists():
            gcal = json.loads(gcal_path.read_text(encoding="utf-8"))
            assert gcal["calibrator"]["fit_split"] in {"val", "validation"}

        fus_path = MODELS_DIR / f"fusion_lr_{bank_id}.json"
        if fus_path.exists():
            fus = json.loads(fus_path.read_text(encoding="utf-8"))
            assert fus["metadata"]["fit_split"] in {"val", "validation"}

    alerts_path = EXP_DIR / "investigation_alerts.json"
    if alerts_path.exists():
        alerts_txt = alerts_path.read_text(encoding="utf-8")
        alerts = json.loads(alerts_txt)
        assert alerts["explanation_source"] == "local_xgboost_only"
        for forbidden_key in ("src_account", "dst_account", "Entity ID", "Entity Name"):
            assert forbidden_key not in alerts_txt


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_real_rolling_window_strictly_earlier_causality() -> None:
    """Spot-check real bank_A val rows against brute-force strictly-earlier (t' < t) 1h/6h/24h counts."""
    tr = pl.read_parquet(
        DATA_DIR / "bank_A_train.parquet",
        columns=["raw_row_id", "timestamp_utc", "src_entity_key"],
    )
    va = pl.read_parquet(
        DATA_DIR / "bank_A_val.parquet",
        columns=["raw_row_id", "timestamp_utc", "src_entity_key"],
    )
    sh_va = pl.read_parquet(
        FEAT_DIR / "bank_A_val_shared.parquet",
        columns=["raw_row_id", "src_1h_tx_count", "src_6h_tx_count", "src_24h_tx_count"],
    )
    history = pl.concat([tr, va], how="vertical")

    # Sample 15 real val transactions spanning early/middle/late val timestamps.
    sample_idx = np.linspace(0, va.height - 1, num=15, dtype=int).tolist()
    for i in sample_idx:
        row = va.row(i, named=True)
        rid = int(row["raw_row_id"])
        t0 = row["timestamp_utc"]
        src_k = row["src_entity_key"]
        feat_row = sh_va.filter(pl.col("raw_row_id") == rid).row(0, named=True)

        for label, hours in (("src_1h_tx_count", 1), ("src_6h_tx_count", 6), ("src_24h_tx_count", 24)):
            win_start = t0 - dt.timedelta(hours=hours)
            expected = history.filter(
                (pl.col("src_entity_key") == src_k)
                & (pl.col("timestamp_utc") >= win_start)
                & (pl.col("timestamp_utc") < t0)  # STRICTLY earlier — no same-minute or future rows!
            ).height
            observed = float(feat_row[label])
            assert abs(observed - float(expected)) < 1e-4, (
                f"Causality mismatch on row={rid} {label}: observed={observed}, expected={expected}"
            )


@pytest.mark.skipif(not HAS_REAL_ARTIFACTS, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_m6_live_hint_readiness_on_real_bank_slice() -> None:
    """Confirm cross_bank_features.py seamlessly joins real-schema M6 hints when BE-1 starts flowing."""
    va = pl.read_parquet(
        DATA_DIR / "bank_A_val.parquet",
        columns=["raw_row_id", "src_entity_key", "dst_entity_key"],
    ).head(25)
    sample_src = va["src_entity_key"][0]
    token_map = {sample_src: "tok_acct_live_check_0001"}
    hint = M6CrossBankHint(
        token="tok_acct_live_check_0001",
        hint_version="v1",
        corroboration_band=CorroborationBand.TWO_BANKS,
        seen_at_n_banks_band="2_banks",
        component_size_bucket="6_to_15",
        in_known_ring=True,
        graph_detector_score_band="high",
        pattern_types=["CYCLE"],
        expiry_bucket="2022-09-10T00",
    )
    out_df, meta = join_m6_hints_locally(va, [hint], local_token_map=token_map)
    assert out_df.columns == ["raw_row_id", *CROSS_BANK_FEATURE_COLUMNS]
    assert meta["rows_matched"] >= 1
    assert meta["raw_ids_emitted"] is False
    assert np.all(np.isfinite(out_df.select(CROSS_BANK_FEATURE_COLUMNS).to_numpy()))
