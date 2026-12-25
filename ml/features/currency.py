"""Train-only per-currency robust scaling constants (no silent USD conversion; PRD §2.7, FR-FEAT-03)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

CURRENCY_SCALING_POLICY = "train_only_per_currency_robust_scaling"
VOLUME_UNIT_POLICY = "log1p_amount_divided_by_max_median_iqr_1"


def compute_json_sha256(payload: dict[str, Any]) -> str:
    """Canonical SHA-256 hash of a JSON-serializable constants dictionary."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_feature_vocabularies(
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
) -> dict[str, list[str]]:
    """Load frozen categorical vocabularies from configs/feature_schema_v1.yaml."""
    cfg = yaml.safe_load(feature_schema_path.read_text(encoding="utf-8"))
    vocabs = cfg.get("categorical_vocabularies", {})
    return {
        "payment_format": list(vocabs.get("payment_format", ["UNKNOWN"])),
        "currencies": list(vocabs.get("currencies", ["UNKNOWN"])),
    }


def _stats_from_values(vals: np.ndarray) -> dict[str, Any]:
    if vals.size == 0:
        return {
            "median": 0.0,
            "iqr": 1.0,
            "positive_scale": 1.0,
            "min": 0.0,
            "max": 0.0,
            "support_count": 0,
            "used_global_fallback": True,
        }
    log_vals = np.log1p(np.maximum(vals.astype(np.float64), 0.0))
    q25, med, q75 = np.percentile(log_vals, [25.0, 50.0, 75.0])
    iqr = float(q75 - q25)
    if not np.isfinite(iqr) or iqr < 1.0e-6:
        std = float(np.std(log_vals))
        iqr = std if (np.isfinite(std) and std >= 1.0e-6) else 1.0
    pos_scale = float(max(abs(med), iqr, 1.0))
    return {
        "median": float(med),
        "iqr": float(iqr),
        "positive_scale": pos_scale,
        "min": float(np.min(log_vals)),
        "max": float(np.max(log_vals)),
        "support_count": int(log_vals.size),
        "used_global_fallback": False,
    }


def fit_currency_scaling_constants(
    train_dfs: list[pl.DataFrame],
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
    output_path: Path | None = Path("artifacts/data/currency_scaling_constants.json"),
    fit_split_name: str = "train",
    fit_window: list[str] | None = None,
) -> dict[str, Any]:
    """Fit per-currency log1p robust scaling constants strictly on training-period rows.

    Never performs silent USD conversion; paid and received amounts remain associated with
    their respective currencies. Never fits on validation or test splits.
    """
    if fit_split_name != "train":
        raise ValueError(
            f"Currency scaling constants MUST be fit on 'train' only (received fit_split_name={fit_split_name!r})."
        )
    if not train_dfs:
        raise ValueError("train_dfs must be non-empty.")

    vocabs = load_feature_vocabularies(feature_schema_path)
    frozen_currencies = vocabs["currencies"]

    # Gather only the 4 currency/amount columns (no raw IDs, labels, or timestamps needed).
    cols = ["amount_paid", "payment_currency", "amount_received", "receiving_currency"]
    combined = pl.concat([df.select(cols) for df in train_dfs], how="vertical")

    global_paid = _stats_from_values(combined["amount_paid"].to_numpy())
    global_recv = _stats_from_values(combined["amount_received"].to_numpy())

    paid_stats: dict[str, dict[str, Any]] = {}
    recv_stats: dict[str, dict[str, Any]] = {}

    for ccy in frozen_currencies:
        if ccy == "UNKNOWN":
            paid_stats[ccy] = {**global_paid, "used_global_fallback": True}
            recv_stats[ccy] = {**global_recv, "used_global_fallback": True}
            continue
        p_vals = combined.filter(pl.col("payment_currency") == ccy)["amount_paid"].to_numpy()
        r_vals = combined.filter(pl.col("receiving_currency") == ccy)["amount_received"].to_numpy()
        paid_stats[ccy] = _stats_from_values(p_vals) if p_vals.size > 0 else {**global_paid, "used_global_fallback": True}
        recv_stats[ccy] = _stats_from_values(r_vals) if r_vals.size > 0 else {**global_recv, "used_global_fallback": True}

    # Deterministic currency-pair vocabulary from train rows ("UNKNOWN" -> 0).
    pairs_series = (
        combined.select(
            (pl.col("payment_currency") + pl.lit(" -> ") + pl.col("receiving_currency")).alias("pair")
        )["pair"]
        .unique()
        .sort()
        .to_list()
    )
    pair_vocab = ["UNKNOWN"] + [str(p) for p in pairs_series if p != "UNKNOWN"]

    constants: dict[str, Any] = {
        "schema_version": "1.0.0",
        "policy": CURRENCY_SCALING_POLICY,
        "volume_unit_policy": VOLUME_UNIT_POLICY,
        "allow_silent_usd_conversion": False,
        "fit_split": fit_split_name,
        "fit_window": fit_window or ["2022-09-01T00:00:00Z", "2022-09-07T00:00:00Z"],
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_train_rows_seen": int(combined.height),
        "global_fallback": {"paid": global_paid, "received": global_recv},
        "per_currency": {"paid": paid_stats, "received": recv_stats},
        "vocabularies": {
            "currencies": frozen_currencies,
            "payment_format": vocabs["payment_format"],
            "currency_pair": pair_vocab,
        },
    }
    constants["constants_sha256"] = compute_json_sha256(
        {k: v for k, v in constants.items() if k not in ("generated_at_utc", "constants_sha256")}
    )

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(constants, indent=2), encoding="utf-8")

    return constants


