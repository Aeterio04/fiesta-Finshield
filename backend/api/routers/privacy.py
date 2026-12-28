"""Routers for GET /api/privacy and GET /api/privacy/firewall."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from backend.api.adapters.common import combine_sources
from backend.api.adapters.privacy_audit_adapter import adapt_privacy, adapt_privacy_firewall
from backend.api.deps import Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_audit_events, fixture_privacy
from backend.api.models.responses import (
    ApiResponse,
    MetaInfo,
    PrivacyData,
    PrivacyFirewallData,
)
from shared.schemas.artifacts import PrivacyArtifact

router = APIRouter(prefix="/privacy", tags=["privacy"])


@router.get("", response_model=ApiResponse[PrivacyData])
def get_privacy(request: Request, scope: Scope = Depends(get_scope)) -> ApiResponse[PrivacyData]:
    require_allowed(scope.can_view_privacy, "privacy budgets and modes")
    loaded = request.app.state.sources.load_json_artifact(
        "privacy",
        ["privacy.json"],
        ["privacy.json"],
        validator=PrivacyArtifact,
        fixture_provider=fixture_privacy,
    )
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    data = adapt_privacy(loaded.payload)
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )


@router.get("/firewall", response_model=ApiResponse[PrivacyFirewallData])
def get_privacy_firewall(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[PrivacyFirewallData]:
    require_allowed(scope.can_view_privacy, "egress and ingress firewall counts")
    sources = request.app.state.sources
    priv = sources.load_json_artifact(
        "privacy",
        ["privacy.json"],
        ["privacy.json"],
        validator=PrivacyArtifact,
        fixture_provider=fixture_privacy,
    )
    audit = sources.load_audit_events(fixture_provider=fixture_audit_events)
    if priv.status == "unavailable" or not isinstance(priv.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=priv.generated_at, notes=list(priv.notes)),
        )

    events = audit.payload if isinstance(audit.payload, list) else []
    data = adapt_privacy_firewall(priv.payload, events, scope)
    combined = combine_sources([priv.status, audit.status])
    notes = list(dict.fromkeys([*priv.notes, *audit.notes]))
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=combined,
            generated_at=priv.generated_at,
            seeds=[42],
            notes=notes,
        ),
    )
