"""Unit tests for DriftMonitor."""

from __future__ import annotations

from backend.mlops.monitoring import DriftMonitor


def test_monitoring_detects_drift_and_never_promotes() -> None:
    monitor = DriftMonitor(config_path="configs/mlops_schedule.yaml")

    base_vals = [0.1, 0.2, 0.3, 0.4, 0.5] * 20
    healthy = monitor.evaluate(
        baseline_features={"log_amount": base_vals},
        current_features={"log_amount": base_vals},
        baseline_velocity=base_vals,
        current_velocity=base_vals,
        baseline_payment_formats={"Wire": 50, "ACH": 50},
        current_payment_formats={"Wire": 50, "ACH": 50},
        baseline_scores=base_vals,
        current_scores=base_vals,
        expected_clients=4,
        participating_clients=4,
        rejected_messages=0,
        total_messages=20,
    )
    assert healthy.status == "healthy"
    assert healthy.retrain_recommended is False
    assert healthy.can_promote is False

    shifted = [0.85, 0.90, 0.95, 0.99] * 25
    drifted = monitor.evaluate(
        baseline_features={"log_amount": base_vals},
        current_features={"log_amount": shifted},
        baseline_velocity=base_vals,
        current_velocity=shifted,
        baseline_payment_formats={"Wire": 90, "ACH": 10},
        current_payment_formats={"Wire": 10, "ACH": 90},
        baseline_scores=base_vals,
        current_scores=shifted,
        expected_clients=4,
        participating_clients=3,
        rejected_messages=4,
        total_messages=20,
    )
    assert drifted.status == "retrain_recommended"
    assert drifted.retrain_recommended is True
    assert drifted.can_promote is False
    assert len(drifted.reasons) >= 4
