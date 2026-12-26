"""Pre-cycle local schema, cut-off, and label-maturity data validation (PRD 11.5).

Returns aggregate counts/status only — never raw transactions or identifiers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence

from backend.mlops.scheduler import MLOpsScheduler, ScheduledCycle, parse_utc

FORBIDDEN_FEATURE_COLUMNS = frozenset(
    {
        "Is Laundering",
        "Account",
        "Account.1",
        "src_account",
        "dst_account",
        "From Bank",
        "To Bank",
        "Account Number",
        "Entity ID",
        "Entity Name",
        "pattern_id",
        "pattern_type",
    }
)


@dataclass(frozen=True)
class DataValidationSummary:
    """Aggregate-only pre-cycle validation report for one consortium bank."""

    bank_id: str
    cycle_id: int
    passed: bool
    row_count: int
    positive_count: int
    min_timestamp: str | None
    max_timestamp: str | None
    data_cutoff: str
    label_availability_cutoff: str
    label_delay_assumption: str
    errors: list[str]


def validate_bank_cycle_data(
    bank_id: str,
    cycle: ScheduledCycle,
    columns: Sequence[str],
    feature_columns: Sequence[str],
    timestamps: Sequence[datetime | str],
    labels: Sequence[int],
    expected_feature_columns: Sequence[str] | None = None,
) -> DataValidationSummary:
    """Validate local schema, cut-off boundaries, and label maturity; return aggregate summary only."""
    errors: list[str] = []

    if len(timestamps) != len(labels):
        errors.append(f"Timestamp count ({len(timestamps)}) != label count ({len(labels)})")

    if expected_feature_columns is not None and list(feature_columns) != list(expected_feature_columns):
        errors.append("Local feature column order/names do not match shared contract")

    forbidden_present = [col for col in feature_columns if col in FORBIDDEN_FEATURE_COLUMNS]
    if forbidden_present:
        errors.append(f"Forbidden target/identifier columns found in feature_columns: {forbidden_present}")

    required_cols = {"timestamp", "is_laundering"}
    col_lower = {c.lower() for c in columns}
    missing_req = [c for c in required_cols if c not in col_lower]
    if missing_req:
        errors.append(f"Missing required canonical columns: {missing_req}")

    parsed_ts: list[datetime] = []
    out_of_window = 0
    immature_labels = 0
    test_or_tail_leaks = 0
    for ts in timestamps:
        dt = parse_utc(ts)
        parsed_ts.append(dt)
        if dt >= MLOpsScheduler.TEST_WINDOW_START:
            test_or_tail_leaks += 1
        if dt < cycle.train_start or dt >= cycle.data_cutoff:
            out_of_window += 1
        if dt >= cycle.label_availability_cutoff:
            immature_labels += 1

    if test_or_tail_leaks > 0:
        errors.append(f"Detected {test_or_tail_leaks} rows from untouched test/tail (>= 2022-09-09)")
    if out_of_window > 0:
        errors.append(
            f"Detected {out_of_window} rows outside half-open train window "
            f"[{cycle.train_start.isoformat()}, {cycle.data_cutoff.isoformat()})"
        )
    if immature_labels > 0:
        errors.append(
            f"Detected {immature_labels} rows at/after label_availability_cutoff "
            f"{cycle.label_availability_cutoff.isoformat()}"
        )

    pos_count = 0
    invalid_labels = 0
    for lbl in labels:
        if lbl not in (0, 1):
            invalid_labels += 1
        elif lbl == 1:
            pos_count += 1
    if invalid_labels > 0:
        errors.append(f"Detected {invalid_labels} non-binary labels")

    if not parsed_ts:
        errors.append("Empty training dataset for cycle")

    return DataValidationSummary(
        bank_id=bank_id,
        cycle_id=cycle.cycle_id,
        passed=len(errors) == 0,
        row_count=len(labels),
        positive_count=pos_count,
        min_timestamp=min(parsed_ts).isoformat() if parsed_ts else None,
        max_timestamp=max(parsed_ts).isoformat() if parsed_ts else None,
        data_cutoff=cycle.data_cutoff.isoformat(),
        label_availability_cutoff=cycle.label_availability_cutoff.isoformat(),
        label_delay_assumption=cycle.label_delay_assumption,
        errors=errors,
    )
