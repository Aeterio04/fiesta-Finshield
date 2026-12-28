"""Adapters for GET /api/experiments/{id} (one typed model per experiment e1..e8)."""

from __future__ import annotations

from typing import Any, Mapping

from backend.api.adapters.common import opt_float, opt_int, opt_str
from backend.api.deps import Scope
from backend.api.models.responses import (
    E1BankBaseline,
    E1BaselinesData,
    E2BankUplift,
    E2FederatedUpliftData,
    E2UpliftPoint,
    E3PrivacyUtilityData,
    E4AttackResult,
    E4TrustRobustnessData,
    E5MembershipInferenceData,
    E5MiaScenario,
    E7BankCurve,
    E7HeldoutTypologyData,
    E7RoundRecall,
    E8AblationsData,
    E8AblationVariant,
    E8BankAblation,
    ExperimentData,
    PerBankTrainingMetric,
    PrivacyUtilityPoint,
)


def adapt_experiment(exp_id: str, raw: Mapping[str, Any], scope: Scope) -> ExperimentData:
    if exp_id == "e1":
        raw_rows = raw.get("per_bank_baselines") or []
        if not raw_rows and isinstance(raw.get("banks"), Mapping):
            raw_rows = [{"bank_id": bid, **m} for bid, m in raw["banks"].items() if isinstance(m, Mapping)]
        if not raw_rows and ("local_xgboost" in raw or "local_mlp" in raw):
            xgb = raw.get("local_xgboost") or {}
            mlp = raw.get("local_mlp") or {}
            raw_rows = [
                {
                    "bank_id": bid,
                    "xgboost_pr_auc": (xgb.get(bid) or {}).get("pr_auc"),
                    "xgboost_recall_at_fpr": (xgb.get(bid) or {}).get("recall_at_fpr"),
                    "local_mlp_pr_auc": (mlp.get(bid) or {}).get("pr_auc"),
                    "local_mlp_recall_at_fpr": (mlp.get(bid) or {}).get("recall_at_fpr"),
                    "prevalence": (xgb.get(bid) or {}).get("prevalence"),
                }
                for bid in sorted(set(xgb.keys()) | set(mlp.keys()))
            ]
        baselines: list[E1BankBaseline] = []
        for r in raw_rows:
            if not isinstance(r, Mapping):
                continue
            bid = opt_str(r.get("bank_id"))
            if not bid or not scope.allows_bank(bid):
                continue
            baselines.append(
                E1BankBaseline(
                    bank_id=bid,
                    xgboost_pr_auc=opt_float(r.get("xgboost_pr_auc")),
                    xgboost_recall_at_fpr=opt_float(r.get("xgboost_recall_at_fpr")),
                    local_mlp_pr_auc=opt_float(r.get("local_mlp_pr_auc")),
                    local_mlp_recall_at_fpr=opt_float(r.get("local_mlp_recall_at_fpr")),
                    prevalence=opt_float(r.get("prevalence")),
                    support=opt_int(r.get("support")),
                    ci_low=opt_float(r.get("ci_low")),
                    ci_high=opt_float(r.get("ci_high")),
                )
            )
        return E1BaselinesData(
            title=str(raw.get("title", "E1: Local Baselines")),
            split=str(raw.get("split", "val")),
            seed=opt_int(raw.get("seed")),
            confidence_intervals_available=bool(raw.get("confidence_intervals_available", False)),
            per_bank_baselines=baselines,
        )

    if exp_id == "e2":
        overall: list[E2UpliftPoint] = []
        for o in raw.get("overall") or []:
            if isinstance(o, Mapping):
                overall.append(
                    E2UpliftPoint(
                        model_family=str(o.get("model_family", "unknown")),
                        pr_auc=opt_float(o.get("pr_auc")),
                        recall_at_fpr=opt_float(o.get("recall_at_fpr")),
                        prevalence=opt_float(o.get("prevalence")),
                    )
                )
        per_bank: list[PerBankTrainingMetric] = []
        for pb in raw.get("per_bank") or raw.get("per_bank_metrics") or []:
            if not isinstance(pb, Mapping):
                continue
            bid = opt_str(pb.get("bank_id"))
            if not bid or not scope.allows_bank(bid):
                continue
            per_bank.append(
                PerBankTrainingMetric(
                    bank_id=bid,
                    pr_auc=opt_float(pb.get("pr_auc")),
                    recall_at_fpr=opt_float(pb.get("recall_at_fpr")),
                    fpr=opt_float(pb.get("fpr")),
                    prevalence=opt_float(pb.get("prevalence")),
                )
            )
        per_bank_uplift: list[E2BankUplift] = []
        for u in raw.get("per_bank_uplift") or []:
            if not isinstance(u, Mapping):
                continue
            bid = opt_str(u.get("bank_id"))
            if not bid or not scope.allows_bank(bid):
                continue
            per_bank_uplift.append(
                E2BankUplift(
                    bank_id=bid,
                    local_pr_auc=opt_float(u.get("local_pr_auc")),
                    federated_pr_auc=opt_float(u.get("federated_pr_auc")),
                    local_recall_at_fpr=opt_float(u.get("local_recall_at_fpr")),
                    federated_recall_at_fpr=opt_float(u.get("federated_recall_at_fpr")),
                    prevalence=opt_float(u.get("prevalence")),
                )
            )
        return E2FederatedUpliftData(
            title=str(raw.get("title", "E2: Federated Uplift")),
            split=str(raw.get("split", "val")),
            seed=opt_int(raw.get("seed")),
            confidence_intervals_available=bool(raw.get("confidence_intervals_available", False)),
            overall=overall,
            per_bank=per_bank,
            per_bank_uplift=per_bank_uplift,
        )

    if exp_id == "e3":
        def _pt(item: Mapping[str, Any], default_unit: str) -> PrivacyUtilityPoint:
            return PrivacyUtilityPoint(
                mode=str(item.get("mode", "P2")),
                privacy_unit=str(item.get("privacy_unit", default_unit)),
                epsilon=opt_float(item.get("epsilon")),
                delta=opt_float(item.get("delta")),
                accountant=opt_str(item.get("accountant")),
                pr_auc=opt_float(item.get("pr_auc")),
                recall_at_fpr=opt_float(item.get("recall_at_fpr")),
                prevalence=opt_float(item.get("prevalence")),
            )

        rec_pts = [_pt(p, "transaction_record") for p in (raw.get("record_dp_curve") or raw.get("privacy_utility_curve") or []) if isinstance(p, Mapping) and str(p.get("mode", "P2")) != "P1"]
        cli_pts = [_pt(p, "participating_client") for p in (raw.get("client_dp_curve") or []) if isinstance(p, Mapping)]
        raw_p0 = raw.get("baseline_p0")
        p0 = _pt(raw_p0, "none") if isinstance(raw_p0, Mapping) else None
        return E3PrivacyUtilityData(
            title=str(raw.get("title", "E3: Privacy-Utility Tradeoff")),
            record_dp_curve=rec_pts,
            client_dp_curve=cli_pts,
            baseline_p0=p0,
            p3_simulation_note=str(raw.get("p3_simulation_note", "P3 is a pairwise-mask secure-aggregation prototype simulation only.")),
        )

    if exp_id == "e4":
        scenarios = [
            E4AttackResult(
                scenario=str(s.get("scenario", "unknown")),
                aggregator=str(s.get("aggregator", "unknown")),
                clean_pr_auc=opt_float(s.get("clean_pr_auc")),
                attacked_pr_auc=opt_float(s.get("attacked_pr_auc")),
                malicious_detection_rate=opt_float(s.get("malicious_detection_rate")),
                honest_false_penalty_rate=opt_float(s.get("honest_false_penalty_rate")),
                prevalence=opt_float(s.get("prevalence")),
            )
            for s in (raw.get("scenarios") or [])
            if isinstance(s, Mapping)
        ]
        return E4TrustRobustnessData(
            title=str(raw.get("title", "E4: Trust Robustness")),
            scenarios=scenarios,
        )

    if exp_id == "e5":
        scenarios = [
            E5MiaScenario(
                mode=str(s.get("mode", "unknown")),
                attack_name=str(s.get("attack_name", "loss_threshold_mia")),
                mia_auc=opt_float(s.get("mia_auc")),
                advantage=opt_float(s.get("advantage")),
                notes=str(s.get("notes", "")),
            )
            for s in (raw.get("scenarios") or [])
            if isinstance(s, Mapping)
        ]
        return E5MembershipInferenceData(
            title=str(raw.get("title", "E5: Membership Inference")),
            scenarios=scenarios,
            token_linkage_success=opt_float(raw.get("token_linkage_success")),
            token_linkage_with_key_success=opt_float(raw.get("token_linkage_with_key_success")),
            token_linkage_without_key_success=opt_float(raw.get("token_linkage_without_key_success")),
        )

    if exp_id == "e7":
        comp = raw.get("comparison_summary") or {}

        def _round_row(r: Mapping[str, Any]) -> E7RoundRecall:
            return E7RoundRecall(
                round=int(r.get("round", 0)),
                mlp_only_recall=opt_float(r.get("mlp_only_recall")),
                graph_only_recall=opt_float(r.get("graph_only_recall")),
                fusion_recall=opt_float(r.get("fusion_recall")),
                mlp_only_precision=opt_float(r.get("mlp_only_precision")),
                graph_only_precision=opt_float(r.get("graph_only_precision")),
                fusion_precision=opt_float(r.get("fusion_precision")),
                mlp_only_fpr=opt_float(r.get("mlp_only_fpr")),
                graph_only_fpr=opt_float(r.get("graph_only_fpr")),
                fusion_fpr=opt_float(r.get("fusion_fpr")),
            )

        rounds = [_round_row(r) for r in (raw.get("round_results") or []) if isinstance(r, Mapping)]
        per_bank_curves: list[E7BankCurve] = []
        raw_pb = raw.get("per_bank_curves") or []
        if isinstance(raw_pb, list):
            for entry in raw_pb:
                if not isinstance(entry, Mapping):
                    continue
                bid = opt_str(entry.get("bank_id"))
                if not bid or not scope.allows_bank(bid):
                    continue
                pb_rounds = [
                    _round_row(rr)
                    for rr in (entry.get("round_results") or [])
                    if isinstance(rr, Mapping)
                ]
                per_bank_curves.append(
                    E7BankCurve(
                        bank_id=bid,
                        local_only_control_recall=opt_float(entry.get("local_only_control_recall")),
                        prevalence=opt_float(entry.get("prevalence")),
                        support=opt_int(entry.get("support")),
                        round_results=pb_rounds,
                    )
                )

        return E7HeldoutTypologyData(
            title=str(raw.get("title", "E7: Held-Out Typology")),
            held_out_typology=str(raw.get("held_out_typology", "CYCLE")),
            seeding_bank_id=opt_str(raw.get("seeding_bank_id")),
            outer_cycle=opt_int(raw.get("outer_cycle")),
            seeding_round=opt_int(raw.get("seeding_round")),
            seeding_window=opt_str(raw.get("seeding_window")),
            prevalence=opt_float(raw.get("prevalence")),
            support=opt_int(raw.get("support")),
            seed_count=opt_int(raw.get("seed_count")),
            round_results=rounds,
            per_bank_curves=per_bank_curves,
            local_only_control_recall=opt_float(raw.get("local_only_control_recall", comp.get("local_only_control_recall"))),
            mlp_only_final_recall=opt_float(raw.get("mlp_only_final_recall", comp.get("mlp_only_final_recall"))),
            graph_only_final_recall=opt_float(raw.get("graph_only_final_recall", comp.get("graph_only_final_recall"))),
            fusion_final_recall=opt_float(raw.get("fusion_final_recall", comp.get("fusion_final_recall"))),
            notes=opt_str(raw.get("notes", comp.get("notes"))),
        )

    variants = [
        E8AblationVariant(
            variant=str(v.get("variant", "unknown")),
            pr_auc=opt_float(v.get("pr_auc")),
            recall_at_fpr=opt_float(v.get("recall_at_fpr")),
            prevalence=opt_float(v.get("prevalence")),
            delta_vs_full=opt_float(v.get("delta_vs_full")),
        )
        for v in (raw.get("variants") or [])
        if isinstance(v, Mapping)
    ]
    per_bank_ab: list[E8BankAblation] = []
    for pb in raw.get("per_bank") or []:
        if not isinstance(pb, Mapping):
            continue
        bid = opt_str(pb.get("bank_id"))
        if not bid or not scope.allows_bank(bid):
            continue
        per_bank_ab.append(
            E8BankAblation(
                bank_id=bid,
                variant=str(pb.get("variant", "unknown")),
                pr_auc=opt_float(pb.get("pr_auc")),
                recall_at_fpr=opt_float(pb.get("recall_at_fpr")),
                prevalence=opt_float(pb.get("prevalence")),
            )
        )

    return E8AblationsData(
        title=str(raw.get("title", "E8: Ablations")),
        seed=opt_int(raw.get("seed")),
        confidence_intervals_available=bool(raw.get("confidence_intervals_available", False)),
        variants=variants,
        per_bank=per_bank_ab,
    )
