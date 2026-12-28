"""Routers for GET /api/network, /api/network/patterns, and /api/network/evaluation."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request

from backend.api.adapters.network_adapter import (
    adapt_network_evaluation,
    adapt_network_graph,
    adapt_patterns,
)
from backend.api.deps import Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_cross_bank, fixture_e6, fixture_investigation
from backend.api.models.responses import (
    ApiResponse,
    MetaInfo,
    NetworkEvaluationData,
    NetworkGraphData,
    PatternsListData,
)
from shared.schemas.artifacts import CrossBankArtifact, InvestigationArtifact

router = APIRouter(prefix="/network", tags=["network"])


def _known_bank_tokens(request: Request, scope: Scope) -> Optional[set[str]]:
    if not scope.is_bank_role:
        return None
    inv = request.app.state.sources.load_json_artifact(
        "alerts",
        ["investigation_alerts.json"],
        ["investigation.json"],
        validator=InvestigationArtifact,
        fixture_provider=fixture_investigation,
    )
    toks: set[str] = set()
    if isinstance(inv.payload, dict) and isinstance(inv.payload.get("alerts"), list):
        for a in inv.payload["alerts"]:
            if not isinstance(a, dict):
                continue
            bid = a.get("bank") or a.get("bank_id")
            if bid != scope.bank_id:
                continue
            for key in ("sender_token", "receiver_token", "token"):
                if isinstance(a.get(key), str):
                    toks.add(a[key])
            for nt in a.get("neighbourhood_tokens") or []:
                if isinstance(nt, str):
                    toks.add(nt)
    return toks


def _validate_e6_shape(raw: Any) -> None:
    if not isinstance(raw, dict) or ("local_only" not in raw and "channel_b" not in raw):
        raise ValueError("Missing 'local_only' or 'channel_b' in e6_graph_patterns.json.")


@router.get("", response_model=ApiResponse[NetworkGraphData])
def get_network_graph(
    request: Request,
    scope: Scope = Depends(get_scope),
    pattern_id: Optional[str] = Query(default=None, max_length=64),
    token: Optional[str] = Query(default=None, max_length=128),
    depth: int = Query(default=1, ge=1, le=2),
    limit: int = Query(default=300, ge=1, le=300),
) -> ApiResponse[NetworkGraphData]:
    require_allowed(scope.can_view_network_graph, "token network graph")
    cb = request.app.state.sources.load_json_artifact(
        "network",
        ["cross_bank_intelligence.json"],
        ["cross_bank.json"],
        validator=CrossBankArtifact,
        fixture_provider=fixture_cross_bank,
    )
    if cb.status == "unavailable" or not isinstance(cb.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=cb.generated_at, notes=list(cb.notes)),
        )

    bank_tokens = _known_bank_tokens(request, scope)
    data = adapt_network_graph(
        cb.payload,
        scope,
        known_bank_tokens=bank_tokens,
        pattern_id=pattern_id,
        token=token,
        depth=depth,
        limit=limit,
    )
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=cb.status,
            generated_at=cb.generated_at,
            run_id=cb.run_id,
            seeds=list(cb.seeds) or [42],
            notes=list(cb.notes),
        ),
    )


@router.get("/patterns", response_model=ApiResponse[PatternsListData])
def get_network_patterns(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[PatternsListData]:
    require_allowed(scope.can_view_network_patterns, "detected network patterns")
    cb = request.app.state.sources.load_json_artifact(
        "network",
        ["cross_bank_intelligence.json"],
        ["cross_bank.json"],
        validator=CrossBankArtifact,
        fixture_provider=fixture_cross_bank,
    )
    if cb.status == "unavailable" or not isinstance(cb.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=cb.generated_at, notes=list(cb.notes)),
        )

    bank_tokens = _known_bank_tokens(request, scope)
    data = adapt_patterns(cb.payload, scope, known_bank_tokens=bank_tokens)
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=cb.status,
            generated_at=cb.generated_at,
            seeds=list(cb.seeds) or [42],
            notes=list(cb.notes),
        ),
    )


@router.get("/evaluation", response_model=ApiResponse[NetworkEvaluationData])
def get_network_evaluation(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[NetworkEvaluationData]:
    require_allowed(scope.can_view_network_evaluation, "E6 network evaluation results")
    e6 = request.app.state.sources.load_json_artifact(
        "e6_evaluation",
        ["e6_graph_patterns.json"],
        [],
        extra_real_validator=_validate_e6_shape,
        fixture_provider=fixture_e6,
    )
    if e6.status == "unavailable" or not isinstance(e6.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=e6.generated_at, notes=list(e6.notes)),
        )

    data = adapt_network_evaluation(e6.payload)
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=e6.status,
            generated_at=e6.generated_at,
            seeds=list(e6.seeds) or [42],
            notes=list(e6.notes),
        ),
    )
