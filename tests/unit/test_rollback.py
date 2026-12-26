"""Unit tests for atomic RollbackManager."""

from __future__ import annotations

import secrets
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.mlops.deployment import DeploymentBundle
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.mlops.rollback import RollbackError, RollbackManager
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.tokenizer import HmacTokenizer
from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus


def _setup_registry_and_clients(tmp_path: Path):
    registry = ModelRegistry(tracking_uri=tmp_path / "mlruns")
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")
    egress = EgressFirewall(auditor=auditor)
    clients = [
        FinShieldBankNode(bid, ed25519.Ed25519PrivateKey.generate(), tok, egress)
        for bid in ("bank_A", "bank_B", "bank_C", "bank_D")
    ]
    w1 = {"w": [0.1, 0.2]}
    w2 = {"w": [0.5, 0.6]}
    for ver, w, parent in (("v0.1.0", w1, None), ("v0.2.0", w2, "v0.1.0")):
        rec = ModelLineageRecord(
            model_name="finshield_global_mlp",
            model_version=ver,
            status=ModelStatus.CANDIDATE,
            artifact_ref=f"artifacts/models/{ver}/weights.json",
            checksum_sha256=compute_weights_sha256(w),
            parent_model_version=parent,
            job_id=f"job-{ver}",
            inner_rounds_completed=2,
            participating_clients=["bank_A", "bank_B", "bank_C", "bank_D"],
            data_release_hash="d1",
            train_window=("2022-09-01T00:00:00Z", "2022-09-03T00:00:00Z"),
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            code_commit="c1",
            config_hash="cfg1",
            aggregate_metrics={"pr_auc": 0.35},
            per_bank_metrics={f"bank_{c}": {"pr_auc": 0.35} for c in "ABCD"},
            privacy_mode="P2",
        )
        registry.register_candidate(rec, weights=w)
        registry.update_status(ver, ModelStatus.APPROVED)
    b1 = DeploymentBundle(
        model_version="v0.1.0",
        weights=w1,
        checksum_sha256=compute_weights_sha256(w1),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        calibration_version="cal-v1",
        threshold_version="thr-v1",
    )
    return registry, auditor, clients, b1


def test_atomic_rollback_restores_bundle_verifies_checksums_and_audits(tmp_path: Path) -> None:
    registry, auditor, clients, b1 = _setup_registry_and_clients(tmp_path)
    rb = RollbackManager(registry=registry, auditor=auditor)

    event = rb.execute_rollback(
        from_version="v0.2.0",
        target_bundle=b1,
        clients=clients,
        reason="recall_degradation",
    )
    assert event.to_version == "v0.1.0"
    assert event.restored_feature_schema_version == FEATURE_SCHEMA_VERSION
    assert event.restored_calibration_version == "cal-v1"
    assert all(event.verified_bank_checksums.values())
    assert registry.get_version_by_alias("production").model_version == "v0.1.0"
    assert all(c.active_model_version == "v0.1.0" for c in clients)

    audit_events = auditor.read_events()
    assert any(ev["rule_violated"] == "MODEL_ROLLBACK_EXECUTED" for ev in audit_events)


def test_partial_rollback_fails_atomically(tmp_path: Path) -> None:
    registry, auditor, clients, b1 = _setup_registry_and_clients(tmp_path)
    rb = RollbackManager(registry=registry, auditor=auditor)

    with pytest.raises(RollbackError, match="Partial rollback prevented"):
        rb.execute_rollback("v0.2.0", b1, clients[:3], reason="missing_client")

    bad_bundle = DeploymentBundle(
        model_version="v0.1.0",
        weights=b1.weights,
        checksum_sha256="bad_sha",
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        calibration_version="cal-v1",
        threshold_version="thr-v1",
    )
    with pytest.raises(RollbackError, match="checksum mismatch"):
        rb.execute_rollback("v0.2.0", bad_bundle, clients, reason="corrupt_bundle")
