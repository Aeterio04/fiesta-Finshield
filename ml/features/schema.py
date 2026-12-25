"""Feature schema validator, canonical column hash, MLP scaler, and 4-bank builder (FR-FEAT-01)."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from ml.features.currency import (
    compute_json_sha256,
    fit_currency_scaling_constants,
    load_currency_scaling_constants,
)
from ml.features.local_graph_features import LOCAL_GRAPH_COLUMNS, compute_local_graph_features
from ml.features.transaction_features import TRANSACTION_FEATURE_COLUMNS, compute_transaction_features
from ml.features.windows import ALL_WINDOW_COLUMNS, compute_rolling_and_flow_features

SHARED_CORE_COLUMNS = list(TRANSACTION_FEATURE_COLUMNS) + list(ALL_WINDOW_COLUMNS)  # 13 + 42 = 55
CONSORTIUM_CLIENTS = ["bank_A", "bank_B", "bank_C", "bank_D"]

EXTRA_FORBIDDEN_MODEL_FIELDS = frozenset(
    {
        "raw_row_id",
        "timestamp_utc",
        "raw_timestamp",
        "raw_from_bank",
        "src_bank_norm",
        "src_entity_key",
        "raw_to_bank",
        "dst_bank_norm",
        "dst_entity_key",
        "owner_client",
        "dst_client",
        "is_cross_consortium",
        "is_laundering",
        "attempt_detail",
        "typology",
        "entity_id",
        "entity_name",
    }
)

# Non-negative skewed continuous columns that benefit from log1p before MLP z-scoring.
MLP_LOG1P_COLUMNS = frozenset(
    [c for c in ALL_WINDOW_COLUMNS if c.endswith(("tx_count", "unique_counterparties", "currency_aware_volume", "tx_velocity", "ratio", "ratio_1h", "ratio_6h", "ratio_24h", "time_since_prev_incoming_sec"))]
    + ["observed_conversion_ratio"]
)


def load_forbidden_fields(feature_schema_path: Path = Path("configs/feature_schema_v1.yaml")) -> frozenset[str]:
    cfg = yaml.safe_load(feature_schema_path.read_text(encoding="utf-8")) or {}
    return frozenset(cfg.get("forbidden_input_fields", [])) | EXTRA_FORBIDDEN_MODEL_FIELDS


def assert_no_forbidden_columns(
    columns: list[str],
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
) -> None:
    """Fail closed if any target, raw identifier, or leakage column appears in model features."""
    forbidden = load_forbidden_fields(feature_schema_path)
    hits = sorted(set(columns) & forbidden)
    if hits:
        raise ValueError(f"Forbidden/leakage columns found in feature matrix: {hits}")
    # Also forbid silent USD column naming.
    usd_hits = [c for c in columns if c.lower().endswith("_usd")]
    if usd_hits:
        raise ValueError(f"Unverified USD-named columns are forbidden (PRD §2.7): {usd_hits}")


def compute_feature_schema_hash(
    columns: list[str],
    dtypes: dict[str, str],
    currency_constants_sha256: str,
    feature_schema_version: str = "v1.0.0",
) -> str:
    """Compute deterministic schema hash ensuring all 4 clients match identically."""
    payload = {
        "feature_schema_version": feature_schema_version,
        "columns": list(columns),
        "dtypes": {c: dtypes[c] for c in columns},
        "currency_constants_sha256": currency_constants_sha256,
    }
    return compute_json_sha256(payload)


def validate_shared_core_df(
    df: pl.DataFrame,
    currency_constants_sha256: str,
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
) -> str:
    """Assert exact column order, zero forbidden fields, finite values, and return schema_sha256."""
    assert_no_forbidden_columns(df.columns, feature_schema_path)
    if df.columns != SHARED_CORE_COLUMNS:
        raise ValueError(
            f"shared_core column order mismatch.\n"
            f"Expected ({len(SHARED_CORE_COLUMNS)}): {SHARED_CORE_COLUMNS}\n"
            f"Got ({len(df.columns)}): {df.columns}"
        )
    for col in SHARED_CORE_COLUMNS:
        if df[col].null_count() > 0:
            raise ValueError(f"Null value detected in shared_core column '{col}'.")
        if df[col].dtype in (pl.Float32, pl.Float64):
            non_finite = int(df.select((~pl.col(col).is_finite()).sum()).item())
            if non_finite > 0:
                raise ValueError(f"{non_finite} non-finite values detected in '{col}'.")

    cfg = yaml.safe_load(feature_schema_path.read_text(encoding="utf-8")) or {}
    version = str(cfg.get("feature_schema_version", "v1.0.0"))
    dtypes = {c: str(df[c].dtype) for c in SHARED_CORE_COLUMNS}
    return compute_feature_schema_hash(SHARED_CORE_COLUMNS, dtypes, currency_constants_sha256, version)


def fit_and_save_mlp_scaler(
    train_shared_dfs: list[pl.DataFrame],
    output_path: Path = Path("artifacts/data/mlp_feature_scaler.json"),
    fit_split_name: str = "train",
    clip_range: tuple[float, float] = (-10.0, 10.0),
) -> dict[str, Any]:
    """Fit train-only z-score (with log1p on skewed non-negative cols) scaler for Neural Networks."""
    if fit_split_name != "train":
        raise ValueError(f"MLP scaler MUST be fit on 'train' only, got {fit_split_name!r}.")

    stats: dict[str, dict[str, Any]] = {}
    for col in SHARED_CORE_COLUMNS:
        arr = np.concatenate([df[col].to_numpy().astype(np.float64, copy=False) for df in train_shared_dfs])
        use_log1p = col in MLP_LOG1P_COLUMNS
        if use_log1p:
            arr = np.log1p(np.maximum(arr, 0.0))
        mean = float(np.mean(arr))
        std = float(np.std(arr))
        if not np.isfinite(std) or std < 1.0e-6:
            std = 1.0
        stats[col] = {"mean": mean, "std": std, "log1p": use_log1p}

    scaler: dict[str, Any] = {
        "schema_version": "1.0.0",
        "fit_split": fit_split_name,
        "columns": list(SHARED_CORE_COLUMNS),
        "clip_range": [float(clip_range[0]), float(clip_range[1])],
        "stats": stats,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    scaler["scaler_sha256"] = compute_json_sha256(
        {k: v for k, v in scaler.items() if k not in ("generated_at_utc", "scaler_sha256")}
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(scaler, indent=2), encoding="utf-8")
    return scaler


def load_mlp_scaler(path: Path = Path("artifacts/data/mlp_feature_scaler.json")) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"MLP feature scaler not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("fit_split") != "train":
        raise ValueError(f"MLP scaler must be fit on train, got {data.get('fit_split')!r}.")
    return data


def transform_for_mlp(shared_df: pl.DataFrame, scaler: dict[str, Any]) -> np.ndarray:
    """Transform a 55-column shared_core DataFrame into finite float32 array for LocalOnlyMLP/GlobalMLP."""
    cols = scaler["columns"]
    if list(cols) != SHARED_CORE_COLUMNS:
        raise ValueError("Scaler columns do not match SHARED_CORE_COLUMNS.")
    lo, hi = scaler.get("clip_range", [-10.0, 10.0])
    out = np.empty((shared_df.height, len(cols)), dtype=np.float32)
    for idx, col in enumerate(cols):
        st = scaler["stats"][col]
        arr = shared_df[col].to_numpy().astype(np.float64, copy=False)
        if st["log1p"]:
            arr = np.log1p(np.maximum(arr, 0.0))
        norm = (arr - float(st["mean"])) / float(st["std"])
        norm = np.nan_to_num(norm, nan=0.0, posinf=hi, neginf=lo)
        out[:, idx] = np.clip(norm, lo, hi).astype(np.float32)
    return out


def build_bank_features(
    bank_id: str,
    data_dir: Path,
    currency_constants: dict[str, Any],
    train_end_utc: dt.datetime,
    out_dir: Path,
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
) -> dict[str, Any]:
    """Compute leak-free causal features for one bank using train -> val -> test timeline."""
    t0 = time.perf_counter()
    train_df = pl.read_parquet(data_dir / f"{bank_id}_train.parquet").with_columns(pl.lit("train").alias("_split"))
    val_df = pl.read_parquet(data_dir / f"{bank_id}_val.parquet").with_columns(pl.lit("val").alias("_split"))
    test_df = pl.read_parquet(data_dir / f"{bank_id}_test.parquet").with_columns(pl.lit("test").alias("_split"))

    full_df = pl.concat([train_df, val_df, test_df], how="vertical")

    # 1. Transaction features + positive volume units.
    tx_feats_plus = compute_transaction_features(full_df, currency_constants, keep_volume_units=True)
    tx_feats = tx_feats_plus.select(TRANSACTION_FEATURE_COLUMNS)
    vol_units = tx_feats_plus.select(["_paid_vol_unit", "_recv_vol_unit"])

    # 2. Strictly-earlier (t' < t) rolling windows & flow features over bank-local history.
    full_with_vol = pl.concat([full_df, vol_units], how="horizontal")
    win_feats = compute_rolling_and_flow_features(full_with_vol)

    # 3. Causal bank-local graph features (val/test labels strictly excluded via train_end_utc!).
    local_graph_feats = compute_local_graph_features(full_with_vol, train_end_utc=train_end_utc)

    shared_full = pl.concat([tx_feats, win_feats], how="horizontal")
    schema_hash = validate_shared_core_df(
        shared_full,
        currency_constants_sha256=currency_constants["constants_sha256"],
        feature_schema_path=feature_schema_path,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    split_col = full_df["_split"]
    meta_cols = full_df.select(["raw_row_id", "is_laundering"])

    split_counts: dict[str, int] = {}
    for split_name in ("train", "val", "test"):
        mask = split_col == split_name
        s_meta = meta_cols.filter(mask)
        s_shared = shared_full.filter(mask)
        s_lg = local_graph_feats.filter(mask)

        pl.concat([s_meta, s_shared], how="horizontal").write_parquet(
            out_dir / f"{bank_id}_{split_name}_shared.parquet"
        )
        pl.concat([s_meta.select(["raw_row_id"]), s_lg], how="horizontal").write_parquet(
            out_dir / f"{bank_id}_{split_name}_local_graph.parquet"
        )
        split_counts[split_name] = int(s_meta.height)

    return {
        "bank_id": bank_id,
        "schema_sha256": schema_hash,
        "shared_core_dim": len(SHARED_CORE_COLUMNS),
        "local_graph_dim": len(LOCAL_GRAPH_COLUMNS),
        "split_counts": split_counts,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
    }


def build_all_features(
    data_dir: Path = Path("artifacts/data"),
    features_out_dir: Path = Path("artifacts/data/features"),
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
    schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
) -> dict[str, Any]:
    """Build train-only currency constants, 4-bank causal features, schema manifest, and MLP scaler."""
    t_start = time.perf_counter()
    sched = yaml.safe_load(schedule_config_path.read_text(encoding="utf-8")) or {}
    train_window = sched["primary_split"]["train"]
    train_end_utc = dt.datetime.fromisoformat(train_window[1].replace("Z", "+00:00")).astimezone(dt.timezone.utc)

    # Fit shared train-only currency scaling constants (zero val/test data touched).
    train_dfs = [pl.read_parquet(data_dir / f"{c}_train.parquet") for c in CONSORTIUM_CLIENTS]
    currency_constants = fit_currency_scaling_constants(
        train_dfs=train_dfs,
        feature_schema_path=feature_schema_path,
        output_path=data_dir / "currency_scaling_constants.json",
        fit_split_name="train",
        fit_window=train_window,
    )
    print(f"[1/3] Fit train-only currency scaling constants -> {data_dir / 'currency_scaling_constants.json'}")

    # Build features for all 4 banks independently.
    bank_reports: list[dict[str, Any]] = []
    for bank_id in CONSORTIUM_CLIENTS:
        rep = build_bank_features(
            bank_id=bank_id,
            data_dir=data_dir,
            currency_constants=currency_constants,
            train_end_utc=train_end_utc,
            out_dir=features_out_dir,
            feature_schema_path=feature_schema_path,
        )
        bank_reports.append(rep)
        print(
            f"[2/3] Built features for {bank_id}: "
            f"shared={rep['shared_core_dim']}, local_graph={rep['local_graph_dim']}, "
            f"time={rep['elapsed_sec']}s"
        )

    # Assert identical schema hash across all 4 clients (FR-FEAT-01).
    hashes = {r["schema_sha256"] for r in bank_reports}
    if len(hashes) != 1:
        raise AssertionError(f"Feature schema hash mismatch across banks: {bank_reports}")
    unified_hash = next(iter(hashes))

    # Fit train-only MLP scaler across all 4 banks' train shared_core features.
    train_shared_dfs = [
        pl.read_parquet(features_out_dir / f"{c}_train_shared.parquet").select(SHARED_CORE_COLUMNS)
        for c in CONSORTIUM_CLIENTS
    ]
    mlp_scaler = fit_and_save_mlp_scaler(
        train_shared_dfs=train_shared_dfs,
        output_path=data_dir / "mlp_feature_scaler.json",
        fit_split_name="train",
    )

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "feature_schema_version": "v1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "shared_core_columns": SHARED_CORE_COLUMNS,
        "shared_core_dim": len(SHARED_CORE_COLUMNS),
        "local_graph_columns": LOCAL_GRAPH_COLUMNS,
        "local_graph_dim": len(LOCAL_GRAPH_COLUMNS),
        "schema_sha256_all_banks_match": True,
        "schema_sha256": unified_hash,
        "currency_constants_path": str(data_dir / "currency_scaling_constants.json"),
        "currency_constants_sha256": currency_constants["constants_sha256"],
        "mlp_scaler_path": str(data_dir / "mlp_feature_scaler.json"),
        "mlp_scaler_sha256": mlp_scaler["scaler_sha256"],
        "flagged_neighbour_label_scope": "train_only_strictly_earlier_t_lt_train_end_utc",
        "banks": bank_reports,
        "total_elapsed_sec": round(time.perf_counter() - t_start, 3),
    }
    manifest_path = data_dir / "feature_schema_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[3/3] Saved feature_schema_manifest.json (schema_sha256={unified_hash[:12]}..., total={manifest['total_elapsed_sec']}s)")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build frozen FinShield Day 2 shared & local graph features.")
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/data"))
    parser.add_argument("--out-dir", type=Path, default=Path("artifacts/data/features"))
    parser.add_argument("--feature-schema", type=Path, default=Path("configs/feature_schema_v1.yaml"))
    parser.add_argument("--schedule-config", type=Path, default=Path("configs/mlops_schedule.yaml"))
    args = parser.parse_args()
    build_all_features(
        data_dir=args.data_dir,
        features_out_dir=args.out_dir,
        feature_schema_path=args.feature_schema,
        schedule_config_path=args.schedule_config,
    )


if __name__ == "__main__":
    main()
