"""Unit tests for ModelDeployer including 4-bank SHA-256 verification and failure restore."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.mlops.deployment import DeploymentBundle, ModelDeployer
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus


class _FailingChecksumClient(FinShieldBankNode):
    def receive_m1_bundle(self, model_version, weights, expected_checksum_sha256, **kwargs) -> bool:
        if model_version == "v0.2.0":
            return False  # Simulate failed SHA-256 check on candidate
        return super().receive_m1_bundle(model_version, weights, expected_checksum_sha256, **kwargs)


def _register_approved(registry: ModelRegistry, version: str, weights: dict, parent: str | None = None) -> DeploymentBundle:
    sha = compute_weights_sha256(weights)
    rec = ModelLineageRecord(
        model_name="finshield_global_mlp",
        model_version=version,
        status=ModelStatus.CANDIDATE,
        artifact_ref=f"artifacts/models/{version}/weights.json",
        checksum_sha256=sha,
        parent_model_version=parent,
        job_id=f"job-{version}",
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
    registry.register_candidate(rec, weights=weights)
    registry.update_status(version, ModelStatus.APPROVED)
    return DeploymentBundle(
        model_version=version,
        weights=weights,
        checksum_sha256=sha,
        calibration_version=f"cal-{version}",
        threshold_version=f"thr-{version}",
        parent_model_version=parent,
    )


def test_deployment_succeeds_then_restores_all_clients_on_failed_checksum(tmp_path: Path) -> None:
    registry = ModelRegistry(tracking_uri=tmp_path / "mlruns")
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    bus = InProcessBus()
    bank_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    bus.configure_default_consortium_acls(bank_ids)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")
    egress = EgressFirewall(auditor=auditor)

    clients = []
    for idx, bid in enumerate(bank_ids):
        priv = ed25519.Ed25519PrivateKey.generate()
        cls = _FailingChecksumClient if bid == "bank_D" else FinShieldBankNode
        clients.append(cls(bid, priv, tok, egress))

    b1 = _register_approved(registry, "v0.1.0", {"w": [0.1, 0.2]})
    deployer = ModelDeployer(registry=registry, bus=bus, auditor=auditor)

    res1 = deployer.deploy(b1, clients)
    assert res1.succeeded is True
    assert all(res1.verified_bank_checksums.values())
    assert registry.get_version_by_alias("production").model_version == "v0.1.0"
    assert all(c.active_model_version == "v0.1.0" for c in clients)

    # Candidate v0.2.0 fails checksum on bank_D -> alias & bundle restored to v0.1.0 on ALL 4 clients
    b2 = _register_approved(registry, "v0.2.0", {"w": [0.3, 0.4]}, parent="v0.1.0")
    res2 = deployer.deploy(b2, clients, previous_bundle=b1)
    assert res2.succeeded is False
    assert res2.rolled_back_on_failure is True
    assert res2.verified_bank_checksums["bank_D"] is False
    assert "SHA-256" in (res2.error or "")
    assert registry.get_version_by_alias("production").model_version == "v0.1.0"
    assert all(c.active_model_version == "v0.1.0" for c in clients)
