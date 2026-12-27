"""Formal MLOps fault and rollback drills (Day 4 BE-2, PRD 11.7-11.9).

Drill (d) note: backend-native P3 pairwise-mask SecAgg is NOT implemented in backend/;
P3 lives in ml/federated/secagg_sim.py (SecAggSimAggregator). Drill (d) tests
FLCoordinator's synchronous dropout abort using is_masked_p3=True metadata so that
partial aggregation and registry entries are provably prevented without skipping.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.mlops.deployment import DeploymentBundle, ModelDeployer
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.mlops.monitoring import DriftMonitor
from backend.mlops.promotion_gates import PromotionGateEvaluator
from backend.mlops.rollback import RollbackManager
from backend.orchestrator.fl_coordinator import FLCoordinator, RoundAbortedError, verify_m1_envelope_checksum
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus


BANK_IDS = ["bank_A", "bank_B", "bank_C", "bank_D"]


class _SpyFedAvg(AggregatorStrategy):
    """Spy aggregator that records whether aggregate() was ever invoked."""

    def __init__(self) -> None:
        self.call_count = 0

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        del config
        self.call_count += 1
        total_w = sum(sample_weights.values())
        ws = list(sample_weights.values())
        new_w = {
            k: [
                round(base[i] + sum(client_updates[c][k][i] * ws[c] for c in range(len(client_updates))) / total_w, 8)
                for i in range(len(base))
            ]
            for k, base in global_weights.items()
        }
        return new_w, {"clients": len(client_updates)}


def _build_consortium(
    tmp_path: Path,
    *,
    privacy_mode: str = "P2",
    is_masked_p3: bool = False,
) -> tuple[
    list[FinShieldBankNode],
    ModelRegistry,
    InProcessBus,
    IngressValidator,
    SecurityAuditor,
    ModelDeployer,
    RollbackManager,
]:
    reg_keys = ServerPublicKeyRegistry()
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=reg_keys, replay_cache=ReplayCache(), auditor=auditor)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(BANK_IDS)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")

    def _trainer(gw: dict[str, Any], cfg: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        del cfg
        return (
            {k: [0.01 for _ in v] for k, v in gw.items()},
            {
                "effective_sample_weight": 50000.0,
                "privacy_mode": privacy_mode,
                "is_masked_p3": is_masked_p3,
                "record_dp_epsilon": 2.0 if privacy_mode == "P2" else None,
            },
        )

    clients: list[FinShieldBankNode] = []
    for bid in BANK_IDS:
        priv = ed25519.Ed25519PrivateKey.generate()
        reg_keys.register_key(bid, priv.public_key())
        clients.append(
            FinShieldBankNode(
                bank_id=bid,
                signing_private_key=priv,
                tokenizer=tok,
                egress_firewall=egress,
                trainer_fn=_trainer,
            )
        )

    registry = ModelRegistry(tracking_uri=tmp_path / "mlruns")
    deployer = ModelDeployer(registry=registry, bus=bus, auditor=auditor, expected_clients=BANK_IDS)
    rollback = RollbackManager(registry=registry, auditor=auditor, expected_clients=BANK_IDS)
    return clients, registry, bus, ingress, auditor, deployer, rollback


def _make_lineage(
    version: str,
    weights: dict[str, Any],
    *,
    status: ModelStatus = ModelStatus.APPROVED,
    parent: str | None = None,
    cal_ref: str = "cal-v1",
    thr_ver: str = "thr-v1",
    privacy_mode: str = "P2",
) -> ModelLineageRecord:
    return ModelLineageRecord(
        model_name="finshield_global_mlp",
        model_version=version,
        status=status,
        artifact_ref=f"inmem://global_mlp/{version}",
        checksum_sha256=compute_weights_sha256(weights),
        parent_model_version=parent,
        job_id=f"job-{version}",
        inner_rounds_completed=2,
        participating_clients=list(BANK_IDS),
        data_release_hash="data-hash-v1",
        train_window=("2022-09-01", "2022-09-06"),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        code_commit="local-test",
        config_hash="cfg-hash-v1",
        aggregate_metrics={"pr_auc": 0.35, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012},
        per_bank_metrics={
            bid: {"pr_auc": 0.35, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012, "val_positives": 30}
            for bid in BANK_IDS
        },
        calibration_artifact_ref=cal_ref,
        threshold_version=thr_ver,
        privacy_mode=privacy_mode,
        privacy_accountant_state={"record_level_epsilon": 2.0, "delta": 1e-5},
    )


def test_drill_a_corrupted_m1_checksum_rejected_by_bank_client(tmp_path: Path) -> None:
    """(a) Corrupted M1 checksum is rejected at client activation, pre-train, envelope, and deploy."""
    clients, registry, bus, ingress, auditor, deployer, _ = _build_consortium(tmp_path)

    w1 = {"layer0": [0.1, -0.1], "layer1": [0.25]}
    sha1 = compute_weights_sha256(w1)
    bundle_v1 = DeploymentBundle("v1.0.0", w1, sha1, FEATURE_SCHEMA_VERSION, "cal-v1", "thr-v1")
    registry.register_candidate(_make_lineage("v1.0.0", w1, cal_ref="cal-v1", thr_ver="thr-v1"), weights=w1)
    res_v1 = deployer.deploy(bundle_v1, clients)
    assert res_v1.succeeded is True

    # 1. Direct bank-client bundle verification rejects corrupted checksum and preserves v1.0.0.
    w2 = {"layer0": [0.9, -0.9], "layer1": [0.75]}
    bad_sha = "0" * 64
    accepted = clients[0].receive_m1_bundle(
        model_version="v2.0.0",
        weights=w2,
        expected_checksum_sha256=bad_sha,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        calibration_version="cal-v2",
        threshold_version="thr-v2",
    )
    assert accepted is False
    assert clients[0].active_model_version == "v1.0.0"
    assert clients[0].active_checksum == sha1

    # 2. Pre-training M1 checksum check raises before local update creation.
    with pytest.raises(ValueError, match="checksum mismatch"):
        clients[0].get_update(
            w2,
            {
                "job_id": "job-bad-m1",
                "round_id": "r-bad-m1",
                "model_version": "v2.0.0",
                "m1_checksum_sha256": bad_sha,
            },
        )

    # 3. Coordinator envelope verifier rejects tampered received weights.
    coord = FLCoordinator(
        bus=bus,
        ingress_validator=ingress,
        aggregator=_SpyFedAvg(),
        expected_clients=BANK_IDS,
        auditor=auditor,
    )
    m1_env, _ = coord.broadcast_m1(
        global_weights=w1,
        model_version="v1.0.0",
        next_model_version="v1.0.1",
        job_id="job-env-check",
        round_id="r-env-check",
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_m1_envelope_checksum(m1_env, w2)

    # 4. Deployer refuses to deploy weights whose SHA-256 differs from registered lineage.
    registry.register_candidate(_make_lineage("v2.0.0", w2, parent="v1.0.0"), weights=w2)
    tampered_bundle = DeploymentBundle("v2.0.0", w1, compute_weights_sha256(w2), FEATURE_SCHEMA_VERSION, "cal-v2", "thr-v2")
    with pytest.raises(ValueError, match="SHA-256"):
        deployer.deploy(tampered_bundle, clients, previous_bundle=bundle_v1)
    assert registry.get_version_by_alias("production").model_version == "v1.0.0"


def test_drill_b_single_bank_recall_regression_blocked(tmp_path: Path) -> None:
    """(b) Candidate with single-bank recall regression is rejected and active model stays unchanged."""
    clients, registry, _, _, _, deployer, _ = _build_consortium(tmp_path)

    w1 = {"layer0": [0.1, 0.2]}
    bundle_v1 = DeploymentBundle("v1.0.0", w1, compute_weights_sha256(w1), FEATURE_SCHEMA_VERSION, "cal-v1", "thr-v1")
    registry.register_candidate(_make_lineage("v1.0.0", w1), weights=w1)
    assert deployer.deploy(bundle_v1, clients).succeeded is True

    baseline_global = {"pr_auc": 0.35, "recall": 0.62, "fpr": 0.02, "brier_score": 0.012}
    baseline_per_bank = {
        bid: {"pr_auc": 0.35, "recall": 0.62, "fpr": 0.02, "brier_score": 0.012, "val_positives": 30}
        for bid in BANK_IDS
    }

    # Global metrics improve and banks A-C improve, while bank_D suffers a sharp recall regression.
    cand_global = {"pr_auc": 0.39, "recall": 0.64, "fpr": 0.018, "brier_score": 0.011}
    cand_per_bank = {
        "bank_A": {"pr_auc": 0.40, "recall": 0.68, "fpr": 0.017, "brier_score": 0.010, "val_positives": 30},
        "bank_B": {"pr_auc": 0.40, "recall": 0.68, "fpr": 0.017, "brier_score": 0.010, "val_positives": 30},
        "bank_C": {"pr_auc": 0.40, "recall": 0.68, "fpr": 0.017, "brier_score": 0.010, "val_positives": 30},
        "bank_D": {"pr_auc": 0.36, "recall": 0.42, "fpr": 0.019, "brier_score": 0.012, "val_positives": 30},
    }

    w2 = {"layer0": [0.3, 0.4]}
    sha2 = compute_weights_sha256(w2)
    gate_eval = PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml")
    outcome = gate_eval.evaluate(
        model_version="v1.1.0",
        candidate_global_metrics=cand_global,
        candidate_per_bank_metrics=cand_per_bank,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        expected_feature_schema_version=FEATURE_SCHEMA_VERSION,
        reproducibility_hashes={
            "data_release_hash": "data-hash-v1",
            "code_commit": "local-test",
            "config_hash": "cfg-hash-v1",
            "checksum_sha256": sha2,
        },
        privacy_mode="P2",
        privacy_state={"record_level_epsilon": 2.0, "delta": 1e-5},
        baseline_global_metrics=baseline_global,
        baseline_per_bank_metrics=baseline_per_bank,
        weights=w2,
        metrics_split="val",
    )

    assert outcome.decision == "rejected"
    assert outcome.result.overall_passed is False
    failed_checks = [c for c in outcome.result.checks if not c.passed]
    assert any("bank_D" in str(c.details or "") or "bank_D" in str(c.observed_value) or "per_bank" in c.gate_name for c in failed_checks)

    registry.register_candidate(
        _make_lineage("v1.1.0", w2, status=ModelStatus.CANDIDATE, parent="v1.0.0"),
        weights=w2,
    )
    registry.update_status("v1.1.0", ModelStatus.REJECTED, promotion_result=outcome.result)

    bundle_v2 = DeploymentBundle("v1.1.0", w2, sha2, FEATURE_SCHEMA_VERSION, "cal-v2", "thr-v2")
    with pytest.raises(ValueError, match="status=rejected"):
        deployer.deploy(bundle_v2, clients, previous_bundle=bundle_v1)

    assert registry.get_version_by_alias("production").model_version == "v1.0.0"
    assert all(c.active_model_version == "v1.0.0" for c in clients)


def test_drill_c_post_deployment_degradation_triggers_atomic_rollback(tmp_path: Path) -> None:
    """(c) Post-deployment degradation triggers atomic rollback of model, schema, calibration on all 4 banks."""
    clients, registry, _, _, auditor, deployer, rollback_mgr = _build_consortium(tmp_path)

    w1 = {"layer0": [0.1, 0.2], "layer1": [0.05]}
    w2 = {"layer0": [0.5, 0.6], "layer1": [0.15]}
    bundle_v1 = DeploymentBundle("v1.0.0", w1, compute_weights_sha256(w1), FEATURE_SCHEMA_VERSION, "cal-v1", "thr-v1")
    bundle_v2 = DeploymentBundle("v2.0.0", w2, compute_weights_sha256(w2), FEATURE_SCHEMA_VERSION, "cal-v2", "thr-v2")

    registry.register_candidate(_make_lineage("v1.0.0", w1, cal_ref="cal-v1", thr_ver="thr-v1"), weights=w1)
    assert deployer.deploy(bundle_v1, clients).succeeded is True
    registry.register_candidate(_make_lineage("v2.0.0", w2, parent="v1.0.0", cal_ref="cal-v2", thr_ver="thr-v2"), weights=w2)
    assert deployer.deploy(bundle_v2, clients, previous_bundle=bundle_v1).succeeded is True
    assert all(c.active_model_version == "v2.0.0" for c in clients)

    # Post-deployment severe drift / degradation (monitoring recommends action, never self-promotes).
    monitor = DriftMonitor(config_path="configs/mlops_schedule.yaml")
    report = monitor.evaluate(
        baseline_features={"f1": [0.0, 0.1, 0.2, 0.3] * 10},
        current_features={"f1": [0.8, 0.9, 0.95, 1.0] * 10},
        baseline_velocity=[1.0, 2.0, 1.5, 2.5] * 10,
        current_velocity=[10.0, 12.0, 15.0, 11.0] * 10,
        baseline_payment_formats={"ACH": 50, "Wire": 50},
        current_payment_formats={"ACH": 5, "Wire": 95},
        baseline_scores=[0.05, 0.10, 0.12, 0.08] * 10,
        current_scores=[0.85, 0.90, 0.92, 0.88] * 10,
        expected_clients=4,
        participating_clients=4,
        rejected_messages=0,
        total_messages=100,
    )
    assert report.status == "retrain_recommended"
    assert report.can_promote is False

    event = rollback_mgr.execute_rollback(
        from_version="v2.0.0",
        target_bundle=bundle_v1,
        clients=clients,
        reason="Post-deployment drift degradation detected by DriftMonitor",
    )

    assert event.from_version == "v2.0.0"
    assert event.to_version == "v1.0.0"
    assert event.restored_feature_schema_version == FEATURE_SCHEMA_VERSION
    assert event.restored_calibration_version == "cal-v1"
    assert event.verified_bank_checksums == {bid: True for bid in BANK_IDS}

    assert registry.get_version_by_alias("production").model_version == "v1.0.0"
    assert registry.get_lineage("v2.0.0").status == ModelStatus.ROLLED_BACK
    assert registry.get_lineage("v1.0.0").status == ModelStatus.APPROVED
    assert len(registry.get_rollback_history()) == 1

    for client in clients:
        assert client.active_model_version == "v1.0.0"
        assert client.active_checksum == bundle_v1.checksum_sha256
        assert client._feature_schema_version == FEATURE_SCHEMA_VERSION
        assert client._active_calibration_version == "cal-v1"
        assert client._active_threshold_version == "thr-v1"

    audit_text = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert "MODEL_ROLLBACK_EXECUTED" in audit_text
    assert auditor is not None


def test_drill_d_p3_dropout_aborts_round_no_partial_aggregation_no_registry_entry(tmp_path: Path) -> None:
    """(d) Dropout under P3-tagged round aborts with zero aggregation calls and no registry entry.

    BLOCKED note: backend-native pairwise-mask SecAgg is NOT implemented in backend/;
    it lives in ml/federated/secagg_sim.py (SecAggSimAggregator).
    """
    clients, registry, bus, ingress, auditor, _, _ = _build_consortium(
        tmp_path,
        privacy_mode="P3",
        is_masked_p3=True,
    )
    spy_agg = _SpyFedAvg()
    coordinator = FLCoordinator(
        bus=bus,
        ingress_validator=ingress,
        aggregator=spy_agg,
        expected_clients=BANK_IDS,
        auditor=auditor,
    )

    surviving_clients = [c for c in clients if c.bank_id != "bank_D"]
    with pytest.raises(RoundAbortedError, match="bank_D"):
        coordinator.run_round(
            clients=surviving_clients,
            global_weights={"layer0": [0.1, -0.1]},
            job_id="job-p3-dropout",
            round_id="round-p3-1",
            model_version="v0.0.0",
            next_model_version="v0.1.0",
        )

    assert spy_agg.call_count == 0
    assert registry.get_version_by_alias("production") is None
    assert registry.get_lineage("v0.1.0") is None
