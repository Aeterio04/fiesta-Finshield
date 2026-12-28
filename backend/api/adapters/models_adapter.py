"""Adapters for GET /api/models/lifecycle and GET /api/models/training."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from backend.api.adapters.common import opt_float, opt_int, opt_str
from backend.api.deps import Scope
from backend.api.models.responses import (
    AggregationComparison,
    DriftSummary,
    GateCheckItem,
    MetricWithPrevalence,
    ModelCycleSummary,
    ModelMetricsBundle,
    ModelPrivacyTag,
    ModelsLifecycleData,
    ModelsTrainingData,
    ModelVersion,
    PerBankRoundMetric,
    PerBankTrainingMetric,
    RejectedClientUpdate,
    RollbackSummary,
    RoundMetricItem,
    TrustScoreEntry,
)


def _adapt_gate_item(g: Mapping[str, Any]) -> GateCheckItem:
    return GateCheckItem(
        name=str(g.get("name") or g.get("gate_name") or "gate_check"),
        value=g.get("value", g.get("observed_value")),
        limit=g.get("limit", g.get("threshold")),
        comparator=str(g.get("comparator", "check")),
        passed=bool(g.get("passed", False)),
        detail=str(g.get("detail") or g.get("details") or ""),
    )


def _adapt_metric_with_prev(m: Mapping[str, Any], default_prev: Optional[float]) -> MetricWithPrevalence:
    return MetricWithPrevalence(
        pr_auc=opt_float(m.get("pr_auc")),
        recall_at_fpr=opt_float(m.get("recall_at_fpr", m.get("recall"))),
        fpr=opt_float(m.get("fpr")),
        brier_score=opt_float(m.get("brier_score")),
        prevalence=opt_float(m.get("prevalence", m.get("val_prevalence"))) or default_prev,
    )


def adapt_models_lifecycle(
    raw_mlops: Mapping[str, Any],
    scope: Scope,
    default_prevalence: Optional[float] = None,
) -> ModelsLifecycleData:
    prev = opt_float(raw_mlops.get("prevalence")) or default_prevalence

    cycles: list[ModelCycleSummary] = []
    for c in raw_mlops.get("outer_cycles") or []:
        if isinstance(c, Mapping):
            cycles.append(
                ModelCycleSummary(
                    cycle_id=int(c.get("cycle_id", 0)),
                    train_window=str(c.get("train_window", "Not available")),
                    eval_window=str(c.get("eval_window", "Not available")),
                    rounds_completed=int(c.get("rounds_completed", 0)),
                    status=str(c.get("status", "unknown")),
                    gate_mode=str(c.get("gate_mode", "operational")),
                    candidate_version=str(c.get("candidate_version", "unknown")),
                )
            )

    raw_versions = raw_mlops.get("registry_versions") or raw_mlops.get("versions") or []
    versions: list[ModelVersion] = []
    for v in raw_versions:
        if not isinstance(v, Mapping):
            continue
        ver_str = str(v.get("version", "unknown"))
        raw_metrics = v.get("metrics")
        if isinstance(raw_metrics, Mapping):
            gm = _adapt_metric_with_prev(raw_metrics.get("global_metrics") or {}, prev)
            raw_pb = raw_metrics.get("per_bank") or {}
        else:
            gm = MetricWithPrevalence(pr_auc=opt_float(v.get("pr_auc")), prevalence=prev)
            raw_pb = {}

        per_bank_out: dict[str, MetricWithPrevalence] = {}
        if isinstance(raw_pb, Mapping):
            for bid, bm in raw_pb.items():
                if not scope.allows_bank(str(bid)):
                    continue
                if isinstance(bm, Mapping):
                    per_bank_out[str(bid)] = _adapt_metric_with_prev(bm, prev)

        raw_priv = v.get("privacy") or {}
        privacy_tag = ModelPrivacyTag(
            mode=opt_str(raw_priv.get("mode")),
            unit=opt_str(raw_priv.get("unit") or raw_priv.get("privacy_unit")),
            epsilon=opt_float(raw_priv.get("epsilon")),
            delta=opt_float(raw_priv.get("delta")),
            accountant=opt_str(raw_priv.get("accountant")),
        )

        gates = [_adapt_gate_item(g) for g in (v.get("gates") or []) if isinstance(g, Mapping)]
        raw_vb = [str(b) for b in (v.get("verified_banks") or []) if isinstance(b, str)]
        vb = [b for b in raw_vb if scope.allows_bank(b)]
        verified_count = opt_int(v.get("verified_bank_count"))
        if verified_count is None:
            verified_count = len(raw_vb)

        versions.append(
            ModelVersion(
                version=ver_str,
                parent=opt_str(v.get("parent")),
                cycle=opt_int(v.get("cycle")),
                status=str(v.get("status", "unknown")),
                alias=opt_str(v.get("alias")),
                gate_mode=opt_str(v.get("gate_mode")),
                is_drill=bool(v.get("is_drill", False)),
                promoted_bucket=opt_str(v.get("promoted_bucket")),
                sha256=opt_str(v.get("sha256")),
                verified_banks=vb,
                verified_bank_count=verified_count,
                expected_bank_count=opt_int(v.get("expected_bank_count")) or 4,
                job_id=opt_str(v.get("job_id")),
                data_hash=opt_str(v.get("data_hash")),
                feature_hash=opt_str(v.get("feature_hash")),
                code_hash=opt_str(v.get("code_hash")),
                round_ids=[int(r) for r in (v.get("round_ids") or []) if isinstance(r, int)],
                history=[str(h) for h in (v.get("history") or []) if h is not None],
                metrics=ModelMetricsBundle(global_metrics=gm, per_bank=per_bank_out),
                privacy=privacy_tag,
                gates=gates,
            )
        )

    latest_rej = next((v for v in reversed(versions) if v.status == "rejected"), None)

    latest_rb: Optional[RollbackSummary] = None
    raw_rb = raw_mlops.get("latest_rollback")
    if isinstance(raw_rb, Mapping) and raw_rb:
        vb = [
            str(b)
            for b in (raw_rb.get("verified_banks") or [])
            if isinstance(b, str) and scope.allows_bank(b)
        ]
        latest_rb = RollbackSummary(
            rollback_id=opt_str(raw_rb.get("rollback_id")),
            from_version=opt_str(raw_rb.get("from_version")),
            to_version=opt_str(raw_rb.get("to_version")),
            reason=opt_str(raw_rb.get("reason")),
            verified_banks=vb,
            triggered_at=opt_str(raw_rb.get("triggered_at")),
        )

    drift_obj: Optional[DriftSummary] = None
    raw_drift = raw_mlops.get("drift")
    if isinstance(raw_drift, Mapping) and raw_drift:
        drift_obj = DriftSummary(
            status=str(raw_drift.get("status", "healthy")),
            retrain_recommended=bool(raw_drift.get("retrain_recommended", False)),
            can_promote=False,
            max_feature_psi=opt_float(raw_drift.get("max_feature_psi")),
            score_drift_psi=opt_float(raw_drift.get("score_drift_psi")),
            participation_rate=opt_float(raw_drift.get("participation_rate")),
            rejection_rate=opt_float(raw_drift.get("rejection_rate")),
            reasons=[str(r) for r in (raw_drift.get("reasons") or [])],
        )

    return ModelsLifecycleData(
        active_alias=str(raw_mlops.get("active_alias", "production")),
        active_version=opt_str(raw_mlops.get("active_version")),
        rollback_candidate_version=opt_str(raw_mlops.get("rollback_candidate_version")),
        next_cycle=opt_int(raw_mlops.get("next_cycle")),
        cycles=cycles,
        versions=versions,
        latest_rejection=latest_rej,
        latest_rollback=latest_rb,
        drift=drift_obj,
    )


def adapt_models_training(
    raw_mlops: Mapping[str, Any],
    scope: Scope,
    default_prevalence: Optional[float] = None,
) -> ModelsTrainingData:
    prev = opt_float(raw_mlops.get("prevalence")) or default_prevalence

    rounds: list[RoundMetricItem] = []
    for r in raw_mlops.get("round_metrics") or []:
        if isinstance(r, Mapping):
            rounds.append(
                RoundMetricItem(
                    cycle_id=int(r.get("cycle_id", 1)),
                    round=int(r.get("round", 1)),
                    global_pr_auc=opt_float(r.get("global_pr_auc")),
                    local_mean_pr_auc=opt_float(r.get("local_mean_pr_auc")),
                    prevalence=opt_float(r.get("prevalence")) or prev,
                    participating_clients=opt_int(r.get("participating_clients")),
                )
            )

    per_bank: list[PerBankTrainingMetric] = []
    for pb in raw_mlops.get("per_bank_metrics") or []:
        if not isinstance(pb, Mapping):
            continue
        bid = opt_str(pb.get("bank_id"))
        if not bid or not scope.allows_bank(bid):
            continue
        per_bank.append(
            PerBankTrainingMetric(
                bank_id=bid,
                pr_auc=opt_float(pb.get("pr_auc")),
                recall_at_fpr=opt_float(pb.get("recall_at_fpr", pb.get("recall"))),
                fpr=opt_float(pb.get("fpr")),
                prevalence=opt_float(pb.get("prevalence", pb.get("val_prevalence"))) or prev,
            )
        )

    raw_agg = raw_mlops.get("aggregation_comparison") or {}
    agg_comp = AggregationComparison(
        vanilla_fedavg_pr_auc=opt_float(raw_agg.get("vanilla_fedavg_pr_auc")),
        trust_aware_pr_auc=opt_float(raw_agg.get("trust_aware_pr_auc")),
        honest_false_penalty_rate=opt_float(raw_agg.get("honest_false_penalty_rate")),
        prevalence=opt_float(raw_agg.get("prevalence")) or prev,
    )

    trust_scores: list[TrustScoreEntry] = []
    for ts in raw_mlops.get("trust_scores") or []:
        if not isinstance(ts, Mapping):
            continue
        bid = opt_str(ts.get("bank_id"))
        if not bid or not scope.allows_bank(bid):
            continue
        tw = opt_float(ts.get("trust_weight"))
        if tw is None:
            continue
        trust_scores.append(
            TrustScoreEntry(
                bank_id=bid,
                round=int(ts.get("round", 1)),
                trust_weight=tw,
                cosine_similarity=opt_float(ts.get("cosine_similarity")),
                flagged=bool(ts.get("flagged", False)),
            )
        )

    per_bank_rounds: list[PerBankRoundMetric] = []
    for pbr in raw_mlops.get("per_bank_round_metrics") or []:
        if not isinstance(pbr, Mapping):
            continue
        bid = opt_str(pbr.get("bank_id"))
        if not bid or not scope.allows_bank(bid):
            continue
        per_bank_rounds.append(
            PerBankRoundMetric(
                bank_id=bid,
                cycle_id=int(pbr.get("cycle_id", 1)),
                round=int(pbr.get("round", 1)),
                pr_auc=opt_float(pbr.get("pr_auc")),
                recall_at_fpr=opt_float(pbr.get("recall_at_fpr", pbr.get("recall"))),
                prevalence=opt_float(pbr.get("prevalence", pbr.get("val_prevalence"))) or prev,
            )
        )

    rejected_updates: list[RejectedClientUpdate] = []
    for ru in raw_mlops.get("rejected_updates") or []:
        if not isinstance(ru, Mapping):
            continue
        bid = opt_str(ru.get("bank_id"))
        if bid and not scope.allows_bank(bid):
            continue
        rejected_updates.append(
            RejectedClientUpdate(
                cycle_id=int(ru.get("cycle_id", 1)),
                round=int(ru.get("round", 1)),
                bank_id=bid,
                reason=str(ru.get("reason", "Rejected at validation check")),
            )
        )

    return ModelsTrainingData(
        privacy_mode=opt_str(raw_mlops.get("privacy_mode")),
        rounds=rounds,
        per_bank=per_bank,
        per_bank_round_metrics=per_bank_rounds,
        rejected_updates=rejected_updates,
        aggregation_comparison=agg_comp,
        trust_scores=trust_scores,
    )
