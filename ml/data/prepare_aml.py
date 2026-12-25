"""End-to-end HI-Small data preparation entrypoint (PRD §4.1, ML-1 Day 1)."""

from __future__ import annotations

import argparse
import datetime as dt
import time
from pathlib import Path
from typing import Any

from ml.data.download_manifest import verify_raw_files
from ml.data.entity_index import (
    build_entity_index,
    enrich_accounts_with_keys,
    enrich_transactions_with_keys,
)
from ml.data.parse_patterns import parse_patterns_file, reconcile_patterns_with_transactions
from ml.data.partition import run_partition
from ml.data.profile_hi_small import (
    load_raw_accounts_strict,
    load_raw_transactions_strict,
    profile_and_audit_tail,
)
from ml.data.split import load_split_boundaries, run_chronological_split


def prepare_aml(
    pin_config: Path = Path("configs/dataset_pin.yaml"),
    schedule_config: Path = Path("configs/mlops_schedule.yaml"),
    feature_schema: Path = Path("configs/feature_schema_v1.yaml"),
    seeds_config: Path = Path("configs/seeds.yaml"),
    output_dir: Path = Path("artifacts/data"),
    force_repartition: bool = False,
) -> dict[str, Any]:
    """Execute Phases 1-4 sequentially with strict validation at every stage."""
    t_start = time.perf_counter()
    timings: dict[str, float] = {}
    output_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Verify pinned raw files & SHA-256 checksums
    t0 = time.perf_counter()
    download_manifest = verify_raw_files(
        pin_config_path=pin_config,
        manifest_out_path=output_dir / "download_manifest.json",
    )
    tx_path = Path(download_manifest["files"]["transactions"]["path"])
    acc_path = Path(download_manifest["files"]["accounts"]["path"])
    pat_path = Path(download_manifest["files"]["patterns"]["path"])
    tx_sha256 = download_manifest["files"]["transactions"]["actual_sha256"]
    raw_hashes = {k: v["actual_sha256"] for k, v in download_manifest["files"].items()}
    timings["step_1_verify_manifest_sec"] = round(time.perf_counter() - t0, 3)
    print(f"[1/6] Verified raw file hashes ({timings['step_1_verify_manifest_sec']}s)")

    # Step 2: Strict load (positional duplicate rename, string IDs) + key enrichment
    t0 = time.perf_counter()
    tx_raw, header_audit = load_raw_transactions_strict(tx_path)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    acc_raw, _ = load_raw_accounts_strict(acc_path)
    acc_keyed = enrich_accounts_with_keys(acc_raw)
    timings["step_2_strict_load_and_keys_sec"] = round(time.perf_counter() - t0, 3)
    print(
        f"[2/6] Loaded {tx_keyed.height:,} tx rows and {acc_keyed.height:,} account rows "
        f"({timings['step_2_strict_load_and_keys_sec']}s)"
    )

    # Step 3: Dataset profile & 11-18 Sep tail preservation
    t0 = time.perf_counter()
    profile, _ = profile_and_audit_tail(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        header_audit=header_audit,
        tx_sha256=tx_sha256,
        schedule_config_path=schedule_config,
        feature_schema_path=feature_schema,
        profile_out_path=output_dir / "dataset_profile.json",
        tail_out_path=output_dir / "tail_audit.parquet",
    )
    timings["step_3_profile_and_tail_sec"] = round(time.perf_counter() - t0, 3)
    print(
        f"[3/6] Profiled dataset (pos={profile['label_counts']['is_laundering_1']:,}, "
        f"tail={profile['tail_audit']['tail_row_count']:,}) "
        f"({timings['step_3_profile_and_tail_sec']}s)"
    )

    # Step 4: Deterministic target-independent LPT 4-bank partitioning + 10 invariants
    t0 = time.perf_counter()
    tx_owned, _, partition_manifest = run_partition(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        output_dir=output_dir,
        raw_file_hashes=raw_hashes,
        force_repartition=force_repartition,
        seeds_config_path=seeds_config,
    )
    # Build composite entity index enriched with client mapping
    from ml.data.partition import load_persisted_mapping

    mapping_df = load_persisted_mapping(output_dir / "source_bank_to_client.csv")
    _, entity_stats = build_entity_index(
        tx_keyed=tx_keyed,
        accounts_keyed=acc_keyed,
        output_parquet=output_dir / "entity_index.parquet",
        stats_out_json=output_dir / "entity_index_stats.json",
        bank_to_client=mapping_df,
    )
    timings["step_4_partition_and_entity_index_sec"] = round(time.perf_counter() - t0, 3)
    print(
        f"[4/6] Partitioned across 4 banks (invariants_passed={partition_manifest['invariants_passed']}, "
        f"cross_tx_share={partition_manifest['cross_consortium_summary']['cross_consortium_tx_share']:.4f}) "
        f"({timings['step_4_partition_and_entity_index_sec']}s)"
    )

    # Step 5: Strict Patterns.txt state-machine parsing & lossless join reconciliation
    t0 = time.perf_counter()
    patterns_df, parse_summary = parse_patterns_file(pat_path)
    boundaries = load_split_boundaries(schedule_config)
    tail_start: dt.datetime = boundaries["tail_audit_start"]
    _, pattern_report = reconcile_patterns_with_transactions(
        patterns_df=patterns_df,
        parse_summary=parse_summary,
        tx_owned=tx_owned,
        tail_start_utc=tail_start,
        output_parquet=output_dir / "pattern_memberships.parquet",
        report_out_json=output_dir / "pattern_reconciliation_report.json",
    )
    timings["step_5_parse_and_reconcile_patterns_sec"] = round(time.perf_counter() - t0, 3)
    print(
        f"[5/6] Parsed {pattern_report['total_attempts']} attempts / "
        f"{pattern_report['total_pattern_entries']} entries "
        f"(unmatched={pattern_report['join_reconciliation']['unmatched_entries']}) "
        f"({timings['step_5_parse_and_reconcile_patterns_sec']}s)"
    )

    # Step 6: Half-open chronological 6/2/2 split -> 12 bank Parquets + split_manifest.json
    t0 = time.perf_counter()
    split_manifest = run_chronological_split(
        tx_owned=tx_owned,
        output_dir=output_dir,
        schedule_config_path=schedule_config,
        tx_sha256=tx_sha256,
    )
    timings["step_6_chronological_split_sec"] = round(time.perf_counter() - t0, 3)
    timings["total_sec"] = round(time.perf_counter() - t_start, 3)
    print(
        f"[6/6] Wrote 12 split Parquets -> {output_dir} "
        f"(total={timings['total_sec']}s)"
    )

    return {
        "download_manifest": download_manifest,
        "dataset_profile": profile,
        "entity_stats": entity_stats,
        "partition_manifest": partition_manifest,
        "pattern_report": pattern_report,
        "split_manifest": split_manifest,
        "timings_sec": timings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FinShield HI-Small end-to-end data preparation pipeline.")
    parser.add_argument("--pin-config", type=Path, default=Path("configs/dataset_pin.yaml"))
    parser.add_argument("--schedule-config", type=Path, default=Path("configs/mlops_schedule.yaml"))
    parser.add_argument("--feature-schema", type=Path, default=Path("configs/feature_schema_v1.yaml"))
    parser.add_argument("--seeds-config", type=Path, default=Path("configs/seeds.yaml"))
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/data"))
    parser.add_argument(
        "--force-repartition",
        action="store_true",
        help="Regenerate source_bank_to_client.csv even if a persisted mapping already exists.",
    )
    args = parser.parse_args()

    prepare_aml(
        pin_config=args.pin_config,
        schedule_config=args.schedule_config,
        feature_schema=args.feature_schema,
        seeds_config=args.seeds_config,
        output_dir=args.output_dir,
        force_repartition=args.force_repartition,
    )


if __name__ == "__main__":
    main()
