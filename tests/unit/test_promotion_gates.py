"""Unit tests for BE-2 validation-only promotion gates."""

from __future__ import annotations

import math

from backend.mlops.promotion_gates import PromotionGateEvaluator, load_promotion_gate_config
from shared import FEATURE_SCHEMA_VERSION


def _valid_per_bank(positives: int = 30, recall: float = 0.60, fpr: float = 0.02) -> dict:
    return {
        f"bank_{c}": {"pr_auc": 0.35, "recall": recall, "fpr": fpr, "val_positives": positives}
        for c in "ABCD"
    }


def _valid_hashes() -> dict:
    return {
        "data_release_hash": "d1",
        "code_commit": "c1",
        "config_hash": "g1",
        "checksum_sha256": "s1",
    }


def test_promotion_gates_pass_with_valid_val_metrics() -> None:
    evaluator = PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml")
    outcome = evaluator.evaluate(
        model_version="v0.2.0",
        candidate_global_metrics={"pr_auc": 0.36, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012},
        candidate_per_bank_metrics=_valid_per_bank(positives=35, recall=0.60, fpr=0.02),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        reproducibility_hashes=_valid_hashes(),
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 6.0},
        baseline_global_metrics={"pr_auc": 0.35, "recall": 0.59, "fpr": 0.02, "brier_score": 0.012},
        baseline_per_bank_metrics=_valid_per_bank(positives=35, recall=0.59, fpr=0.02),
        weights={"w": [0.1, -0.2]},
        metrics_split="val",
    )
    assert outcome.decision == "approved"
    assert outcome.result.overall_passed is True
    assert all(c.passed for c in outcome.result.checks)


def test_promotion_gates_defer_when_bank_has_too_few_positives() -> None:
    evaluator = PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml")
    per_bank = _valid_per_bank(positives=30)
    per_bank["bank_B"]["val_positives"] = 5  # Below min_val_positives_per_bank=20

    outcome = evaluator.evaluate(
        model_version="v0.2.0",
        candidate_global_metrics={"pr_auc": 0.36, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012},
        candidate_per_bank_metrics=per_bank,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        reproducibility_hashes=_valid_hashes(),
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 6.0},
        baseline_global_metrics={"pr_auc": 0.35, "recall": 0.59, "fpr": 0.02, "brier_score": 0.012},
        baseline_per_bank_metrics=_valid_per_bank(positives=30, recall=0.59),
        metrics_split="val",
    )
    assert outcome.decision == "deferred"
    assert outcome.result.overall_passed is False
    pos_check = next(c for c in outcome.result.checks if c.gate_name == "min_val_positives_per_bank")
    assert pos_check.passed is False
    assert "DEFERRED" in (pos_check.details or "")


def test_promotion_gates_reject_per_bank_regression_fpr_calibration_privacy_schema_and_nan() -> None:
    evaluator = PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml")
    per_bank = _valid_per_bank(positives=30, recall=0.60, fpr=0.02)
    per_bank["bank_C"]["recall"] = 0.50  # Regression of 0.10 > 0.03
    per_bank["bank_D"]["fpr"] = 0.08     # Exceeds 0.05 budget

    outcome = evaluator.evaluate(
        model_version="v0.2.0",
        candidate_global_metrics={"pr_auc": 0.30, "recall": 0.55, "fpr": 0.02, "brier_score": 0.08},
        candidate_per_bank_metrics=per_bank,
        feature_schema_version="v0.9.9",
        reproducibility_hashes={"data_release_hash": "d1"},
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 25.0},
        baseline_global_metrics={"pr_auc": 0.35, "recall": 0.60, "fpr": 0.02, "brier_score": 0.01},
        baseline_per_bank_metrics=_valid_per_bank(positives=30, recall=0.60),
        weights={"w": [math.nan]},
        metrics_split="test",
    )
    assert outcome.decision == "rejected"
    assert outcome.result.overall_passed is False
    failed_gates = {c.gate_name: c.details for c in outcome.result.checks if not c.passed}
    assert "validation_only_metrics" in failed_gates
    assert "schema_compatibility" in failed_gates
    assert "finite_tensor_integrity" in failed_gates
    assert "reproducibility_hashes" in failed_gates
    assert "global_pr_auc_and_recall" in failed_gates
    assert "per_bank_recall_regression" in failed_gates
    assert "fpr_alert_budget" in failed_gates
    assert "calibration_brier_score" in failed_gates
    assert "privacy_budget" in failed_gates


def test_promotion_gates_reject_missing_config_threshold_or_missing_metric() -> None:
    cfg = load_promotion_gate_config("configs/mlops_schedule.yaml")
    del cfg["max_fpr_alert_budget"]
    evaluator = PromotionGateEvaluator(gate_config=cfg)
    outcome = evaluator.evaluate(
        model_version="v0.2.0",
        candidate_global_metrics={"pr_auc": 0.36, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012},
        candidate_per_bank_metrics=_valid_per_bank(),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        reproducibility_hashes=_valid_hashes(),
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 6.0},
        is_initial_baseline=True,
    )
    assert outcome.decision == "rejected"
    assert outcome.result.overall_passed is False
    assert outcome.result.checks[-1].gate_name == "config_thresholds_present"
    assert "max_fpr_alert_budget" in (outcome.result.checks[-1].details or "")

    # Missing metric rejects too
    evaluator_full = PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml")
    outcome2 = evaluator_full.evaluate(
        model_version="v0.2.0",
        candidate_global_metrics={"pr_auc": 0.36},  # missing recall, fpr, brier_score
        candidate_per_bank_metrics=_valid_per_bank(),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        reproducibility_hashes=_valid_hashes(),
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 6.0},
        is_initial_baseline=True,
    )
    assert outcome2.decision == "rejected"
    assert outcome2.result.overall_passed is False
    failed_2 = {c.gate_name: c.details or "" for c in outcome2.result.checks if not c.passed}
    assert "Missing required global validation metric" in failed_2["global_pr_auc_and_recall"]
    assert "missing global fpr" in failed_2["fpr_alert_budget"]
    assert "Missing global brier_score" in failed_2["calibration_brier_score"]
