"""Chronological half-open 6/2/2 split (Train 1-6, Val 7-8, Test 9-10 Sep) + tail exclusion (PRD §4.2-§4.4)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from ml.data.download_manifest import compute_sha256
from ml.data.partition import CONSORTIUM_CLIENTS

CANONICAL_SPLIT_COLUMNS = [
    "raw_row_id",
    "timestamp_utc",
    "raw_timestamp",
    "raw_from_bank",
    "src_bank_norm",
    "src_account",
    "src_entity_key",
    "raw_to_bank",
    "dst_bank_norm",
    "dst_account",
    "dst_entity_key",
    "owner_client",
    "dst_client",
    "is_cross_consortium",
    "amount_received",
    "receiving_currency",
    "amount_paid",
    "payment_currency",
    "payment_format",
    "is_laundering",
]

FORBIDDEN_LEAKAGE_COLUMNS = frozenset({"pattern_id", "typology", "attempt_detail", "entity_id", "entity_name"})


def _parse_iso_utc(ts_str: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(dt.timezone.utc)


def load_split_boundaries(schedule_config_path: Path = Path("configs/mlops_schedule.yaml")) -> dict[str, Any]:
    """Load half-open chronological split boundaries and outer cycle windows from frozen config."""
    cfg = yaml.safe_load(schedule_config_path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or "primary_split" not in cfg:
        raise ValueError(f"Missing 'primary_split' in {schedule_config_path}")

    ps = cfg["primary_split"]
    boundaries = {
        "train": (_parse_iso_utc(ps["train"][0]), _parse_iso_utc(ps["train"][1])),
        "val": (_parse_iso_utc(ps["val"][0]), _parse_iso_utc(ps["val"][1])),
        "test": (_parse_iso_utc(ps["test"][0]), _parse_iso_utc(ps["test"][1])),
        "tail_audit_start": _parse_iso_utc(ps["tail_audit_start"]),
        "raw_strings": ps,
        "outer_cycles": cfg.get("outer_cadence", {}).get("cycles", []),
        "min_val_positives_per_bank": int(
            cfg.get("promotion_gates", {}).get("min_val_positives_per_bank", 20)
        ),
    }

    # Sanity-check contiguity of half-open intervals [train_s, train_e), [val_s, val_e), [test_s, test_e)
    if not (
        boundaries["train"][0] < boundaries["train"][1] == boundaries["val"][0]
        and boundaries["val"][0] < boundaries["val"][1] == boundaries["test"][0]
        and boundaries["test"][0] < boundaries["test"][1] <= boundaries["tail_audit_start"]
    ):
        raise ValueError(f"Non-contiguous or invalid split boundaries in {schedule_config_path}: {ps}")

    return boundaries


def assign_split_labels(
    tx_owned: pl.DataFrame,
    boundaries: dict[str, Any],
) -> pl.DataFrame:
    """Assign each transaction row to train / val / test / tail_audit using half-open [start, end) rules."""
    train_s, train_e = boundaries["train"]
    val_s, val_e = boundaries["val"]
    test_s, test_e = boundaries["test"]
    tail_s = boundaries["tail_audit_start"]

    if tx_owned["timestamp_utc"].null_count() > 0:
        raise ValueError("Cannot split dataframe containing null timestamps.")

    pre_window = tx_owned.filter(pl.col("timestamp_utc") < train_s).height
    if pre_window > 0:
        raise ValueError(f"Found {pre_window} rows strictly earlier than train_start ({train_s.isoformat()}).")

    gap_rows = tx_owned.filter((pl.col("timestamp_utc") >= test_e) & (pl.col("timestamp_utc") < tail_s)).height
    if gap_rows > 0:
        raise ValueError(
            f"Found {gap_rows} rows in gap between test_end ({test_e.isoformat()}) and tail_start ({tail_s.isoformat()})."
        )

    return tx_owned.with_columns(
        pl.when((pl.col("timestamp_utc") >= train_s) & (pl.col("timestamp_utc") < train_e))
        .then(pl.lit("train"))
        .when((pl.col("timestamp_utc") >= val_s) & (pl.col("timestamp_utc") < val_e))
        .then(pl.lit("val"))
        .when((pl.col("timestamp_utc") >= test_s) & (pl.col("timestamp_utc") < test_e))
        .then(pl.lit("test"))
        .when(pl.col("timestamp_utc") >= tail_s)
        .then(pl.lit("tail_audit"))
        .otherwise(pl.lit("unassigned"))
        .alias("split")
    )


def run_chronological_split(
    tx_owned: pl.DataFrame,
    output_dir: Path = Path("artifacts/data"),
    schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
    clients: list[str] | None = None,
    tx_sha256: str = "",
) -> dict[str, Any]:
    """Create 12 per-bank chronological split Parquets (bank_{A..D}_{train,val,test}.parquet) + split_manifest.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    client_list = list(clients) if clients is not None else list(CONSORTIUM_CLIENTS)
    boundaries = load_split_boundaries(schedule_config_path)

    leaked = sorted(set(CANONICAL_SPLIT_COLUMNS) & FORBIDDEN_LEAKAGE_COLUMNS)
    if leaked:
        raise AssertionError(f"Forbidden leakage columns in split schema: {leaked}")

    missing_cols = set(CANONICAL_SPLIT_COLUMNS) - set(tx_owned.columns)
    if missing_cols:
        raise ValueError(f"tx_owned missing required canonical columns: {sorted(missing_cols)}")

    labeled = assign_split_labels(tx_owned, boundaries)
    if labeled.filter(pl.col("split") == "unassigned").height > 0:
        raise AssertionError("Unassigned rows remain after chronological split assignment.")

    split_names = ("train", "val", "test")
    split_artifacts: dict[str, dict[str, Any]] = {}
    per_split_totals: dict[str, dict[str, Any]] = {}
    per_bank_stats: dict[str, dict[str, Any]] = {c: {} for c in client_list}

    seen_row_ids: set[int] = set()
    main_row_total = 0
    main_pos_total = 0

    for split_name in split_names:
        split_df = labeled.filter(pl.col("split") == split_name)
        s_rows = int(split_df.height)
        s_pos = int(split_df.filter(pl.col("is_laundering") == 1).height)
        s_min = split_df["timestamp_utc"].min()
        s_max = split_df["timestamp_utc"].max()
        per_split_totals[split_name] = {
            "row_count": s_rows,
            "positive_count": s_pos,
            "prevalence": float(s_pos / s_rows) if s_rows > 0 else 0.0,
            "min_timestamp_utc": s_min.isoformat() if s_min is not None else None,
            "max_timestamp_utc": s_max.isoformat() if s_max is not None else None,
        }

        for client_id in client_list:
            part = (
                split_df.filter(pl.col("owner_client") == client_id)
                .select(CANONICAL_SPLIT_COLUMNS)
                .sort(["timestamp_utc", "raw_row_id"])
            )
            # Disjointness invariant
            part_ids = set(part["raw_row_id"].to_list())
            if len(part_ids) != part.height or (seen_row_ids & part_ids):
                raise AssertionError(f"Duplicate raw_row_id detected while writing {client_id}_{split_name}!")
            seen_row_ids |= part_ids

            out_path = output_dir / f"{client_id}_{split_name}.parquet"
            part.write_parquet(out_path)

            c_rows = int(part.height)
            c_pos = int(part.filter(pl.col("is_laundering") == 1).height)
            main_row_total += c_rows
            main_pos_total += c_pos

            per_bank_stats[client_id][split_name] = {
                "row_count": c_rows,
                "positive_count": c_pos,
                "prevalence": float(c_pos / c_rows) if c_rows > 0 else 0.0,
                "path": str(out_path),
            }
            split_artifacts[f"{client_id}_{split_name}"] = {
                "path": str(out_path),
                "sha256": compute_sha256(out_path),
                "row_count": c_rows,
                "positive_count": c_pos,
            }

    tail_df = labeled.filter(pl.col("split") == "tail_audit")
    tail_rows = int(tail_df.height)
    tail_pos = int(tail_df.filter(pl.col("is_laundering") == 1).height)
    tail_ids = set(tail_df["raw_row_id"].to_list())
    if seen_row_ids & tail_ids:
        raise AssertionError("Overlap detected between main splits and tail_audit rows!")

    source_rows = int(tx_owned.height)
    source_pos = int(tx_owned.filter(pl.col("is_laundering") == 1).height)

    rows_reconciled = (main_row_total + tail_rows) == source_rows
    pos_reconciled = (main_pos_total + tail_pos) == source_pos
    if not (rows_reconciled and pos_reconciled):
        raise AssertionError(
            f"Split reconciliation failed: rows {main_row_total}+{tail_rows} != {source_rows}, "
            f"pos {main_pos_total}+{tail_pos} != {source_pos}"
        )

    min_val_pos = boundaries["min_val_positives_per_bank"]
    val_support_check = {
        c: (per_bank_stats[c]["val"]["positive_count"] >= min_val_pos) for c in client_list
    }

    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "transactions_sha256": tx_sha256,
        "schedule_config_path": str(schedule_config_path),
        "boundary_policy": "half_open_utc_[start,end)",
        "sort_order": ["timestamp_utc", "raw_row_id"],
        "natural_class_balance_preserved": True,
        "canonical_columns": CANONICAL_SPLIT_COLUMNS,
        "boundaries": boundaries["raw_strings"],
        "outer_cycles": boundaries["outer_cycles"],
        "split_totals": per_split_totals,
        "main_window_total": {
            "row_count": main_row_total,
            "positive_count": main_pos_total,
            "prevalence": float(main_pos_total / main_row_total) if main_row_total > 0 else 0.0,
        },
        "tail_audit_summary": {
            "row_count": tail_rows,
            "positive_count": tail_pos,
            "positive_rate": float(tail_pos / tail_rows) if tail_rows > 0 else 0.0,
            "exclusion_reason": "post_nominal_window_tail_audit",
        },
        "per_bank": per_bank_stats,
        "promotion_gate_val_support_check": {
            "min_val_positives_per_bank": min_val_pos,
            "by_bank": val_support_check,
            "all_banks_meet_minimum": all(val_support_check.values()),
        },
        "reconciliation": {
            "source_rows": source_rows,
            "main_plus_tail_rows": main_row_total + tail_rows,
            "rows_reconciled": rows_reconciled,
            "source_positives": source_pos,
            "main_plus_tail_positives": main_pos_total + tail_pos,
            "positives_reconciled": pos_reconciled,
            "pairwise_disjoint_raw_row_ids": True,
        },
        "artifacts": split_artifacts,
    }

    manifest_path = output_dir / "split_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
