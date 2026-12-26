"""Unit tests for BE-2 MLflow Model Registry wrapper."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.registry_models import (
    ModelLineageRecord,
    ModelStatus,
    PromotionGateCheck,
    PromotionGateResult,
    RollbackEvent,
)


def _sample_weights() -> dict:
    return {"w1": [[0.1, -0.2], [0.3, 0.4]], "b1": [0.01, -0.01]}


def _make_lineage(version: str, weights: dict, parent: str | None = None) -> ModelLineageRecord:
    return ModelLineageRecord(
        model_name="finshield_global_mlp",
        model_version=version,
        status=ModelStatus.CANDIDATE,
        artifact_ref=f"artifacts/models/{version}/weights.json",
        checksum_sha256=compute_weights_sha256(weights),
        parent_model_version=parent,
        job_id="job-cycle-1",
        inner_rounds_completed=5,
        participating_clients=["bank_A", "bank_B", "bank_C", "bank_D"],
        data_release_hash="datahash-1234",
        train_window=("2022-09-01T00:00:00Z", "2022-09-03T00:00:00Z"),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        code_commit="abc1234",
        config_hash="cfghash-5678",
        aggregate_metrics={"pr_auc": 0.34, "recall": 0.58, "fpr": 0.02, "brier_score": 0.011},
        per_bank_metrics={
            "bank_A": {"pr_auc": 0.35, "recall": 0.59, "fpr": 0.02},
            "bank_B": {"pr_auc": 0.33, "recall": 0.57, "fpr": 0.02},
            "bank_C": {"pr_auc": 0.34, "recall": 0.58, "fpr": 0.02},
            "bank_D": {"pr_auc": 0.34, "recall": 0.58, "fpr": 0.02},
        },
        privacy_mode="P2",
        privacy_accountant_state={"record_level_epsilon": 4.2, "delta": 1e-5, "accountant": "rdp"},
    )


def test_registry_register_promote_deploy_and_rollback(tmp_path: Path) -> None:
    mlruns = tmp_path / "mlruns"
    registry = ModelRegistry(tracking_uri=mlruns)

    w1 = _sample_weights()
    rec1 = _make_lineage("v0.1.0", w1, parent=None)
    info1 = registry.register_candidate(rec1, weights=w1)
    assert info1["model_version"] == "v0.1.0"

    gate_res1 = PromotionGateResult(
        model_version="v0.1.0",
        overall_passed=True,
        checks=[PromotionGateCheck(gate_name="all", passed=True, observed_value=True, threshold=True)],
        evaluated_at=datetime.now(timezone.utc),
    )
    registry.update_status("v0.1.0", ModelStatus.APPROVED, promotion_result=gate_res1)
    registry.set_alias("production", "v0.1.0")
    dep1 = registry.record_deployment("v0.1.0", {f"bank_{c}": True for c in "ABCD"})
    assert dep1["model_version"] == "v0.1.0"
    assert registry.get_version_by_alias("production").model_version == "v0.1.0"

    # Register v0.2.0 and promote, then roll back to v0.1.0
    w2 = {"w1": [[0.2, -0.1], [0.4, 0.5]], "b1": [0.02, -0.02]}
    rec2 = _make_lineage("v0.2.0", w2, parent="v0.1.0")
    registry.register_candidate(rec2, weights=w2)
    registry.update_status("v0.2.0", ModelStatus.APPROVED, promotion_result=gate_res1)
    registry.set_alias("rollback_candidate", "v0.1.0")
    registry.set_alias("production", "v0.2.0")
    registry.record_deployment("v0.2.0", {f"bank_{c}": True for c in "ABCD"})

    rb_event = RollbackEvent(
        rollback_id="rb-001",
        from_version="v0.2.0",
        to_version="v0.1.0",
        restored_feature_schema_version=FEATURE_SCHEMA_VERSION,
        restored_calibration_version="cal-v1",
        verified_bank_checksums={f"bank_{c}": True for c in "ABCD"},
        reason="post_deploy_drift_alert",
        triggered_at=datetime.now(timezone.utc),
    )
    registry.record_rollback(rb_event)
    assert registry.get_version_by_alias("production").model_version == "v0.1.0"
    assert registry.get_lineage("v0.2.0").status == ModelStatus.ROLLED_BACK
    assert len(registry.get_deployment_history()) == 2
    assert len(registry.get_rollback_history()) == 1


def test_registry_rejects_raw_data_and_checksum_mismatch(tmp_path: Path) -> None:
    registry = ModelRegistry(tracking_uri=tmp_path / "mlruns")
    w1 = _sample_weights()
    rec = _make_lineage("v0.1.0", w1)

    bad_rec = rec.model_copy(update={"privacy_accountant_state": {"src_account": "00012345"}})
    with pytest.raises(ValueError, match="raw/forbidden"):
        registry.register_candidate(bad_rec, weights=w1)

    tampered_weights = {"w1": [[9.9, 9.9], [9.9, 9.9]], "b1": [0.0, 0.0]}
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        registry.register_candidate(rec, weights=tampered_weights)
