"""HI-Small raw header validation, dataset profiling, and 11-18 Sep tail audit (PRD §2.3-§2.5)."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from ml.data.entity_index import (
    NORMALIZATION_VERSION,
    enrich_accounts_with_keys,
    enrich_transactions_with_keys,
)

EXPECTED_RAW_HEADER = [
    "Timestamp",
    "From Bank",
    "Account",
    "To Bank",
    "Account",
    "Amount Received",
    "Receiving Currency",
    "Amount Paid",
    "Payment Currency",
    "Payment Format",
    "Is Laundering",
]

CANONICAL_RAW_COLUMNS = [
    "raw_timestamp",
    "raw_from_bank",
    "src_account",
    "raw_to_bank",
    "dst_account",
    "raw_amount_received",
    "receiving_currency",
    "raw_amount_paid",
    "payment_currency",
    "payment_format",
    "raw_is_laundering",
]

EXPECTED_ACCOUNTS_HEADER = [
    "Bank Name",
    "Bank ID",
    "Account Number",
    "Entity ID",
    "Entity Name",
]

CANONICAL_ACCOUNTS_COLUMNS = [
    "bank_name",
    "raw_bank_id",
    "account_number",
    "entity_id",
    "entity_name",
]

PRIMARY_TIMESTAMP_FORMATS = (
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%SZ",
)


def read_raw_header(csv_path: Path) -> tuple[list[str], bool]:
    """Read the raw CSV header line using stdlib csv.reader; detect UTF-8 BOM."""
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
    if header is None:
        raise ValueError(f"CSV file is empty: {csv_path}")

    bom_stripped = False
    if header[0].startswith("\ufeff"):
        header[0] = header[0].lstrip("\ufeff")
        bom_stripped = True
    return header, bom_stripped


def assert_raw_header(csv_path: Path, expected: list[str] = EXPECTED_RAW_HEADER) -> tuple[list[str], bool]:
    """Assert exact raw CSV header (including duplicate Account column names in expected order)."""
    header, bom_stripped = read_raw_header(csv_path)
    normalized = [h.strip() for h in header]
    if normalized != expected:
        raise ValueError(
            f"Unexpected CSV header in {csv_path}.\n"
            f"Expected: {expected}\n"
            f"Actual:   {header}"
        )
    return header, bom_stripped


def parse_timestamp_utc_expr(col_name: str = "raw_timestamp") -> pl.Expr:
    """Parse HI-Small string timestamp deterministically to UTC Datetime(ms)."""
    trimmed = pl.col(col_name).cast(pl.Utf8).str.strip_chars()
    candidates = [trimmed.str.to_datetime(fmt, strict=False, time_zone="UTC") for fmt in PRIMARY_TIMESTAMP_FORMATS]
    return pl.coalesce(candidates).dt.cast_time_unit("ms")


def load_raw_transactions_strict(tx_csv_path: Path) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Load HI-Small_Trans.csv with positional duplicate renaming and all raw columns as Utf8."""
    raw_header, bom_stripped = assert_raw_header(tx_csv_path, EXPECTED_RAW_HEADER)

    df = pl.read_csv(
        tx_csv_path,
        has_header=False,
        skip_rows=1,
        new_columns=CANONICAL_RAW_COLUMNS,
        schema_overrides={col: pl.Utf8 for col in CANONICAL_RAW_COLUMNS},
        infer_schema_length=0,
        truncate_ragged_lines=False,
    ).with_row_index(name="raw_row_id")

    # Preserve exact raw strings while creating typed validated columns.
    df = df.with_columns(
        [
            parse_timestamp_utc_expr("raw_timestamp").alias("timestamp_utc"),
            pl.col("raw_amount_received").cast(pl.Float64, strict=False).alias("amount_received"),
            pl.col("raw_amount_paid").cast(pl.Float64, strict=False).alias("amount_paid"),
            pl.col("raw_is_laundering").str.strip_chars().cast(pl.Int8, strict=False).alias("is_laundering"),
        ]
    )

    header_audit = {
        "raw_header": raw_header,
        "bom_stripped": bom_stripped,
        "positional_rename": {"col_2": "src_account", "col_4": "dst_account"},
    }
    return df, header_audit


