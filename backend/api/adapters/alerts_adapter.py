"""Adapters for GET /api/alerts and GET /api/alerts/{id}."""

from __future__ import annotations

import math
from statistics import median
from typing import Any, Mapping, Optional

from backend.api.adapters.common import normalize_risk_band, opt_float, opt_int, opt_str
from backend.api.deps import ApiError, Scope
from backend.api.models.responses import (
    AlertCountsSummary,
    AlertDetail,
    AlertHint,
    AlertNeighbourhood,
    AlertReason,
    AlertsListData,
    AlertSummary,
    AlertTimelineEvent,
    AlertVersions,
    CrossBankRelease,
    GraphEdge,
    GraphNode,
    RelatedAlertRef,
    TriageHistoryEntry,
    TriageStatus,
    TypicalComponentScores,
)


def _extract_cross_bank_status(raw_alert: Mapping[str, Any]) -> CrossBankRelease:
    cb = opt_str(raw_alert.get("cross_bank"))
    if cb in ("released", "held", "none"):
        return cb  # type: ignore[return-value]
    if raw_alert.get("hint") is not None:
        return "released"
    return "none"


def adapt_alert_summary(
    raw: Mapping[str, Any],
    triage_status: TriageStatus = "new",
) -> AlertSummary:
    fused = opt_float(raw.get("fused_score", raw.get("fused_risk_score")))
    local_s = opt_float(raw.get("local_score", raw.get("local_xgboost_score")))
    global_s = opt_float(raw.get("global_score", raw.get("global_mlp_score")))
    graph_s = opt_float(raw.get("graph_score", raw.get("graph_feature_score")))
    ring_s = opt_float(raw.get("ring_score"))
    thresh = opt_float(raw.get("threshold"))

    sender = opt_str(raw.get("sender_token")) or opt_str(raw.get("token")) or "unknown_token"
    receiver = opt_str(raw.get("receiver_token"))
    raw_patterns = raw.get("pattern_types")
    patterns = [str(p) for p in raw_patterns] if isinstance(raw_patterns, list) else []

    return AlertSummary(
        id=str(raw.get("id") or raw.get("alert_id")),
        bank=str(raw.get("bank") or raw.get("bank_id")),
        created_bucket=str(raw.get("created_bucket") or raw.get("time_bucket") or "Not available"),
        risk_band=normalize_risk_band(raw.get("risk_band"), fused_score=fused),
        fused_score=fused,
        threshold=thresh,
        local_score=local_s,
        global_score=global_s,
        graph_score=graph_s,
        ring_score=ring_s,
        sender_token=sender,
        receiver_token=receiver,
        amount_bucket=opt_str(raw.get("amount_bucket")),
        payment_format=opt_str(raw.get("payment_format")),
        pattern_types=patterns,
        cross_bank=_extract_cross_bank_status(raw),
        triage_status=triage_status,
    )


