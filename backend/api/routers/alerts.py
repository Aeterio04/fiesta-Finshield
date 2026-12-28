"""Routers for GET /api/alerts, GET /api/alerts/{id}, and PATCH /api/alerts/{id}/triage."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request

from backend.api.adapters.alerts_adapter import (
    adapt_alert_detail,
    adapt_alerts_list,
    find_scoped_alert_raw,
)
from backend.api.deps import Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_cross_bank, fixture_investigation
from backend.api.models.responses import (
    AlertDetail,
    AlertsListData,
    ApiResponse,
    MetaInfo,
    TriagePatchData,
    TriagePatchRequest,
)
from shared.schemas.artifacts import InvestigationArtifact

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _load_alerts(request: Request):
    return request.app.state.sources.load_json_artifact(
        "alerts",
        ["investigation_alerts.json"],
        ["investigation.json"],
        validator=InvestigationArtifact,
        fixture_provider=fixture_investigation,
    )


@router.get("", response_model=ApiResponse[AlertsListData])
def list_alerts(
    request: Request,
    scope: Scope = Depends(get_scope),
    view: Optional[
        Literal[
            "all",
            "all_open",
            "needs_review",
            "high_risk",
            "cross_bank",
            "in_review",
            "escalated",
            "false_positive",
        ]
    ] = Query(default=None),
    band: Optional[Literal["high", "medium", "low"]] = Query(default=None),
    status: Optional[Literal["new", "in_review", "escalated", "false_positive"]] = Query(default=None),
    pattern: Optional[str] = Query(default=None, max_length=64),
    cross_bank: Optional[Literal["released", "held", "none"]] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=128),
    sort: Literal[
        "priority",
        "risk_band",
        "fused_score",
        "local_score",
        "global_score",
        "graph_score",
        "ring_score",
        "created_bucket",
        "cross_bank",
        "status",
    ] = Query(default="priority"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> ApiResponse[AlertsListData]:
    loaded = _load_alerts(request)
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    triage_map = request.app.state.triage_store.get_all()
    data = adapt_alerts_list(
        loaded.payload,
        scope,
        triage_map,
        view=view,
        band=band,
        status=status,
        pattern=pattern,
        cross_bank=cross_bank,
        q=q,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
    notes = list(loaded.notes)
    if data.counts_only:
        notes.append("Central roles receive aggregate counts only; individual alert details are bank-scoped.")
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            run_id=loaded.run_id,
            model_version=loaded.model_version,
            seeds=list(loaded.seeds) or [42],
            notes=notes,
        ),
    )


@router.get("/{alert_id}", response_model=ApiResponse[AlertDetail])
def get_alert_detail(
    alert_id: str,
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[AlertDetail]:
    require_allowed(scope.can_view_alert_details, "individual alert details")
    loaded = _load_alerts(request)
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    raw_alert = find_scoped_alert_raw(loaded.payload, alert_id, scope)
    triage_map = request.app.state.triage_store.get_all()
    triage_rec = triage_map.get(alert_id)
    cb = request.app.state.sources.load_json_artifact(
        "network",
        ["cross_bank_intelligence.json"],
        ["cross_bank.json"],
        fixture_provider=fixture_cross_bank,
    )
    sample_edges = cb.payload.get("edges") if isinstance(cb.payload, dict) else None
    all_alerts = loaded.payload.get("alerts") if isinstance(loaded.payload.get("alerts"), list) else None
    detail = adapt_alert_detail(
        raw_alert,
        scope,
        triage_rec,
        sample_edges=sample_edges,
        all_alerts=all_alerts,
        triage_map=triage_map,
    )
    return ApiResponse(
        data=detail,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            run_id=loaded.run_id,
            model_version=detail.versions.model,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )


@router.patch("/{alert_id}/triage", response_model=ApiResponse[TriagePatchData])
def patch_alert_triage(
    alert_id: str,
    body: TriagePatchRequest,
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[TriagePatchData]:
    require_allowed(scope.can_triage_alerts, "alert triage updates")
    loaded = _load_alerts(request)
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    raw_alert = find_scoped_alert_raw(loaded.payload, alert_id, scope)
    bank_id = str(raw_alert.get("bank") or raw_alert.get("bank_id"))
    new_status, history = request.app.state.triage_store.update_triage(
        alert_id=alert_id,
        bank_id=bank_id,
        new_status=body.status,
        note=body.note,
        scope=scope,
        emit_audit=True,
    )
    return ApiResponse(
        data=TriagePatchData(
            alert_id=alert_id,
            triage_status=new_status,
            history=history,
        ),
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            notes=list(loaded.notes),
        ),
    )
