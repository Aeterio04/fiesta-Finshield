"""Routers for GET /api/audit and GET /api/quarantine."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request

from backend.api.adapters.privacy_audit_adapter import adapt_audit_events
from backend.api.deps import Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_audit_events
from backend.api.models.responses import ApiResponse, AuditListData, MetaInfo

router = APIRouter(tags=["audit"])


def _serve_audit(
    request: Request,
    scope: Scope,
    quarantine_only: bool,
    run_id: Optional[str],
    bank: Optional[str],
    gate: Optional[Literal["1", "2", "none"]],
    outcome: Optional[Literal["passed", "blocked", "info"]],
    message_type: Optional[str],
    reason: Optional[str],
    seq_min: Optional[int],
    seq_max: Optional[int],
    page: int,
    page_size: int,
) -> ApiResponse[AuditListData]:
    require_allowed(scope.can_view_privacy, "security audit metadata")
    if run_id:
        source_kind, generated_at, raw_entries = request.app.state.demo_runner.get_run_audit_events(run_id)
        data = adapt_audit_events(
            raw_entries,
            scope,
            quarantine_only=quarantine_only,
            bank=bank,
            gate=gate,
            outcome=outcome,
            message_type=message_type,
            reason=reason,
            seq_min=seq_min,
            seq_max=seq_max,
            page=page,
            page_size=page_size,
        )
        notes = [f"Showing isolated metadata audit log for demo run {run_id}."]
        if scope.is_bank_role:
            notes.append(f"Filtered strictly to {scope.bank_id}.")
        return ApiResponse(
            data=data,
            meta=MetaInfo(
                source=source_kind,  # type: ignore[arg-type]
                generated_at=generated_at,
                run_id=run_id,
                seeds=[42],
                notes=notes,
            ),
        )

    loaded = request.app.state.sources.load_audit_events(fixture_provider=fixture_audit_events)
    if loaded.status == "unavailable" or not isinstance(loaded.payload, list):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    data = adapt_audit_events(
        loaded.payload,
        scope,
        quarantine_only=quarantine_only,
        bank=bank,
        gate=gate,
        outcome=outcome,
        message_type=message_type,
        reason=reason,
        seq_min=seq_min,
        seq_max=seq_max,
        page=page,
        page_size=page_size,
    )
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )


@router.get("/audit", response_model=ApiResponse[AuditListData])
def get_audit(
    request: Request,
    scope: Scope = Depends(get_scope),
    run_id: Optional[str] = Query(default=None, max_length=64),
    bank: Optional[str] = Query(default=None, max_length=32),
    gate: Optional[Literal["1", "2", "none"]] = Query(default=None),
    outcome: Optional[Literal["passed", "blocked", "info"]] = Query(default=None),
    message_type: Optional[str] = Query(default=None, max_length=16),
    reason: Optional[str] = Query(default=None, max_length=128),
    seq_min: Optional[int] = Query(default=None, ge=1),
    seq_max: Optional[int] = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> ApiResponse[AuditListData]:
    return _serve_audit(
        request,
        scope,
        quarantine_only=False,
        run_id=run_id,
        bank=bank,
        gate=gate,
        outcome=outcome,
        message_type=message_type,
        reason=reason,
        seq_min=seq_min,
        seq_max=seq_max,
        page=page,
        page_size=page_size,
    )


@router.get("/quarantine", response_model=ApiResponse[AuditListData])
def get_quarantine(
    request: Request,
    scope: Scope = Depends(get_scope),
    run_id: Optional[str] = Query(default=None, max_length=64),
    bank: Optional[str] = Query(default=None, max_length=32),
    gate: Optional[Literal["1", "2", "none"]] = Query(default=None),
    outcome: Optional[Literal["passed", "blocked", "info"]] = Query(default=None),
    message_type: Optional[str] = Query(default=None, max_length=16),
    reason: Optional[str] = Query(default=None, max_length=128),
    seq_min: Optional[int] = Query(default=None, ge=1),
    seq_max: Optional[int] = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> ApiResponse[AuditListData]:
    return _serve_audit(
        request,
        scope,
        quarantine_only=True,
        run_id=run_id,
        bank=bank,
        gate=gate,
        outcome=outcome,
        message_type=message_type,
        reason=reason,
        seq_min=seq_min,
        seq_max=seq_max,
        page=page,
        page_size=page_size,
    )
