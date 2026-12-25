"""Strict state-machine parser and lossless joiner for HI-Small_Patterns.txt (PRD §2.6, §3.8, §9.7)."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import polars as pl

from ml.data.entity_index import normalize_bank_id
from ml.data.profile_hi_small import CANONICAL_RAW_COLUMNS, parse_timestamp_utc_expr

ALLOWED_TYPOLOGIES = frozenset(
    {
        "FAN-IN",
        "FAN-OUT",
        "CYCLE",
        "BIPARTITE",
        "STACK",
        "RANDOM",
        "SCATTER-GATHER",
        "GATHER-SCATTER",
    }
)

BEGIN_RE = re.compile(r"^BEGIN LAUNDERING ATTEMPT\s*-\s*([A-Z-]+)(?:\s*:\s*(.*))?$")
END_RE = re.compile(r"^END LAUNDERING ATTEMPT\s*-\s*([A-Z-]+)(?:\s*:\s*(.*))?$")

LOSS_KEY_FIELDS = CANONICAL_RAW_COLUMNS  # Exact 11 source-text fields; NO float reformatting.


class PatternParseError(ValueError):
    """Raised on any structural violation inside HI-Small_Patterns.txt."""


def build_lossless_join_key(raw_fields: list[str]) -> str:
    """Build deterministic lossless join key from exact raw CSV text fields.

    Preserves exact decimal precision (e.g., Bitcoin >2 decimal places) and exact account strings.
    """
    if len(raw_fields) != len(LOSS_KEY_FIELDS):
        raise PatternParseError(
            f"Expected {len(LOSS_KEY_FIELDS)} fields for lossless join key, got {len(raw_fields)}."
        )
    canonical = "\x1f".join(field.strip() for field in raw_fields)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_lossless_join_key_expr() -> pl.Expr:
    """Vectorized Polars expression matching build_lossless_join_key() canonical text."""
    return pl.concat_str(
        [pl.col(col).cast(pl.Utf8).str.strip_chars() for col in LOSS_KEY_FIELDS],
        separator="\x1f",
    )


def parse_patterns_file(patterns_path: Path) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Parse HI-Small_Patterns.txt using a strict state machine.

    Rejects:
    - nested BEGIN blocks
    - unmatched or mismatched END blocks
    - unknown typologies
    - empty attempts
    - malformed transaction lines (not 11 comma-separated fields)
    - non-empty lines outside a block
    - blank lines inside an open block
    - EOF while a block is still open
    """
    if not patterns_path.exists():
        raise FileNotFoundError(f"Patterns file not found: {patterns_path}")

    state = "OUTSIDE"
    pattern_id = 0
    current_typology: str | None = None
    current_detail: str | None = None
    current_block_count = 0
    tx_position = 0

    records: list[dict[str, Any]] = []
    typology_attempt_counts: dict[str, int] = {}

    with patterns_path.open("r", encoding="utf-8", errors="strict") as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            line = raw_line.rstrip("\r\n")
            stripped = line.strip()

            # Check BEGIN / END markers first in any state.
            begin_match = BEGIN_RE.match(stripped)
            if begin_match is not None:
                if state == "IN_BLOCK":
                    raise PatternParseError(
                        f"Line {line_no}: Nested BEGIN block inside open '{current_typology}' attempt (pattern_id={pattern_id})."
                    )
                typology = begin_match.group(1).strip()
                if typology not in ALLOWED_TYPOLOGIES:
                    raise PatternParseError(
                        f"Line {line_no}: Unknown laundering typology '{typology}'. "
                        f"Allowed: {sorted(ALLOWED_TYPOLOGIES)}"
                    )
                pattern_id += 1
                state = "IN_BLOCK"
                current_typology = typology
                detail = begin_match.group(2)
                current_detail = detail.strip() if detail else ""
                current_block_count = 0
                tx_position = 0
                typology_attempt_counts[typology] = typology_attempt_counts.get(typology, 0) + 1
                continue

            end_match = END_RE.match(stripped)
            if end_match is not None:
                if state == "OUTSIDE":
                    raise PatternParseError(f"Line {line_no}: Unmatched END block outside any attempt.")
                end_typology = end_match.group(1).strip()
                if end_typology != current_typology:
                    raise PatternParseError(
                        f"Line {line_no}: Mismatched END typology '{end_typology}' "
                        f"(expected '{current_typology}' for pattern_id={pattern_id})."
                    )
                if current_block_count == 0:
                    raise PatternParseError(
                        f"Line {line_no}: Empty laundering attempt block for pattern_id={pattern_id} ('{current_typology}')."
                    )
                state = "OUTSIDE"
                current_typology = None
                current_detail = None
                current_block_count = 0
                tx_position = 0
                continue

            if state == "OUTSIDE":
                if stripped == "":
                    continue
                raise PatternParseError(
                    f"Line {line_no}: Unexpected content outside BEGIN/END block: {stripped!r}"
                )

            # Inside an open block:
            if stripped == "":
                raise PatternParseError(
                    f"Line {line_no}: Unexpected blank line inside open '{current_typology}' attempt (pattern_id={pattern_id})."
                )

            fields = next(csv.reader([line]))
            if len(fields) != len(LOSS_KEY_FIELDS):
                raise PatternParseError(
                    f"Line {line_no}: Malformed pattern transaction row (expected {len(LOSS_KEY_FIELDS)} fields, "
                    f"got {len(fields)}): {line!r}"
                )

            canonical_key = "\x1f".join(f.strip() for f in fields)
            key_hash = hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()

            records.append(
                {
                    "pattern_id": pattern_id,
                    "typology": current_typology,
                    "attempt_detail": current_detail or "",
                    "tx_position": tx_position,
                    "source_line_no": line_no,
                    "raw_timestamp": fields[0].strip(),
                    "raw_from_bank": fields[1].strip(),
                    "src_account": fields[2].strip(),
                    "raw_to_bank": fields[3].strip(),
                    "dst_account": fields[4].strip(),
                    "src_bank_norm": normalize_bank_id(fields[1]),
                    "dst_bank_norm": normalize_bank_id(fields[3]),
                    "canonical_join_key": canonical_key,
                    "lossless_join_key_hash": key_hash,
                }
            )
            current_block_count += 1
            tx_position += 1

    if state != "OUTSIDE":
        raise PatternParseError(
            f"Unexpected EOF while inside open '{current_typology}' attempt (pattern_id={pattern_id})."
        )

    schema = {
        "pattern_id": pl.Int64,
        "typology": pl.Utf8,
        "attempt_detail": pl.Utf8,
        "tx_position": pl.Int64,
        "source_line_no": pl.Int64,
        "raw_timestamp": pl.Utf8,
        "raw_from_bank": pl.Utf8,
        "src_account": pl.Utf8,
        "raw_to_bank": pl.Utf8,
        "dst_account": pl.Utf8,
        "src_bank_norm": pl.Utf8,
        "dst_bank_norm": pl.Utf8,
        "canonical_join_key": pl.Utf8,
        "lossless_join_key_hash": pl.Utf8,
    }
    df = pl.DataFrame(records, schema=schema) if records else pl.DataFrame(schema=schema)

    parse_summary = {
        "total_attempts": pattern_id,
        "total_transaction_entries": df.height,
        "attempts_by_typology": dict(sorted(typology_attempt_counts.items())),
    }
    return df, parse_summary