def adapt_alerts_list(
    raw_investigation: Mapping[str, Any],
    scope: Scope,
    triage_map: Mapping[str, dict[str, Any]],
    *,
    view: Optional[str] = None,
    band: Optional[str] = None,
    status: Optional[str] = None,
    pattern: Optional[str] = None,
    cross_bank: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = "priority",
    order: str = "desc",
    page: int = 1,
    page_size: int = 50,
) -> AlertsListData:
    raw_alerts = raw_investigation.get("alerts")
    if not isinstance(raw_alerts, list):
        raw_alerts = []

    # Step 1: Strictly scope BEFORE computing counts, searching, sorting, or pagination
    scoped_summaries: list[AlertSummary] = []
    for row in raw_alerts:
        if not isinstance(row, Mapping):
            continue
        bank_id = opt_str(row.get("bank") or row.get("bank_id"))
        if not scope.allows_bank(bank_id):
            continue
        aid = opt_str(row.get("id") or row.get("alert_id"))
        if aid is None or bank_id is None:
            continue
        triage_entry = triage_map.get(aid, {})
        t_status = triage_entry.get("status", "new")
        if t_status not in ("new", "in_review", "escalated", "false_positive"):
            t_status = "new"
        scoped_summaries.append(adapt_alert_summary(row, triage_status=t_status))

    # Counts computed ONLY over scope-authorized records
    by_bank: dict[str, int] = {}
    by_band: dict[str, int] = {"high": 0, "medium": 0, "low": 0}
    by_status: dict[str, int] = {"new": 0, "in_review": 0, "escalated": 0, "false_positive": 0}
    for s in scoped_summaries:
        by_bank[s.bank] = by_bank.get(s.bank, 0) + 1
        by_band[s.risk_band] = by_band.get(s.risk_band, 0) + 1
        by_status[s.triage_status] = by_status.get(s.triage_status, 0) + 1

    by_view: dict[str, int] = {
        "all_open": sum(1 for s in scoped_summaries if s.triage_status != "false_positive"),
        "high_risk": sum(1 for s in scoped_summaries if s.risk_band == "high" and s.triage_status != "false_positive"),
        "cross_bank": sum(1 for s in scoped_summaries if s.cross_bank == "released"),
        "in_review": by_status["in_review"],
        "escalated": by_status["escalated"],
        "false_positive": by_status["false_positive"],
    }

    counts = AlertCountsSummary(
        total=len(scoped_summaries),
        by_bank=by_bank,
        by_band=by_band,
        by_status=by_status,
        by_view=by_view,
    )

    # Central roles receive aggregate counts only; zero alert rows
    if not scope.can_view_alert_details:
        return AlertsListData(
            counts_only=True,
            counts=counts,
            items=[],
            page=1,
            page_size=page_size,
            total_items=0,
            total_pages=0,
        )

    # Apply query filters on already-scoped alerts
    filtered = scoped_summaries
    if view == "all_open":
        filtered = [a for a in filtered if a.triage_status != "false_positive"]
    elif view == "needs_review":
        filtered = [a for a in filtered if a.triage_status in ("new", "in_review")]
    elif view == "high_risk":
        filtered = [a for a in filtered if a.risk_band == "high" and a.triage_status != "false_positive"]
    elif view == "cross_bank":
        filtered = [a for a in filtered if a.cross_bank == "released"]
    elif view == "in_review":
        filtered = [a for a in filtered if a.triage_status == "in_review"]
    elif view == "escalated":
        filtered = [a for a in filtered if a.triage_status == "escalated"]
    elif view == "false_positive":
        filtered = [a for a in filtered if a.triage_status == "false_positive"]

    if band:
        filtered = [a for a in filtered if a.risk_band == band.lower()]
    if status:
        filtered = [a for a in filtered if a.triage_status == status.lower()]
    if cross_bank:
        filtered = [a for a in filtered if a.cross_bank == cross_bank.lower()]
    if pattern:
        p_norm = pattern.strip().upper()
        filtered = [a for a in filtered if any(pt.upper() == p_norm for pt in a.pattern_types)]
    if q:
        q_norm = q.strip().lower()
        filtered = [
            a
            for a in filtered
            if a.sender_token.lower().startswith(q_norm)
            or (a.receiver_token and a.receiver_token.lower().startswith(q_norm))
            or a.id.lower().startswith(q_norm)
        ]

    reverse = order.lower() != "asc"
    risk_rank = {"high": 3, "medium": 2, "low": 1}
    cross_rank = {"released": 3, "held": 2, "none": 1}

    def _sort_key(item: AlertSummary) -> tuple[Any, ...]:
        if sort == "priority":
            return (
                risk_rank.get(item.risk_band, 0),
                item.fused_score if item.fused_score is not None else -1.0,
                item.created_bucket,
                item.id,
            )
        if sort == "risk_band":
            return (risk_rank.get(item.risk_band, 0), item.fused_score if item.fused_score is not None else -1.0, item.id)
        if sort == "created_bucket":
            return (item.created_bucket, item.id)
        if sort == "local_score":
            return (item.local_score if item.local_score is not None else -1.0, item.id)
        if sort == "global_score":
            return (item.global_score if item.global_score is not None else -1.0, item.id)
        if sort == "graph_score":
            return (item.graph_score if item.graph_score is not None else -1.0, item.id)
        if sort == "ring_score":
            return (item.ring_score if item.ring_score is not None else -1.0, item.id)
        if sort == "cross_bank":
            return (cross_rank.get(item.cross_bank, 0), item.fused_score if item.fused_score is not None else -1.0, item.id)
        if sort == "status":
            return (item.triage_status, item.id)
        return (item.fused_score if item.fused_score is not None else -1.0, item.id)

    filtered.sort(key=_sort_key, reverse=reverse)
    total_items = len(filtered)
    total_pages = max(1, math.ceil(total_items / page_size)) if total_items else 0
    start = (page - 1) * page_size
    end = start + page_size
    page_items = filtered[start:end]

    return AlertsListData(
        counts_only=False,
        counts=counts,
        items=page_items,
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
    )


def find_scoped_alert_raw(
    raw_investigation: Mapping[str, Any],
    alert_id: str,
    scope: Scope,
) -> Mapping[str, Any]:
    raw_alerts = raw_investigation.get("alerts") or []
    for row in raw_alerts:
        if not isinstance(row, Mapping):
            continue
        rid = opt_str(row.get("id") or row.get("alert_id"))
        if rid != alert_id:
            continue
        bank_id = opt_str(row.get("bank") or row.get("bank_id"))
        if not scope.allows_bank(bank_id):
            # Never disclose existence of another bank's alert
            raise ApiError(
                status_code=404,
                code="ALERT_NOT_FOUND",
                message="Alert was not found within your bank scope.",
                hint="Verify the alert identifier belongs to your bank.",
            )
        return row
    raise ApiError(
        status_code=404,
        code="ALERT_NOT_FOUND",
        message="Alert was not found.",
        hint="Verify the alert identifier and try again.",
    )


