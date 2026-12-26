"""End-to-end 3-cycle expanding-window MLOps pipeline (Days 1-2, 1-4, 1-6 -> 7-8 Sep, PRD 11)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from backend.mlops.candidate_evaluation import CandidateEvaluationReport, CandidateEvaluator
from backend.mlops.data_validation import DataValidationSummary, validate_bank_cycle_data
from backend.mlops.deployment import DeploymentBundle, DeploymentResult, ModelDeployer
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.mlops.monitoring import DriftMonitor, MonitoringReport
from backend.mlops.promotion_gates import GateEvaluationOutcome, PromotionGateEvaluator
from backend.mlops.rollback import RollbackManager
from backend.mlops.scheduler import MLOpsScheduler, ScheduledCycle
from backend.orchestrator.fl_coordinator import FLCoordinator, RoundManifest
from backend.security.auditor import SecurityAuditor
from shared import FEATURE_SCHEMA_VERSION
from shared.interfaces.bank_client import BankClient
from shared.schemas.registry_models import ModelLineageRecord, ModelStatus, RollbackEvent


@dataclass(frozen=True)
class CycleExecutionResult:
    """Complete lineage and gate outcome for one outer MLOps cycle."""

    cycle: ScheduledCycle
    job_id: str
    candidate_version: str
    gate_mode: str  # "operational" for cycles 1-2, "formal" for cycle 3
    data_validations: dict[str, DataValidationSummary]
    round_manifests: list[RoundManifest]
    evaluation_report: CandidateEvaluationReport
    gate_outcome: GateEvaluationOutcome
    deployment_result: Optional[DeploymentResult]
    monitoring_report: Optional[MonitoringReport] = None
    rollback_event: Optional[RollbackEvent] = None


class MLOpsPipeline:
    """Wires schedule, validation, inner FL rounds, evaluation, gates, register, deploy, monitor & rollback."""

    def __init__(
        self,
        scheduler: MLOpsScheduler,
        coordinator: FLCoordinator,
        evaluator: CandidateEvaluator,
        gate_evaluator: PromotionGateEvaluator,
        registry: ModelRegistry,
        deployer: ModelDeployer,
        monitor: DriftMonitor,
        rollback_manager: RollbackManager,
        auditor: Optional[SecurityAuditor] = None,
        promote_operational_cycles: bool = True,
    ) -> None:
        self._scheduler = scheduler
        self._coordinator = coordinator
        self._evaluator = evaluator
        self._gate_evaluator = gate_evaluator
        self._registry = registry
        self._deployer = deployer
        self._monitor = monitor
        self._rollback_manager = rollback_manager
        self._auditor = auditor
        # Operational Cycles 1 & 2 can deploy operationally when gates pass so Cycle 3 warm-starts;
        # Cycle 1 & 2 gates remain explicitly labelled "operational" (only Cycle 3 is "formal").
        self._promote_operational_cycles = promote_operational_cycles

    def run_three_cycles(
        self,
        clients: Sequence[BankClient],
        initial_bundle: DeploymentBundle,
        cycle_data_provider: Callable[[ScheduledCycle, str], Mapping[str, Any]],
        monitoring_inputs_provider: Optional[Callable[[ScheduledCycle, DeploymentBundle], Mapping[str, Any]]] = None,
        inner_rounds_per_cycle: int = 2,
        data_release_hash: str = "hi_small_pinned",
        code_commit: str = "dev",
        config_hash: str = "cfg_v1",
        privacy_mode: str = "P2",
        privacy_state_provider: Optional[Callable[[ScheduledCycle], Mapping[str, Any]]] = None,
    ) -> list[CycleExecutionResult]:
        """Run Cycles 1, 2, and 3 chronologically with strict operational vs. formal gate labelling."""
        cycles = self._scheduler.get_cycles()
        results: list[CycleExecutionResult] = []
        active_bundle = initial_bundle
        baseline_global_metrics: Optional[dict[str, float]] = None
        baseline_per_bank_metrics: Optional[dict[str, dict[str, float]]] = None

        for cycle in cycles:
            job_id = f"job-cycle-{cycle.cycle_id}"
            gate_mode = "formal" if cycle.formal_promotion_eval else "operational"

            # 1. Pre-cycle local schema, cutoff, and label-maturity validation
            validations: dict[str, DataValidationSummary] = {}
            for client in clients:
                local_meta = cycle_data_provider(cycle, client.bank_id)
                summary = validate_bank_cycle_data(
                    bank_id=client.bank_id,
                    cycle=cycle,
                    columns=local_meta["columns"],
                    feature_columns=local_meta["feature_columns"],
                    timestamps=local_meta["timestamps"],
                    labels=local_meta["labels"],
                    expected_feature_columns=local_meta.get("expected_feature_columns"),
                )
                if not summary.passed:
                    raise ValueError(
                        f"Cycle {cycle.cycle_id} data validation failed for {client.bank_id}: {summary.errors}"
                    )
                validations[client.bank_id] = summary

            # 2. Inner synchronous FedAvg rounds over Channel A bus & gates
            curr_weights = dict(active_bundle.weights)
            curr_version = active_bundle.model_version
            candidate_version = f"v0.{cycle.cycle_id}.0"
            manifests: list[RoundManifest] = []

            for r_idx in range(1, inner_rounds_per_cycle + 1):
                round_id = f"c{cycle.cycle_id}-r{r_idx}"
                next_ver = candidate_version if r_idx == inner_rounds_per_cycle else f"{candidate_version}-r{r_idx}"
                curr_weights, manifest = self._coordinator.run_round(
                    clients=clients,
                    global_weights=curr_weights,
                    job_id=job_id,
                    round_id=round_id,
                    model_version=curr_version,
                    next_model_version=next_ver,
                    feature_schema_version=active_bundle.feature_schema_version,
                    round_config={"cycle_id": cycle.cycle_id, "inner_round": r_idx},
                    m1_sequence_number=(cycle.cycle_id * 100) + r_idx,
                )
                manifests.append(manifest)

            # 3. Bank-side candidate evaluation (aggregate metrics only)
            eval_report = self._evaluator.evaluate_candidate(clients, curr_weights, candidate_version)

            # 4. Register candidate in MLflow Model Registry
            weights_sha = compute_weights_sha256(curr_weights)
            p_state = dict(privacy_state_provider(cycle)) if privacy_state_provider else {"record_level_epsilon": 4.0 * cycle.cycle_id, "delta": 1e-5}
            lineage = ModelLineageRecord(
                model_name=self._registry.registered_model_name,
                model_version=candidate_version,
                status=ModelStatus.CANDIDATE,
                artifact_ref=f"artifacts/models/{candidate_version}/weights.json",
                checksum_sha256=weights_sha,
                parent_model_version=active_bundle.model_version,
                job_id=job_id,
                inner_rounds_completed=inner_rounds_per_cycle,
                participating_clients=list(eval_report.participating_clients),
                data_release_hash=data_release_hash,
                train_window=(cycle.train_start.isoformat(), cycle.train_end.isoformat()),
                feature_schema_version=active_bundle.feature_schema_version,
                code_commit=code_commit,
                config_hash=config_hash,
                aggregate_metrics=eval_report.global_metrics,
                per_bank_metrics=eval_report.per_bank_metrics,
                calibration_artifact_ref=active_bundle.calibration_version,
                threshold_version=active_bundle.threshold_version,
                privacy_mode=privacy_mode,
                privacy_accountant_state=p_state,
            )
            self._registry.register_candidate(lineage, weights=curr_weights)

            # 5. Promotion gates (Cycles 1 & 2 labelled operational; Cycle 3 formal)
            gate_outcome = self._gate_evaluator.evaluate(
                model_version=candidate_version,
                candidate_global_metrics=eval_report.global_metrics,
                candidate_per_bank_metrics=eval_report.per_bank_metrics,
                feature_schema_version=active_bundle.feature_schema_version,
                expected_feature_schema_version=FEATURE_SCHEMA_VERSION,
                reproducibility_hashes={
                    "data_release_hash": data_release_hash,
                    "code_commit": code_commit,
                    "config_hash": config_hash,
                    "checksum_sha256": weights_sha,
                },
                privacy_mode=privacy_mode,
                privacy_state=p_state,
                baseline_global_metrics=baseline_global_metrics,
                baseline_per_bank_metrics=baseline_per_bank_metrics,
                weights=curr_weights,
                metrics_split="val",
                is_initial_baseline=(baseline_global_metrics is None),
            )

            deploy_res: Optional[DeploymentResult] = None
            mon_report: Optional[MonitoringReport] = None
            rb_event: Optional[RollbackEvent] = None

            if gate_outcome.decision == "approved":
                self._registry.update_status(candidate_version, ModelStatus.APPROVED, gate_outcome.result)
                should_deploy = cycle.formal_promotion_eval or self._promote_operational_cycles
                if should_deploy:
                    cand_bundle = DeploymentBundle(
                        model_version=candidate_version,
                        weights=curr_weights,
                        checksum_sha256=weights_sha,
                        feature_schema_version=active_bundle.feature_schema_version,
                        calibration_version=active_bundle.calibration_version or f"cal-c{cycle.cycle_id}",
                        threshold_version=active_bundle.threshold_version or f"thr-c{cycle.cycle_id}",
                        parent_model_version=active_bundle.model_version,
                    )
                    deploy_res = self._deployer.deploy(
                        candidate=cand_bundle,
                        clients=clients,
                        previous_bundle=active_bundle,
                        job_id=job_id,
                    )
                    if deploy_res.succeeded:
                        previous_good_bundle = active_bundle
                        active_bundle = cand_bundle
                        baseline_global_metrics = dict(eval_report.global_metrics)
                        baseline_per_bank_metrics = dict(eval_report.per_bank_metrics)

                        # 6. Post-deploy monitoring (never bypasses promotion gates)
                        if monitoring_inputs_provider is not None:
                            mon_in = monitoring_inputs_provider(cycle, active_bundle)
                            mon_report = self._monitor.evaluate(**mon_in)
                            if mon_in.get("trigger_rollback_on_drift") and mon_report.retrain_recommended:
                                rb_event = self._rollback_manager.execute_rollback(
                                    from_version=active_bundle.model_version,
                                    target_bundle=previous_good_bundle,
                                    clients=clients,
                                    reason="; ".join(mon_report.reasons),
                                )
                                active_bundle = previous_good_bundle
            else:
                self._registry.update_status(candidate_version, ModelStatus.REJECTED, gate_outcome.result)

            results.append(
                CycleExecutionResult(
                    cycle=cycle,
                    job_id=job_id,
                    candidate_version=candidate_version,
                    gate_mode=gate_mode,
                    data_validations=validations,
                    round_manifests=manifests,
                    evaluation_report=eval_report,
                    gate_outcome=gate_outcome,
                    deployment_result=deploy_res,
                    monitoring_report=mon_report,
                    rollback_event=rb_event,
                )
            )
        return results

    def execute_injected_drills(
        self,
        clients: Sequence[BankClient],
        active_bundle: DeploymentBundle,
        rollback_target_bundle: DeploymentBundle,
        baseline_global_metrics: Mapping[str, float],
        baseline_per_bank_metrics: Mapping[str, Mapping[str, float]],
        data_release_hash: str = "hi_small_pinned",
        code_commit: str = "dev",
        config_hash: str = "cfg_v1",
        privacy_mode: str = "P2",
    ) -> dict[str, Any]:
        """Execute injected recall-regression rejection drill + live rollback drill (labelled INJECTED_DRILL)."""
        drill_version = f"{active_bundle.model_version}-drill-regressed"
        drill_weights = {k: [x + 0.01 for x in v] for k, v in active_bundle.weights.items()}
        drill_sha = compute_weights_sha256(drill_weights)

        regressed_per_bank = {bid: dict(m) for bid, m in baseline_per_bank_metrics.items()}
        first_bank = sorted(regressed_per_bank.keys())[0]
        regressed_per_bank[first_bank]["recall"] = max(0.0, float(regressed_per_bank[first_bank].get("recall", 0.5)) - 0.15)
        regressed_global = dict(baseline_global_metrics)

        drill_lineage = ModelLineageRecord(
            model_name=self._registry.registered_model_name,
            model_version=drill_version,
            status=ModelStatus.CANDIDATE,
            artifact_ref=f"artifacts/models/{drill_version}/weights.json",
            checksum_sha256=drill_sha,
            parent_model_version=active_bundle.model_version,
            job_id="INJECTED_DRILL_recall_regression",
            inner_rounds_completed=1,
            participating_clients=list(regressed_per_bank.keys()),
            data_release_hash=data_release_hash,
            train_window=("2022-09-01T00:00:00Z", "2022-09-07T00:00:00Z"),
            feature_schema_version=active_bundle.feature_schema_version,
            code_commit=code_commit,
            config_hash=config_hash,
            aggregate_metrics=regressed_global,
            per_bank_metrics=regressed_per_bank,
            privacy_mode=privacy_mode,
            privacy_accountant_state={"drill": "INJECTED_DRILL: per-bank recall regression"},
        )
        self._registry.register_candidate(drill_lineage, weights=drill_weights)
        drill_gate = self._gate_evaluator.evaluate(
            model_version=drill_version,
            candidate_global_metrics=regressed_global,
            candidate_per_bank_metrics=regressed_per_bank,
            feature_schema_version=active_bundle.feature_schema_version,
            expected_feature_schema_version=FEATURE_SCHEMA_VERSION,
            reproducibility_hashes={
                "data_release_hash": data_release_hash,
                "code_commit": code_commit,
                "config_hash": config_hash,
                "checksum_sha256": drill_sha,
            },
            privacy_mode=privacy_mode,
            privacy_state={"record_level_epsilon": 6.0},
            baseline_global_metrics=baseline_global_metrics,
            baseline_per_bank_metrics=baseline_per_bank_metrics,
            weights=drill_weights,
            metrics_split="val",
        )
        if drill_gate.decision == "approved":
            raise RuntimeError("Injected regression drill unexpectedly passed promotion gates")
        self._registry.update_status(drill_version, ModelStatus.REJECTED, drill_gate.result)
        prod_after_reject = self._registry.get_version_by_alias("production")

        rb_event = self._rollback_manager.execute_rollback(
            from_version=active_bundle.model_version,
            target_bundle=rollback_target_bundle,
            clients=clients,
            reason="INJECTED_DRILL: live rollback verification",
        )
        prod_after_rollback = self._registry.get_version_by_alias("production")
        return {
            "rejection_drill": {
                "label": "INJECTED_DRILL",
                "candidate_version": drill_version,
                "decision": drill_gate.decision,
                "active_version_unchanged": prod_after_reject.model_version if prod_after_reject else None,
                "failed_gates": [c.gate_name for c in drill_gate.result.checks if not c.passed],
            },
            "rollback_drill": {
                "label": "INJECTED_DRILL",
                "rollback_id": rb_event.rollback_id,
                "from_version": rb_event.from_version,
                "to_version": rb_event.to_version,
                "verified_bank_checksums": rb_event.verified_bank_checksums,
                "active_version_after_rollback": prod_after_rollback.model_version if prod_after_rollback else None,
            },
        }


def export_mlops_and_overview_artifacts(
    cycle_results: Sequence[CycleExecutionResult],
    registry: ModelRegistry,
    drill_summary: Optional[Mapping[str, Any]] = None,
    output_dir: Path | str = "artifacts/experiments",
    dataset_name: str = "IBM AML-Data HI-Small",
    data_release_hash: str = "hi_small_pinned",
    code_commit: str = "dev",
    seed: int = 42,
    val_prevalence: Optional[float] = None,
    is_mock: bool = False,
) -> tuple[Path, Path]:
    """Export mlops_lifecycle.json and overview.json with full provenance metadata."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    prod_rec = registry.get_version_by_alias("production")
    rb_rec = registry.get_version_by_alias("rollback_candidate")
    active_ver = prod_rec.model_version if prod_rec else (cycle_results[-1].candidate_version if cycle_results else "v0.0.0")

    outer_cycles = []
    round_metrics = []
    registry_versions = []
    for cr in cycle_results:
        outer_cycles.append(
            {
                "cycle_id": cr.cycle.cycle_id,
                "train_window": f"{cr.cycle.train_start.date()}..{cr.cycle.train_end.date()}",
                "eval_window": f"{cr.cycle.eval_start.date()}..{cr.cycle.eval_end.date()}",
                "rounds_completed": len(cr.round_manifests),
                "status": cr.gate_outcome.decision,
                "gate_mode": cr.gate_mode,
                "candidate_version": cr.candidate_version,
            }
        )
        round_metrics.append(
            {
                "cycle_id": cr.cycle.cycle_id,
                "round": len(cr.round_manifests),
                "global_pr_auc": cr.evaluation_report.global_metrics.get("pr_auc"),
                "participating_clients": len(cr.evaluation_report.participating_clients),
                "prevalence": val_prevalence,
            }
        )
        lin = registry.get_lineage(cr.candidate_version)
        if lin is not None:
            registry_versions.append(
                {
                    "version": lin.model_version,
                    "status": lin.status.value,
                    "alias": "production" if lin.model_version == active_ver else None,
                    "pr_auc": lin.aggregate_metrics.get("pr_auc"),
                    "parent": lin.parent_model_version,
                    "gate_mode": cr.gate_mode,
                    "is_drill": False,
                }
            )

    if drill_summary and "rejection_drill" in drill_summary:
        rej_ver = drill_summary["rejection_drill"]["candidate_version"]
        rej_lin = registry.get_lineage(rej_ver)
        if rej_lin is not None:
            registry_versions.append(
                {
                    "version": rej_lin.model_version,
                    "status": rej_lin.status.value,
                    "alias": None,
                    "pr_auc": rej_lin.aggregate_metrics.get("pr_auc"),
                    "parent": rej_lin.parent_model_version,
                    "gate_mode": "INJECTED_DRILL",
                    "is_drill": True,
                }
            )

    last_res = cycle_results[-1]
    per_bank_list = [
        {"bank_id": bid, **metrics}
        for bid, metrics in sorted(last_res.evaluation_report.per_bank_metrics.items())
    ]

    mlops_payload = {
        "is_mock": is_mock,
        "data_release_hash": data_release_hash,
        "code_commit": code_commit,
        "seed": seed,
        "timestamp": now_iso,
        "prevalence": val_prevalence,
        "outer_cycles": outer_cycles,
        "round_metrics": round_metrics,
        "per_bank_metrics": per_bank_list,
        "aggregation_comparison": {},
        "registry_versions": registry_versions,
        "active_alias": "production",
        "active_version": active_ver,
        "rollback_candidate_version": rb_rec.model_version if rb_rec else None,
        "injected_drills": dict(drill_summary) if drill_summary else {},
    }

    banks_overview = []
    for bid, summary in sorted(last_res.data_validations.items()):
        banks_overview.append(
            {
                "bank_id": bid,
                "status": "online",
                "transaction_count": summary.row_count,
                "entity_count": 0,
                "prevalence_train": round(summary.positive_count / float(max(1, summary.row_count)), 6),
                "prevalence_val": float(last_res.evaluation_report.per_bank_metrics[bid].get("val_prevalence", val_prevalence or 0.0)),
                "prevalence_test": 0.0,
                "active_model_version": active_ver,
            }
        )

    overview_payload = {
        "is_mock": is_mock,
        "data_release_hash": data_release_hash,
        "code_commit": code_commit,
        "seed": seed,
        "timestamp": now_iso,
        "dataset_name": dataset_name,
        "split_summary": {
            "train": {"window": "2022-09-01 to 2022-09-06", "rows": sum(s.row_count for s in last_res.data_validations.values()), "prevalence": val_prevalence},
            "val": {"window": "2022-09-07 to 2022-09-08", "rows": 0, "prevalence": val_prevalence},
        },
        "active_global_model_version": active_ver,
        "latest_federated_job_id": last_res.job_id,
        "alert_counts": {"total_open": 0, "critical": 0, "high": 0, "medium": 0},
        "banks": banks_overview,
    }

    mlops_path = out / "mlops_lifecycle.json"
    overview_path = out / "overview.json"
    mlops_path.write_text(json.dumps(mlops_payload, indent=2), encoding="utf-8")
    overview_path.write_text(json.dumps(overview_payload, indent=2), encoding="utf-8")
    return mlops_path, overview_path