def load_currency_scaling_constants(
    path: Path = Path("artifacts/data/currency_scaling_constants.json"),
) -> dict[str, Any]:
    """Load frozen train-only currency scaling constants JSON."""
    if not path.exists():
        raise FileNotFoundError(f"Currency scaling constants not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("allow_silent_usd_conversion", True):
        raise ValueError("Currency scaling policy must forbid silent USD conversion.")
    if data.get("fit_split") != "train":
        raise ValueError(f"Currency scaling constants must be fit on train, got {data.get('fit_split')!r}.")
    return data


def _build_lookup_map(
    per_currency: dict[str, dict[str, Any]],
    field: str,
    fallback: float,
) -> tuple[dict[str, float], float]:
    mapping = {ccy: float(stats[field]) for ccy, stats in per_currency.items()}
    return mapping, float(fallback)


def compute_scaled_amount_columns(
    df: pl.DataFrame,
    constants: dict[str, Any],
    clip_range: tuple[float, float] = (-10.0, 10.0),
) -> pl.DataFrame:
    """Append currency-aware scaled log1p amounts and positive rolling-volume units."""
    paid_med_map, paid_med_fb = _build_lookup_map(
        constants["per_currency"]["paid"], "median", constants["global_fallback"]["paid"]["median"]
    )
    paid_iqr_map, paid_iqr_fb = _build_lookup_map(
        constants["per_currency"]["paid"], "iqr", constants["global_fallback"]["paid"]["iqr"]
    )
    paid_pos_map, paid_pos_fb = _build_lookup_map(
        constants["per_currency"]["paid"],
        "positive_scale",
        constants["global_fallback"]["paid"]["positive_scale"],
    )

    recv_med_map, recv_med_fb = _build_lookup_map(
        constants["per_currency"]["received"], "median", constants["global_fallback"]["received"]["median"]
    )
    recv_iqr_map, recv_iqr_fb = _build_lookup_map(
        constants["per_currency"]["received"], "iqr", constants["global_fallback"]["received"]["iqr"]
    )
    recv_pos_map, recv_pos_fb = _build_lookup_map(
        constants["per_currency"]["received"],
        "positive_scale",
        constants["global_fallback"]["received"]["positive_scale"],
    )

    log_paid = pl.col("amount_paid").fill_null(0.0).clip(lower_bound=0.0).log1p()
    log_recv = pl.col("amount_received").fill_null(0.0).clip(lower_bound=0.0).log1p()

    p_med = pl.col("payment_currency").replace_strict(paid_med_map, default=paid_med_fb, return_dtype=pl.Float64)
    p_iqr = pl.col("payment_currency").replace_strict(paid_iqr_map, default=paid_iqr_fb, return_dtype=pl.Float64)
    p_pos = pl.col("payment_currency").replace_strict(paid_pos_map, default=paid_pos_fb, return_dtype=pl.Float64)

    r_med = pl.col("receiving_currency").replace_strict(recv_med_map, default=recv_med_fb, return_dtype=pl.Float64)
    r_iqr = pl.col("receiving_currency").replace_strict(recv_iqr_map, default=recv_iqr_fb, return_dtype=pl.Float64)
    r_pos = pl.col("receiving_currency").replace_strict(recv_pos_map, default=recv_pos_fb, return_dtype=pl.Float64)

    lo, hi = clip_range
    return df.with_columns(
        [
            ((log_paid - p_med) / p_iqr).clip(lo, hi).fill_nan(0.0).fill_null(0.0).cast(pl.Float32).alias(
                "log_amount_paid_scaled"
            ),
            ((log_recv - r_med) / r_iqr).clip(lo, hi).fill_nan(0.0).fill_null(0.0).cast(pl.Float32).alias(
                "log_amount_received_scaled"
            ),
            # Strictly non-negative currency-aware volume unit for additive rolling windows.
            (log_paid / p_pos).clip(0.0, 20.0).fill_nan(0.0).fill_null(0.0).cast(pl.Float64).alias(
                "_paid_vol_unit"
            ),
            (log_recv / r_pos).clip(0.0, 20.0).fill_nan(0.0).fill_null(0.0).cast(pl.Float64).alias(
                "_recv_vol_unit"
            ),
        ]
    )
