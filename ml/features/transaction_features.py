"""Transaction-level shared_core feature builder (13 columns; configs/feature_schema_v1.yaml)."""

from __future__ import annotations

import math
from typing import Any

import polars as pl

from ml.features.currency import compute_scaled_amount_columns

TRANSACTION_FEATURE_COLUMNS = [
    "log_amount_paid_scaled",
    "log_amount_received_scaled",
    "payment_currency_id",
    "receiving_currency_id",
    "currency_pair_id",
    "currency_mismatch_flag",
    "observed_conversion_ratio",
    "payment_format_id",
    "hour_sin",
    "hour_cos",
    "day_sin",
    "day_cos",
    "self_transfer_flag",
]


def _vocab_to_index(vocab: list[str]) -> dict[str, int]:
    return {token: idx for idx, token in enumerate(vocab)}


def compute_transaction_features(
    df: pl.DataFrame,
    constants: dict[str, Any],
    keep_volume_units: bool = False,
) -> pl.DataFrame:
    """Compute the 13 frozen shared_core transaction features (no raw IDs, no USD assumption).

    Note: observed_conversion_ratio is an observed numeric ratio only (not a currency loss/difference).
    """
    required = {
        "timestamp_utc",
        "src_entity_key",
        "dst_entity_key",
        "amount_paid",
        "amount_received",
        "payment_currency",
        "receiving_currency",
        "payment_format",
    }
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns for transaction features: {sorted(missing)}")

    scaled = compute_scaled_amount_columns(df, constants)

    ccy_map = _vocab_to_index(constants["vocabularies"]["currencies"])
    fmt_map = _vocab_to_index(constants["vocabularies"]["payment_format"])
    pair_map = _vocab_to_index(constants["vocabularies"]["currency_pair"])

    pair_str = pl.col("payment_currency") + pl.lit(" -> ") + pl.col("receiving_currency")
    hour = pl.col("timestamp_utc").dt.hour().cast(pl.Float64) + (
        pl.col("timestamp_utc").dt.minute().cast(pl.Float64) / 60.0
    )
    # Polars weekday(): Monday=1 .. Sunday=7 -> shift to 0..6
    day = (pl.col("timestamp_utc").dt.weekday().cast(pl.Float64) - 1.0) + (hour / 24.0)

    two_pi = 2.0 * math.pi
    obs_ratio = (
        pl.when(pl.col("amount_paid").is_null() | (pl.col("amount_paid") <= 0.0))
        .then(pl.lit(1.0))
        .otherwise(pl.col("amount_received").fill_null(0.0) / pl.col("amount_paid"))
        .clip(0.0, 1000.0)
        .fill_nan(1.0)
        .fill_null(1.0)
        .cast(pl.Float32)
    )

    out = scaled.with_columns(
        [
            pl.col("payment_currency")
            .replace_strict(ccy_map, default=0, return_dtype=pl.Int32)
            .alias("payment_currency_id"),
            pl.col("receiving_currency")
            .replace_strict(ccy_map, default=0, return_dtype=pl.Int32)
            .alias("receiving_currency_id"),
            pair_str.replace_strict(pair_map, default=0, return_dtype=pl.Int32).alias("currency_pair_id"),
            (pl.col("payment_currency") != pl.col("receiving_currency"))
            .cast(pl.Float32)
            .fill_null(0.0)
            .alias("currency_mismatch_flag"),
            obs_ratio.alias("observed_conversion_ratio"),
            pl.col("payment_format")
            .replace_strict(fmt_map, default=0, return_dtype=pl.Int32)
            .alias("payment_format_id"),
            (hour * (two_pi / 24.0)).sin().fill_null(0.0).cast(pl.Float32).alias("hour_sin"),
            (hour * (two_pi / 24.0)).cos().fill_null(0.0).cast(pl.Float32).alias("hour_cos"),
            (day * (two_pi / 7.0)).sin().fill_null(0.0).cast(pl.Float32).alias("day_sin"),
            (day * (two_pi / 7.0)).cos().fill_null(0.0).cast(pl.Float32).alias("day_cos"),
            (pl.col("src_entity_key") == pl.col("dst_entity_key"))
            .cast(pl.Float32)
            .fill_null(0.0)
            .alias("self_transfer_flag"),
        ]
    )

    select_cols = list(TRANSACTION_FEATURE_COLUMNS)
    if keep_volume_units:
        select_cols += ["_paid_vol_unit", "_recv_vol_unit"]
    return out.select(select_cols)
