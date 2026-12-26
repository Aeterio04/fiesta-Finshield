"""Unit tests for BE-2 scheduler and pre-cycle data validation."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.mlops.data_validation import validate_bank_cycle_data
from backend.mlops.scheduler import MLOpsScheduler, in_half_open_window, parse_utc


def test_scheduler_expanding_windows_and_half_open_boundaries() -> None:
    scheduler = MLOpsScheduler(config_path="configs/mlops_schedule.yaml", label_delay_hours=0)
    cycles = scheduler.get_cycles()
    assert len(cycles) == 3

    c1, c2, c3 = cycles
    assert (c1.train_start, c1.train_end) == (parse_utc("2022-09-01T00:00:00Z"), parse_utc("2022-09-03T00:00:00Z"))
    assert (c1.eval_start, c1.eval_end) == (parse_utc("2022-09-03T00:00:00Z"), parse_utc("2022-09-05T00:00:00Z"))
    assert c1.formal_promotion_eval is False

    assert (c2.train_start, c2.train_end) == (parse_utc("2022-09-01T00:00:00Z"), parse_utc("2022-09-05T00:00:00Z"))
    assert (c2.eval_start, c2.eval_end) == (parse_utc("2022-09-05T00:00:00Z"), parse_utc("2022-09-07T00:00:00Z"))
    assert c2.formal_promotion_eval is False

    assert (c3.train_start, c3.train_end) == (parse_utc("2022-09-01T00:00:00Z"), parse_utc("2022-09-07T00:00:00Z"))
    assert (c3.eval_start, c3.eval_end) == (parse_utc("2022-09-07T00:00:00Z"), parse_utc("2022-09-09T00:00:00Z"))
    assert c3.formal_promotion_eval is True

    # Half-open boundary: end timestamp belongs to next window, not current window
    assert in_half_open_window("2022-09-01T00:00:00Z", c1.train_start, c1.train_end) is True
    assert in_half_open_window("2022-09-03T00:00:00Z", c1.train_start, c1.train_end) is False
    assert "label_delay_hours=0" in c1.label_delay_assumption


def test_scheduler_rejects_test_and_tail_windows() -> None:
    bad_cfg = {
        "outer_cadence": {
            "cycles": [
                {
                    "cycle_id": 4,
                    "train_window": ["2022-09-01T00:00:00Z", "2022-09-09T00:00:00Z"],
                    "eval_window": ["2022-09-09T00:00:00Z", "2022-09-11T00:00:00Z"],
                }
            ]
        }
    }
    with pytest.raises(ValueError, match="test .* or tail"):
        MLOpsScheduler(schedule_config=bad_cfg)

    scheduler = MLOpsScheduler(config_path="configs/mlops_schedule.yaml")
    c3 = scheduler.get_cycle(3)
    with pytest.raises(ValueError, match="Test or tail timestamp leaked"):
        scheduler.filter_eligible_timestamps(c3, ["2022-09-09T00:00:00Z"])
    with pytest.raises(ValueError, match="Test or tail timestamp leaked"):
        scheduler.filter_eligible_timestamps(c3, ["2022-09-12T00:00:00Z"])


def test_scheduler_label_delay_cutoff_and_data_validation() -> None:
    scheduler = MLOpsScheduler(config_path="configs/mlops_schedule.yaml", label_delay_hours=12)
    c1 = scheduler.get_cycle(1)
    assert c1.data_cutoff == parse_utc("2022-09-03T00:00:00Z")
    assert c1.label_availability_cutoff == parse_utc("2022-09-02T12:00:00Z")
    assert "12h" in c1.label_delay_assumption

    # Valid batch strictly before label_availability_cutoff
    ok_summary = validate_bank_cycle_data(
        bank_id="bank_A",
        cycle=c1,
        columns=["timestamp", "is_laundering", "f1", "f2"],
        feature_columns=["f1", "f2"],
        timestamps=["2022-09-01T10:00:00Z", "2022-09-02T11:59:00Z"],
        labels=[0, 1],
        expected_feature_columns=["f1", "f2"],
    )
    assert ok_summary.passed is True
    assert ok_summary.row_count == 2
    assert ok_summary.positive_count == 1

    # Immature label (between label_availability_cutoff and data_cutoff) fails validation
    bad_summary = validate_bank_cycle_data(
        bank_id="bank_A",
        cycle=c1,
        columns=["timestamp", "is_laundering", "f1", "f2"],
        feature_columns=["f1", "Is Laundering"],
        timestamps=["2022-09-02T18:00:00Z"],
        labels=[1],
        expected_feature_columns=["f1", "f2"],
    )
    assert bad_summary.passed is False
    assert any("Forbidden" in e for e in bad_summary.errors)
    assert any("label_availability_cutoff" in e for e in bad_summary.errors)