def adapt_alert_detail(
    raw: Mapping[str, Any],
    scope: Scope,
    triage_record: Optional[Mapping[str, Any]],
    sample_edges: list[Mapping[str, Any]] | None = None,
    *,
    all_alerts: list[Mapping[str, Any]] | None = None,
    triage_map: Mapping[str, dict[str, Any]] | None = None,
) -> AlertDetail:
    t_status: TriageStatus = "new"
    history: list[TriageHistoryEntry] = []
    if triage_record:
        raw_status = triage_record.get("status")
        if raw_status in ("new", "in_review", "escalated", "false_positive"):
            t_status = raw_status
        for h in triage_record.get("history", []):
            if isinstance(h, Mapping):
                history.append(
                    TriageHistoryEntry(
                        status=h["status"],
                        changed_by_role=str(h["changed_by_role"]),
                        changed_at=h["changed_at"],
                        note=opt_str(h.get("note")),
                    )
                )

    summary = adapt_alert_summary(raw, triage_status=t_status)

    # SHAP reasons (support both structured 'reasons' and mock 'top_5_shap_reasons')
    reasons: list[AlertReason] = []
    raw_reasons = raw.get("reasons") or raw.get("top_5_shap_reasons") or []
    for r in raw_reasons:
        if not isinstance(r, Mapping):
            continue
        contrib = opt_float(r.get("contribution", r.get("shap_value")))
        if contrib is None:
            continue
        direction = opt_str(r.get("direction")) or ("positive" if contrib >= 0 else "negative")
        if direction not in ("positive", "negative"):
            direction = "positive" if contrib >= 0 else "negative"
        reasons.append(
            AlertReason(
                feature=str(r.get("feature", "unknown_feature")),
                label=str(r.get("label", r.get("feature", "unknown_feature"))),
                value_display=str(r.get("value_display", "Not available")),
                contribution=contrib,
                direction=direction,  # type: ignore[arg-type]
            )
        )

    reasons_scope_note = str(
        raw.get("shap_scope_note")
        or "SHAP contributions explain the local XGBoost model component only (not full fusion)."
    )

    hint_obj: Optional[AlertHint] = None
    raw_hint = raw.get("hint")
    if isinstance(raw_hint, Mapping):
        hint_obj = AlertHint(
            corroboration_band=str(raw_hint.get("corroboration_band", "2_banks")),
            component_size=opt_int(raw_hint.get("component_size")),
            component_bank_count=opt_int(raw_hint.get("component_bank_count")),
            pattern_types=[str(p) for p in raw_hint.get("pattern_types", [])]
            if isinstance(raw_hint.get("pattern_types"), list)
            else [],
            expires_bucket=opt_str(raw_hint.get("expires_bucket")),
        )

    # Scoped 1-2 hop neighbourhood around subject token (only tokens/edges permitted for this bank)
    nodes: list[GraphNode] = [
        GraphNode(
            token=summary.sender_token,
            kind="account",
            risk_band=summary.risk_band,
            bank_count=hint_obj.component_bank_count if hint_obj else None,
            is_subject=True,
        )
    ]
    seen_tokens = {summary.sender_token}
    edges: list[GraphEdge] = []

    if summary.receiver_token and summary.receiver_token not in seen_tokens:
        seen_tokens.add(summary.receiver_token)
        nodes.append(
            GraphNode(
                token=summary.receiver_token,
                kind="account",
                risk_band="medium",
                bank_count=None,
                is_subject=False,
            )
        )

    if sample_edges:
        for e in sample_edges:
            sub_by = e.get("submitted_by")
            if isinstance(sub_by, list) and scope.bank_id and scope.bank_id not in sub_by:
                continue
            src = str(e.get("source", ""))
            dst = str(e.get("target", ""))
            if src == summary.sender_token or dst == summary.sender_token:
                edges.append(
                    GraphEdge(
                        source=src,
                        target=dst,
                        amount_bucket=str(e.get("amount_bucket", "unknown")),
                        time_bucket=str(e.get("time_bucket", summary.created_bucket)),
                        count=int(e.get("count", 1)),
                    )
                )
                for ntok in (src, dst):
                    if ntok and ntok not in seen_tokens:
                        seen_tokens.add(ntok)
                        nodes.append(
                            GraphNode(
                                token=ntok,
                                kind="entity" if "_ent_" in ntok else "account",
                                risk_band="medium",
                                bank_count=None,
                                is_subject=False,
                            )
                        )
    else:
        for ntok in raw.get("neighbourhood_tokens") or []:
            ntok_s = str(ntok)
            if ntok_s not in seen_tokens:
                seen_tokens.add(ntok_s)
                nodes.append(
                    GraphNode(
                        token=ntok_s,
                        kind="entity" if "_ent_" in ntok_s else "account",
                        risk_band="medium",
                        bank_count=None,
                        is_subject=False,
                    )
                )
                edges.append(
                    GraphEdge(
                        source=summary.sender_token,
                        target=ntok_s,
                        amount_bucket=summary.amount_bucket or "Not available",
                        time_bucket=summary.created_bucket,
                        count=1,
                    )
                )

    timeline: list[AlertTimelineEvent] = []
    for idx, t in enumerate(raw.get("timeline") or [], start=1):
        if isinstance(t, Mapping):
            timeline.append(
                AlertTimelineEvent(
                    seq=opt_int(t.get("seq")) or idx,
                    bucket=str(t.get("bucket", summary.created_bucket)),
                    kind=str(t.get("kind", "event")),
                    title=str(t.get("title", "Activity")),
                    detail=str(t.get("detail", "")),
                )
            )
    if not timeline:
        timeline.append(
            AlertTimelineEvent(
                seq=1,
                bucket=summary.created_bucket,
                kind="local_score",
                title="Scored inside bank",
                detail=f"Local XGBoost and Global MLP evaluated {summary.sender_token}.",
            )
        )

    raw_ver = raw.get("versions") or {}
    versions = AlertVersions(
        model=opt_str(raw_ver.get("model") or raw_ver.get("global_mlp")),
        feature_schema=opt_str(raw_ver.get("feature_schema")),
        calibration=opt_str(raw_ver.get("calibration") or raw_ver.get("fusion_head")),
        token_period=opt_str(raw_ver.get("token_period")),
    )

    # Scoped related alerts & typical bank component medians (only computed inside owning bank)
    related_alerts: list[RelatedAlertRef] = []
    typical_scores: Optional[TypicalComponentScores] = None
    if all_alerts:
        local_vals: list[float] = []
        global_vals: list[float] = []
        graph_vals: list[float] = []
        subject_tokens = {summary.sender_token}
        if summary.receiver_token:
            subject_tokens.add(summary.receiver_token)

        for other in all_alerts:
            if not isinstance(other, Mapping):
                continue
            obid = opt_str(other.get("bank") or other.get("bank_id"))
            if obid != summary.bank or not scope.allows_bank(obid):
                continue
            ls = opt_float(other.get("local_score", other.get("local_xgboost_score")))
            gs = opt_float(other.get("global_score", other.get("global_mlp_score")))
            gr = opt_float(other.get("graph_score", other.get("graph_feature_score")))
            if ls is not None:
                local_vals.append(ls)
            if gs is not None:
                global_vals.append(gs)
            if gr is not None:
                graph_vals.append(gr)

            o_id = opt_str(other.get("id") or other.get("alert_id"))
            if not o_id or o_id == summary.id:
                continue
            o_sender = opt_str(other.get("sender_token") or other.get("token"))
            o_recv = opt_str(other.get("receiver_token"))
            match_s = o_sender in subject_tokens if o_sender else False
            match_r = o_recv in subject_tokens if o_recv else False
            if match_s or match_r:
                role_in = "both" if (match_s and match_r) else ("sender" if match_s else "receiver")
                o_triage = (triage_map or {}).get(o_id, {}).get("status", "new")
                if o_triage not in ("new", "in_review", "escalated", "false_positive"):
                    o_triage = "new"
                o_fused = opt_float(other.get("fused_score", other.get("fused_risk_score")))
                related_alerts.append(
                    RelatedAlertRef(
                        id=o_id,
                        risk_band=normalize_risk_band(other.get("risk_band"), fused_score=o_fused),
                        triage_status=o_triage,
                        created_bucket=str(other.get("created_bucket") or other.get("time_bucket") or "Not available"),
                        fused_score=o_fused,
                        role_in_alert=role_in,  # type: ignore[arg-type]
                    )
                )

        if len(local_vals) >= 2 or len(global_vals) >= 2 or len(graph_vals) >= 2:
            typical_scores = TypicalComponentScores(
                local_score=round(float(median(local_vals)), 4) if len(local_vals) >= 2 else None,
                global_score=round(float(median(global_vals)), 4) if len(global_vals) >= 2 else None,
                graph_score=round(float(median(graph_vals)), 4) if len(graph_vals) >= 2 else None,
            )

    return AlertDetail(
        summary=summary,
        reasons=reasons,
        reasons_scope_note=reasons_scope_note,
        hint=hint_obj,
        neighbourhood=AlertNeighbourhood(nodes=nodes, edges=edges),
        timeline=timeline,
        versions=versions,
        triage_history=history,
        related_alerts=related_alerts[:8],
        typical_scores=typical_scores,
    )
