"""Adapter for GET /api/overview."""

from __future__ import annotations

from typing import Any

from backend.api.adapters.common import opt_float, opt_int, opt_str
from backend.api.deps import Scope
from backend.api.models.responses import (
    OverviewAlertCounts,
    OverviewData,
    OverviewParticipant,
    PipelineSpeedCounts,
    SplitMetrics,
)

HONEST_CLAIMS = [
    "All data is synthetic (IBM AML HI-Small) split into 4 simulated banks.",
    "Tokens are pseudonymous HMAC-SHA-256 identifiers, never anonymous.",
    "Alerts support human investigation and are not automated fraud verdicts.",
    "P3 is a secure-aggregation prototype simulation and not production SecAgg.",
    "Cross-bank Channel B intelligence is near real time with k >= 2 corroboration, not instant.",
]


def adapt_overview(
    raw_overview: dict[str, Any],
    scope: Scope,
    triage_counts: dict[str, Any],
    audit_events: list[dict[str, Any]] | None,
    *,
    verified_banks: set[str] | None = None,
    extra_pipeline_counts: dict[str, Optional[int]] | None = None,
) -> OverviewData:
    split_summary = raw_overview.get("split_summary") or {}
    splits: list[SplitMetrics] = []
    if isinstance(split_summary, dict):
        for split_name, val in split_summary.items():
            if isinstance(val, dict):
                splits.append(
                    SplitMetrics(
                        split=str(split_name),
                        window=str(val.get("window", "Not available")),
                        rows=opt_int(val.get("rows")),
                        prevalence=opt_float(val.get("prevalence")),
                    )
                )
            elif split_name == "tail_audit_rows":
                splits.append(
                    SplitMetrics(
                        split="tail_audit",
                        window="2022-09-11 to 2022-09-18 (excluded)",
                        rows=opt_int(val),
                        prevalence=None,
                    )
                )

    raw_banks = raw_overview.get("banks") or []
    participants: list[OverviewParticipant] = []
    active_global_ver = opt_str(raw_overview.get("active_global_model_version"))
    for item in raw_banks:
        if not isinstance(item, dict):
            continue
        bid = opt_str(item.get("bank_id"))
        if bid is None:
            continue
        is_own = (not scope.is_bank_role) or (bid == scope.bank_id)
        bank_model_ver = opt_str(item.get("active_model_version"))
        is_verified = (bid in verified_banks) if verified_banks is not None else (
            bank_model_ver is not None and active_global_ver is not None and bank_model_ver == active_global_ver
        )
        if not is_own:
            # Bank roles see other banks strictly limited to name and model-sync status
            participants.append(
                OverviewParticipant(
                    bank_id=bid,
                    status=str(item.get("status", "unknown")),
                    is_own_bank=False,
                    verified=is_verified,
                    transaction_count=None,
                    entity_count=None,
                    prevalence_train=None,
                    prevalence_val=None,
                    prevalence_test=None,
                    active_model_version=bank_model_ver,
                )
            )
            continue
        participants.append(
            OverviewParticipant(
                bank_id=bid,
                status=str(item.get("status", "unknown")),
                is_own_bank=True if scope.is_bank_role else None,
                verified=is_verified,
                transaction_count=opt_int(item.get("transaction_count")),
                entity_count=opt_int(item.get("entity_count")),
                prevalence_train=opt_float(item.get("prevalence_train")),
                prevalence_val=opt_float(item.get("prevalence_val")),
                prevalence_test=opt_float(item.get("prevalence_test")),
                active_model_version=bank_model_ver,
            )
        )

    # Scoped alert counts (prefer scoped live/fixture alert counts when present)
    raw_alert_counts = raw_overview.get("alert_counts") or {}
    by_bank = dict(triage_counts.get("by_bank", {}))
    by_band = dict(triage_counts.get("by_band", {}))
    by_bank_and_band = {
        str(b): dict(bm)
        for b, bm in (triage_counts.get("by_bank_and_band") or {}).items()
        if scope.allows_bank(str(b))
    }
    if scope.is_bank_role and scope.bank_id is not None:
        by_bank = {k: v for k, v in by_bank.items() if k == scope.bank_id}
        scoped_total = sum(by_bank.values())
    else:
        scoped_total = sum(by_bank.values()) if by_bank else (opt_int(raw_alert_counts.get("total_open")) or 0)
        if not by_band and isinstance(raw_alert_counts, dict):
            by_band = {
                str(k): int(v)
                for k, v in raw_alert_counts.items()
                if k != "total_open" and isinstance(v, int)
            }

    raw_pipeline = raw_overview.get("pipeline_counts") or {}
    extra = extra_pipeline_counts or {}
    blocked_egress = opt_int(raw_pipeline.get("blocked_before_egress"))
    if blocked_egress is None and audit_events is not None:
        scoped_audit = [
            ev
            for ev in audit_events
            if scope.allows_bank(opt_str(ev.get("sender_bank_id") or ev.get("bank")))
        ]
        if scope.can_view_overview_security or scope.is_bank_role:
            blocked_egress = sum(1 for ev in scoped_audit if ev.get("outcome") in ("blocked", "rejected"))

    # Hide cross-bank security blocked counts from Evaluator if spec excludes them
    if not scope.can_view_overview_security and not scope.is_bank_role:
        blocked_egress = None

    own_tx_sum = sum(p.transaction_count or 0 for p in participants if p.transaction_count is not None)
    pipeline_counts = PipelineSpeedCounts(
        instant_scored_events=opt_int(raw_pipeline.get("instant_scored_events"))
        or (own_tx_sum if own_tx_sum > 0 else None),
        near_real_time_edges=opt_int(raw_pipeline.get("near_real_time_edges")) or extra.get("near_real_time_edges"),
        near_real_time_flags=opt_int(raw_pipeline.get("near_real_time_flags")) or extra.get("near_real_time_flags"),
        near_real_time_hints_released=opt_int(raw_pipeline.get("near_real_time_hints_released"))
        or extra.get("near_real_time_hints_released"),
        periodic_completed_cycles=opt_int(raw_pipeline.get("periodic_completed_cycles"))
        or extra.get("periodic_completed_cycles"),
        blocked_before_egress=blocked_egress,
    )

    facts = [
        f"Dataset: {raw_overview.get('dataset_name', 'IBM AML-Data HI-Small')}",
        f"Active Global MLP: {raw_overview.get('active_global_model_version', 'Not available')}",
        f"Scope: {scope.label} ({scope.bank_id if scope.bank_id else 'aggregate consortium view'})",
    ]

    return OverviewData(
        status_facts=facts,
        active_global_model_version=active_global_ver,
        latest_federated_job_id=opt_str(raw_overview.get("latest_federated_job_id")),
        splits=splits,
        participants=participants,
        alert_counts=OverviewAlertCounts(
            total_open=scoped_total,
            by_bank=by_bank,
            by_band=by_band,
            by_bank_and_band=by_bank_and_band,
        ),
        pipeline_counts=pipeline_counts,
        honest_claims=list(HONEST_CLAIMS),
    )