def reconcile_patterns_with_transactions(
    patterns_df: pl.DataFrame,
    parse_summary: dict[str, Any],
    tx_owned: pl.DataFrame,
    tail_start_utc: dt.datetime | None = None,
    output_parquet: Path = Path("artifacts/data/pattern_memberships.parquet"),
    report_out_json: Path = Path("artifacts/data/pattern_reconciliation_report.json"),
) -> tuple[pl.DataFrame, dict[str, Any]]:
    """Join parsed pattern memberships to transactions via lossless raw-text keys and reconcile counts.

    Preserves multi-membership rows (a transaction appearing in >1 attempt keeps every row).
    Does NOT modify tx_owned or treat unmatched positive rows as negatives.
    """
    tx_keys = tx_owned.with_columns(build_lossless_join_key_expr().alias("canonical_join_key")).select(
        [
            "canonical_join_key",
            "raw_row_id",
            "timestamp_utc",
            "owner_client",
            "dst_client",
            "is_laundering",
        ]
    )

    # Aggregate tx key lookup preserving multiplicity for identical source CSV rows.
    tx_lookup = (
        tx_keys.sort("raw_row_id")
        .group_by("canonical_join_key")
        .agg(
            [
                pl.col("raw_row_id").first().alias("raw_row_id"),
                pl.len().cast(pl.Int64).alias("match_multiplicity"),
                pl.col("timestamp_utc").first().alias("matched_timestamp_utc"),
                pl.col("owner_client").first().alias("owner_client"),
                pl.col("dst_client").first().alias("dst_client"),
            ]
        )
    )

    joined = patterns_df.join(tx_lookup, on="canonical_join_key", how="left").with_columns(
        [
            parse_timestamp_utc_expr("raw_timestamp").alias("parsed_timestamp_utc"),
            pl.col("match_multiplicity").fill_null(0).cast(pl.Int64),
            pl.when(pl.col("raw_row_id").is_null())
            .then(pl.lit("unmatched"))
            .when(pl.col("match_multiplicity") == 1)
            .then(pl.lit("matched_unique"))
            .otherwise(pl.lit("matched_duplicate_source_row"))
            .alias("join_status"),
        ]
    )

    joined = joined.with_columns(
        pl.coalesce([pl.col("matched_timestamp_utc"), pl.col("parsed_timestamp_utc")]).alias("timestamp_utc")
    )

    if tail_start_utc is not None:
        joined = joined.with_columns(
            (pl.col("timestamp_utc").is_not_null() & (pl.col("timestamp_utc") >= tail_start_utc)).alias(
                "is_in_tail"
            )
        )
    else:
        joined = joined.with_columns(pl.lit(False).alias("is_in_tail"))

    out_cols = [
        "pattern_id",
        "typology",
        "attempt_detail",
        "tx_position",
        "source_line_no",
        "raw_row_id",
        "join_status",
        "match_multiplicity",
        "owner_client",
        "dst_client",
        "timestamp_utc",
        "raw_timestamp",
        "is_in_tail",
        "src_bank_norm",
        "src_account",
        "dst_bank_norm",
        "dst_account",
        "lossless_join_key_hash",
    ]
    out_df = joined.select(out_cols).sort(["pattern_id", "tx_position"])

    output_parquet.parent.mkdir(parents=True, exist_ok=True)
    out_df.write_parquet(output_parquet)

    # Reconciliation metrics
    matched_df = out_df.filter(pl.col("raw_row_id").is_not_null())
    unmatched_df = out_df.filter(pl.col("raw_row_id").is_null())
    duplicate_key_matches = out_df.filter(pl.col("join_status") == "matched_duplicate_source_row").height

    # Multi-membership: same raw_row_id appears in >1 distinct pattern_id
    multi_membership_tx_count = (
        matched_df.group_by("raw_row_id")
        .agg(pl.col("pattern_id").n_unique().alias("n_patterns"))
        .filter(pl.col("n_patterns") > 1)
        .height
    )

    # Positive laundering reconciliation (key-level & row-level)
    matched_keys_df = joined.filter(pl.col("raw_row_id").is_not_null()).select("canonical_join_key").unique()
    pos_tx_keys = tx_keys.filter(pl.col("is_laundering") == 1)
    total_positives = pos_tx_keys.height
    positives_with_pattern = pos_tx_keys.join(matched_keys_df, on="canonical_join_key", how="semi").height
    positives_without_pattern = total_positives - positives_with_pattern

    # Cross-consortium attempt coverage
    attempt_clients = matched_df.group_by("pattern_id").agg(
        [
            pl.concat_list([pl.col("owner_client"), pl.col("dst_client")])
            .list.explode()
            .drop_nulls()
            .n_unique()
            .alias("n_clients"),
            pl.col("typology").first().alias("typology"),
            pl.col("is_in_tail").any().alias("has_tail_tx"),
        ]
    )
    cross_consortium_attempts = attempt_clients.filter(pl.col("n_clients") > 1).height
    total_attempts = int(parse_summary["total_attempts"])

    entries_by_typology_df = out_df.group_by("typology").len().sort("typology")
    entries_by_typology = {str(r[0]): int(r[1]) for r in entries_by_typology_df.iter_rows()}

    unmatched_samples = [
        {
            "pattern_id": int(r[0]),
            "typology": str(r[1]),
            "source_line_no": int(r[2]),
            "raw_timestamp": str(r[3]),
        }
        for r in unmatched_df.select(["pattern_id", "typology", "source_line_no", "raw_timestamp"])
        .head(20)
        .iter_rows()
    ]

    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_attempts": total_attempts,
        "total_pattern_entries": int(out_df.height),
        "attempts_by_typology": parse_summary["attempts_by_typology"],
        "entries_by_typology": entries_by_typology,
        "join_reconciliation": {
            "matched_entries": int(matched_df.height),
            "unmatched_entries": int(unmatched_df.height),
            "matched_duplicate_source_row_entries": int(duplicate_key_matches),
            "multi_membership_transactions": int(multi_membership_tx_count),
            "join_coverage_rate": float(matched_df.height / out_df.height) if out_df.height > 0 else 0.0,
            "unmatched_samples": unmatched_samples,
        },
        "positive_label_reconciliation": {
            "total_is_laundering_1_rows": int(total_positives),
            "positive_rows_with_pattern_membership": int(positives_with_pattern),
            "positive_rows_without_pattern_membership": int(positives_without_pattern),
            "note": (
                "HI-Small_Patterns.txt is partial typology attribution. "
                "Positive Is Laundering=1 rows without a pattern match remain positive labels."
            ),
        },
        "cross_consortium_attempts": {
            "cross_consortium_attempt_count": int(cross_consortium_attempts),
            "total_attempts": total_attempts,
            "cross_consortium_attempt_share": (
                float(cross_consortium_attempts / total_attempts) if total_attempts > 0 else 0.0
            ),
            "attempts_touching_tail_window": int(attempt_clients.filter(pl.col("has_tail_tx")).height),
        },
        "output_parquet": str(output_parquet),
    }

    report_out_json.parent.mkdir(parents=True, exist_ok=True)
    report_out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return out_df, report
