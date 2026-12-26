"""Integration test for 3-cycle expanding-window MLOps pipeline with injectable trainer."""

from __future__ import annotations

import secrets
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.mlops.candidate_evaluation import CandidateEvaluator
from backend.mlops.deployment import DeploymentBundle, ModelDeployer
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.mlops.monitoring import DriftMonitor
from backend.mlops.promotion_gates import PromotionGateEvaluator
from backend.mlops.rollback import RollbackManager
from backend.mlops.scheduler import MLOpsScheduler
from backend.orchestrator.fl_coordinator import FLCoordinator
from backend.orchestrator.pipeline import MLOpsPipeline
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.schemas.registry_models import ModelStatus


class _SimpleFedAvg(AggregatorStrategy):
    def aggregate(self, global_weights, client_updates, sample_weights, config):
        del config
        total_w = sum(sample_weights.values())
        ws = list(sample_weights.values())
        new_w = {}
        for k, base in global_weights.items():
            new_w[k] = [
                round(base[i] + sum(client_updates[c][k][i] * ws[c] for c in range(len(client_updates))) / total_w, 8)
                for i in range(len(base))
            ]
        return new_w, {"clients": len(client_updates)}


def test_pipeline_three_cycles_with_rejected_candidate(tmp_path: Path) -> None:
    bank_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    reg_keys = ServerPublicKeyRegistry(server_pubkeys_dir=tmp_path / "pubkeys")
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=reg_keys, replay_cache=ReplayCache(), auditor=auditor)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(bank_ids)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")

    # Cycle 1 & 3 pass; Cycle 2 simulates bank_B recall regression -> REJECTED without replacing v0.1.0
    def make_validator(bid: str):
        def _val(weights, model_version: str):
            del weights
            if model_version == "v0.1.0":
                return {"pr_auc": 0.32, "recall": 0.58, "fpr": 0.02, "brier_score": 0.015, "val_positives": 30}
            if model_version == "v0.2.0":
                recall = 0.45 if bid == "bank_B" else 0.59  # Regression 0.13 > 0.03!
                return {"pr_auc": 0.33, "recall": recall, "fpr": 0.02, "brier_score": 0.015, "val_positives": 30}
            return {"pr_auc": 0.37, "recall": 0.62, "fpr": 0.018, "brier_score": 0.012, "val_positives": 35}
        return _val

    clients = []
    for bid in bank_ids:
        priv = ed25519.Ed25519PrivateKey.generate()
        reg_keys.register_key(bid, priv.public_key())
        clients.append(
            FinShieldBankNode(
                bank_id=bid,
                signing_private_key=priv,
                tokenizer=tok,
                egress_firewall=egress,
                trainer_fn=lambda gw, cfg: ({k: [0.02 for _ in v] for k, v in gw.items()}, {"effective_sample_weight": 50000.0}),
                validator_fn=make_validator(bid),
            )
        )

    registry = ModelRegistry(tracking_uri=tmp_path / "mlruns")
    pipeline = MLOpsPipeline(
        scheduler=MLOpsScheduler(config_path="configs/mlops_schedule.yaml"),
        coordinator=FLCoordinator(bus=bus, ingress_validator=ingress, aggregator=_SimpleFedAvg(), expected_clients=bank_ids, auditor=auditor),
        evaluator=CandidateEvaluator(expected_clients=bank_ids, min_val_positives_per_bank=20),
        gate_evaluator=PromotionGateEvaluator(config_path="configs/mlops_schedule.yaml"),
        registry=registry,
        deployer=ModelDeployer(registry=registry, bus=bus, auditor=auditor, expected_clients=bank_ids),
        monitor=DriftMonitor(config_path="configs/mlops_schedule.yaml"),
        rollback_manager=RollbackManager(registry=registry, auditor=auditor, expected_clients=bank_ids),
        auditor=auditor,
    )

    init_w = {"layer0": [0.1, -0.1]}
    init_bundle = DeploymentBundle(
        model_version="v0.0.0",
        weights=init_w,
        checksum_sha256=compute_weights_sha256(init_w),
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        calibration_version="cal-v0",
        threshold_version="thr-v0",
    )

    def data_provider(cycle, bank_id):
        del bank_id
        return {
            "columns": ["timestamp", "is_laundering", "f1"],
            "feature_columns": ["f1"],
            "expected_feature_columns": ["f1"],
            "timestamps": [cycle.train_start.isoformat()],
            "labels": [1],
        }

    def mon_provider(cycle, bundle):
        del cycle, bundle
        base = [0.1, 0.2, 0.3, 0.4, 0.5] * 10
        return {
            "baseline_features": {"f1": base},
            "current_features": {"f1": base},
            "baseline_velocity": base,
            "current_velocity": base,
            "baseline_payment_formats": {"Wire": 50, "ACH": 50},
            "current_payment_formats": {"Wire": 50, "ACH": 50},
            "baseline_scores": base,
            "current_scores": base,
            "expected_clients": 4,
            "participating_clients": 4,
            "rejected_messages": 0,
            "total_messages": 8,
        }

    results = pipeline.run_three_cycles(
        clients=clients,
        initial_bundle=init_bundle,
        cycle_data_provider=data_provider,
        monitoring_inputs_provider=mon_provider,
        inner_rounds_per_cycle=2,
    )
    assert len(results) == 3

    c1, c2, c3 = results
    assert c1.gate_mode == "operational" and c1.gate_outcome.decision == "approved"
    assert c1.deployment_result is not None and c1.deployment_result.succeeded is True

    # Cycle 2 rejected; v0.2.0 did not replace v0.1.0 (so Cycle 3 parent is still v0.1.0)
    assert c2.gate_mode == "operational" and c2.gate_outcome.decision == "rejected"
    assert c2.deployment_result is None
    assert registry.get_lineage("v0.2.0").status == ModelStatus.REJECTED
    assert registry.get_lineage("v0.3.0").parent_model_version == "v0.1.0"
    assert registry.get_version_by_alias("rollback_candidate").model_version == "v0.1.0"

    # Cycle 3 is the ONLY formal validation gate and succeeds -> production becomes v0.3.0
    assert c3.gate_mode == "formal" and c3.gate_outcome.decision == "approved"
    assert c3.deployment_result is not None and c3.deployment_result.succeeded is True
    assert registry.get_version_by_alias("production").model_version == "v0.3.0"
    assert all(c.active_model_version == "v0.3.0" for c in clients)