def load_raw_accounts_strict(accounts_csv_path: Path) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Load HI-Small_accounts.csv preserving Bank ID, Account Number, and Entity ID as strings."""
    raw_header, bom_stripped = assert_raw_header(accounts_csv_path, EXPECTED_ACCOUNTS_HEADER)

    df = pl.read_csv(
        accounts_csv_path,
        has_header=False,
        skip_rows=1,
        new_columns=CANONICAL_ACCOUNTS_COLUMNS,
        schema_overrides={col: pl.Utf8 for col in CANONICAL_ACCOUNTS_COLUMNS},
        infer_schema_length=0,
        truncate_ragged_lines=False,
    )

    header_audit = {
        "raw_header": raw_header,
        "bom_stripped": bom_stripped,
    }
    return df, header_audit


def _parse_iso_utc(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(dt.timezone.utc)


def _load_yaml_optional(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _value_counts_dict(df: pl.DataFrame, col_name: str, limit: int | None = None) -> dict[str, int]:
    vc = df.select(pl.col(col_name).fill_null("<NULL>")).group_by(col_name).len().sort("len", descending=True)
    if limit is not None:
        vc = vc.head(limit)
    return {str(row[0]): int(row[1]) for row in vc.iter_rows()}


def profile_and_audit_tail(
    tx_keyed: pl.DataFrame,
    accounts_keyed: pl.DataFrame | None,
    header_audit: dict[str, Any],
    tx_sha256: str,
    schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
    feature_schema_path: Path = Path("configs/feature_schema_v1.yaml"),
    profile_out_path: Path = Path("artifacts/data/dataset_profile.json"),
    tail_out_path: Path = Path("artifacts/data/tail_audit.parquet"),
) -> tuple[dict[str, Any], pl.DataFrame]:
    """Generate machine-readable HI-Small profile and preserve post-window tail rows verbatim."""
    schedule_cfg = _load_yaml_optional(schedule_config_path)
    feature_cfg = _load_yaml_optional(feature_schema_path)

    primary_split = schedule_cfg.get("primary_split", {})
    train_start_str = primary_split.get("train", ["2022-09-01T00:00:00Z"])[0]
    tail_start_str = primary_split.get("tail_audit_start", "2022-09-11T00:00:00Z")
    train_start = _parse_iso_utc(train_start_str)
    tail_start = _parse_iso_utc(tail_start_str)

    # Data quality counts
    null_counts = {col: int(tx_keyed[col].null_count()) for col in tx_keyed.columns}
    invalid_timestamp_count = int(tx_keyed["timestamp_utc"].null_count())
    invalid_label_count = int(
        tx_keyed.filter(~pl.col("is_laundering").is_in([0, 1]) | pl.col("is_laundering").is_null()).height
    )
    negative_amount_received = int(
        tx_keyed.filter(pl.col("amount_received").is_null() | (pl.col("amount_received") < 0)).height
    )
    negative_amount_paid = int(
        tx_keyed.filter(pl.col("amount_paid").is_null() | (pl.col("amount_paid") < 0)).height
    )

    dup_check_cols = CANONICAL_RAW_COLUMNS
    distinct_full_rows = tx_keyed.select(dup_check_cols).n_unique()
    duplicate_row_count = int(tx_keyed.height - distinct_full_rows)

    label_0_count = int(tx_keyed.filter(pl.col("is_laundering") == 0).height)
    label_1_count = int(tx_keyed.filter(pl.col("is_laundering") == 1).height)

    # Timestamp & daily distribution
    valid_ts = tx_keyed.filter(pl.col("timestamp_utc").is_not_null())
    min_ts = valid_ts["timestamp_utc"].min()
    max_ts = valid_ts["timestamp_utc"].max()
    daily_df = (
        valid_ts.with_columns(pl.col("timestamp_utc").dt.strftime("%Y-%m-%d").alias("day"))
        .group_by("day")
        .agg(
            [
                pl.len().alias("rows"),
                (pl.col("is_laundering") == 1).sum().alias("positives"),
            ]
        )
        .sort("day")
    )
    daily_counts = [
        {"day": str(r[0]), "rows": int(r[1]), "positives": int(r[2])} for r in daily_df.iter_rows()
    ]

    # Tail audit (preserve verbatim; never delete)
    pre_window_count = int(valid_ts.filter(pl.col("timestamp_utc") < train_start).height)
    tail_df = valid_ts.filter(pl.col("timestamp_utc") >= tail_start).with_columns(
        [
            pl.lit(tx_sha256).alias("source_file_sha256"),
            pl.lit("post_nominal_window_tail_audit").alias("exclusion_reason"),
        ]
    )
    tail_pos = int(tail_df.filter(pl.col("is_laundering") == 1).height)
    tail_out_path.parent.mkdir(parents=True, exist_ok=True)
    tail_df.write_parquet(tail_out_path)

    # Entities & self-transfers
    src_entities = tx_keyed["src_entity_key"].n_unique()
    dst_entities = tx_keyed["dst_entity_key"].n_unique()
    union_entities = (
        pl.concat(
            [
                tx_keyed.select(pl.col("src_entity_key").alias("entity_key")),
                tx_keyed.select(pl.col("dst_entity_key").alias("entity_key")),
            ],
            how="vertical",
        )["entity_key"]
        .n_unique()
    )
    self_transfers = int(tx_keyed.filter(pl.col("src_entity_key") == pl.col("dst_entity_key")).height)

    # Currency pairs & vocabulary audit vs frozen feature_schema_v1.yaml
    pair_df = tx_keyed.with_columns(
        (pl.col("payment_currency") + pl.lit(" -> ") + pl.col("receiving_currency")).alias("currency_pair")
    )
    observed_formats = set(tx_keyed["payment_format"].drop_nulls().unique().to_list())
    observed_currencies = set(tx_keyed["payment_currency"].drop_nulls().unique().to_list()) | set(
        tx_keyed["receiving_currency"].drop_nulls().unique().to_list()
    )

    vocab_cfg = feature_cfg.get("categorical_vocabularies", {})
    frozen_formats = set(vocab_cfg.get("payment_format", []))
    frozen_currencies = set(vocab_cfg.get("currencies", []))
    unknown_formats = sorted(observed_formats - frozen_formats) if frozen_formats else []
    unknown_currencies = sorted(observed_currencies - frozen_currencies) if frozen_currencies else []

    accounts_summary: dict[str, Any] = {"provided": False}
    if accounts_keyed is not None:
        accounts_summary = {
            "provided": True,
            "metadata_row_count": int(accounts_keyed.height),
            "distinct_normalized_bank_ids": int(accounts_keyed["bank_id_norm"].n_unique()),
            "distinct_composite_account_keys": int(accounts_keyed["entity_key"].n_unique()),
            "distinct_entity_ids": int(accounts_keyed["entity_id"].drop_nulls().n_unique())
            if "entity_id" in accounts_keyed.columns
            else 0,
            "note": "Row count in HI-Small_accounts.csv is distinct from unique transaction graph entities.",
        }

    profile: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "normalization_version": NORMALIZATION_VERSION,
        "transactions_sha256": tx_sha256,
        "header_audit": header_audit,
        "row_count": int(tx_keyed.height),
        "label_counts": {
            "is_laundering_0": label_0_count,
            "is_laundering_1": label_1_count,
            "invalid_label_rows": invalid_label_count,
            "positive_prevalence": float(label_1_count / tx_keyed.height) if tx_keyed.height > 0 else 0.0,
        },
        "timestamp_range": {
            "min_utc": min_ts.isoformat() if min_ts is not None else None,
            "max_utc": max_ts.isoformat() if max_ts is not None else None,
            "invalid_timestamp_count": invalid_timestamp_count,
            "pre_window_rows": pre_window_count,
            "daily_counts": daily_counts,
        },
        "tail_audit": {
            "tail_start_utc": tail_start_str,
            "tail_row_count": int(tail_df.height),
            "tail_positive_count": tail_pos,
            "tail_positive_rate": float(tail_pos / tail_df.height) if tail_df.height > 0 else 0.0,
            "tail_artifact_path": str(tail_out_path),
            "exclusion_reason": "post_nominal_window_tail_audit",
        },
        "bank_cardinalities": {
            "distinct_from_bank_raw": int(tx_keyed["raw_from_bank"].n_unique()),
            "distinct_to_bank_raw": int(tx_keyed["raw_to_bank"].n_unique()),
            "distinct_from_bank_norm": int(tx_keyed["src_bank_norm"].n_unique()),
            "distinct_to_bank_norm": int(tx_keyed["dst_bank_norm"].n_unique()),
        },
        "entity_cardinalities": {
            "distinct_src_composite_entities": int(src_entities),
            "distinct_dst_composite_entities": int(dst_entities),
            "distinct_union_composite_entities": int(union_entities),
            "self_transfer_rows": self_transfers,
        },
        "distributions": {
            "payment_format": _value_counts_dict(tx_keyed, "payment_format"),
            "payment_currency": _value_counts_dict(tx_keyed, "payment_currency"),
            "receiving_currency": _value_counts_dict(tx_keyed, "receiving_currency"),
            "top_currency_pairs": _value_counts_dict(pair_df, "currency_pair", limit=25),
        },
        "vocabulary_check": {
            "feature_schema_path": str(feature_schema_path),
            "unknown_payment_formats": unknown_formats,
            "unknown_currencies": unknown_currencies,
        },
        "data_quality": {
            "null_counts": null_counts,
            "negative_or_invalid_amount_received": negative_amount_received,
            "negative_or_invalid_amount_paid": negative_amount_paid,
            "duplicate_full_row_count": duplicate_row_count,
        },
        "accounts_metadata": accounts_summary,
    }

    profile_out_path.parent.mkdir(parents=True, exist_ok=True)
    profile_out_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    return profile, tail_df


def main() -> None:
    from ml.data.download_manifest import verify_raw_files

    parser = argparse.ArgumentParser(description="Profile HI-Small raw dataset and isolate timestamp tail.")
    parser.add_argument("--pin-config", type=Path, default=Path("configs/dataset_pin.yaml"))
    parser.add_argument("--schedule-config", type=Path, default=Path("configs/mlops_schedule.yaml"))
    parser.add_argument("--feature-schema", type=Path, default=Path("configs/feature_schema_v1.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/data"))
    args = parser.parse_args()

    manifest = verify_raw_files(args.pin_config, manifest_out_path=args.output_dir / "download_manifest.json")
    tx_path = Path(manifest["files"]["transactions"]["path"])
    acc_path = Path(manifest["files"]["accounts"]["path"])

    tx_raw, header_audit = load_raw_transactions_strict(tx_path)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    acc_raw, _ = load_raw_accounts_strict(acc_path)
    acc_keyed = enrich_accounts_with_keys(acc_raw)

    profile, _ = profile_and_audit_tail(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        header_audit=header_audit,
        tx_sha256=manifest["files"]["transactions"]["actual_sha256"],
        schedule_config_path=args.schedule_config,
        feature_schema_path=args.feature_schema,
        profile_out_path=args.output_dir / "dataset_profile.json",
        tail_out_path=args.output_dir / "tail_audit.parquet",
    )
    print(
        f"Profiled {profile['row_count']} rows "
        f"(pos={profile['label_counts']['is_laundering_1']}, "
        f"tail={profile['tail_audit']['tail_row_count']}) -> {args.output_dir / 'dataset_profile.json'}"
    )


if __name__ == "__main__":
    main()
