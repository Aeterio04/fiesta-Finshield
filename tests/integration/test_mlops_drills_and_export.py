"""Integration tests for 3-cycle MLOps injected drills and artifact export."""

from __future__ import annotations

import json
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
from backend.orchestrator.pipeline import MLOpsPipeline, export_mlops_and_overview_artifacts
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.schemas.artifacts import FederatedTrainingArtifact, OverviewArtifact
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


def test_three_cycle_injected_drills_and_artifact_export(tmp_path: Path) -> None:
    bank_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    reg_keys = ServerPublicKeyRegistry()
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=reg_keys, replay_cache=ReplayCache(), auditor=auditor)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(bank_ids)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")

    def make_val(bid: str):
        def _val(weights, model_version: str):
            del weights
            _ = bid
            return {
                "pr_auc": 0.32 if model_version == "v0.1.0" else 0.36,
                "recall": 0.58 if model_version == "v0.1.0" else 0.61,
                "fpr": 0.02,
                "brier_score": 0.012,
                "val_positives": 30,
                "val_prevalence": 0.001,
            }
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
                validator_fn=make_val(bid),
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

    results = pipeline.run_three_cycles(
        clients=clients,
        initial_bundle=init_bundle,
        cycle_data_provider=lambda cycle, bid: {
            "columns": ["timestamp", "is_laundering", "f1"],
            "feature_columns": ["f1"],
            "expected_feature_columns": ["f1"],
            "timestamps": [cycle.train_start.isoformat()],
            "labels": [1],
        },
        inner_rounds_per_cycle=2,
    )
    assert [r.gate_mode for r in results] == ["operational", "operational", "formal"]
    assert registry.get_version_by_alias("production").model_version == "v0.3.0"

    # Execute injected recall-regression drill + live rollback drill back to v0.2.0
    v2_lin = registry.get_lineage("v0.2.0")
    v3_lin = registry.get_lineage("v0.3.0")
    assert v2_lin is not None and v3_lin is not None
    # Reconstruct exact weights produced in cycles 2 and 3
    w2 = {"layer0": [0.18, -0.02]}
    w3 = {"layer0": [0.22, 0.02]}
    b2 = DeploymentBundle("v0.2.0", w2, compute_weights_sha256(w2), FEATURE_SCHEMA_VERSION, "cal-v0", "thr-v0")
    b3 = DeploymentBundle("v0.3.0", w3, compute_weights_sha256(w3), FEATURE_SCHEMA_VERSION, "cal-v0", "thr-v0")

    drills = pipeline.execute_injected_drills(
        clients=clients,
        active_bundle=b3,
        rollback_target_bundle=b2,
        baseline_global_metrics=results[-1].evaluation_report.global_metrics,
        baseline_per_bank_metrics=results[-1].evaluation_report.per_bank_metrics,
    )
    assert drills["rejection_drill"]["label"] == "INJECTED_DRILL"
    assert drills["rejection_drill"]["decision"] == "rejected"
    assert drills["rejection_drill"]["active_version_unchanged"] == "v0.3.0"
    assert drills["rollback_drill"]["label"] == "INJECTED_DRILL"
    assert drills["rollback_drill"]["active_version_after_rollback"] == "v0.2.0"
    assert registry.get_lineage(drills["rejection_drill"]["candidate_version"]).status == ModelStatus.REJECTED

    mlops_path, ov_path = export_mlops_and_overview_artifacts(
        results, registry, drill_summary=drills, output_dir=tmp_path / "exp", val_prevalence=0.001
    )
    mlops_raw = json.loads(mlops_path.read_text(encoding="utf-8"))
    FederatedTrainingArtifact.model_validate(mlops_raw)
    OverviewArtifact.model_validate(json.loads(ov_path.read_text(encoding="utf-8")))
    assert any(v.get("is_drill") and v.get("gate_mode") == "INJECTED_DRILL" for v in mlops_raw["registry_versions"])
