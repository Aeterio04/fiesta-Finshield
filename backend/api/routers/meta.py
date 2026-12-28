"""Routers for GET /api/health and GET /api/meta."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from backend.api.deps import ALL_API_ROLES, ROLE_SCOPES, Scope, get_scope
from backend.api.fixtures.experiments import (
    fixture_audit_events,
    fixture_cross_bank,
    fixture_investigation,
    fixture_mlops_lifecycle,
    fixture_overview,
    fixture_privacy,
)
from backend.api.models.responses import (
    ApiResponse,
    ArtifactReadinessItem,
    HealthData,
    MetaData,
    MetaDatasetInfo,
    MetaInfo,
    PageAvailability,
    RoleDescriptor,
)
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.schemas.artifacts import (
    CrossBankArtifact,
    FederatedTrainingArtifact,
    InvestigationArtifact,
    OverviewArtifact,
    PrivacyArtifact,
)

router = APIRouter(tags=["meta"])


def _probe_artifacts(request: Request) -> list[ArtifactReadinessItem]:
    sources = request.app.state.sources
    checks = [
        sources.load_json_artifact("overview", ["overview.json"], ["overview.json"], validator=OverviewArtifact, fixture_provider=fixture_overview),
        sources.load_json_artifact("alerts", ["investigation_alerts.json"], ["investigation.json"], validator=InvestigationArtifact, fixture_provider=fixture_investigation),
        sources.load_json_artifact("network", ["cross_bank_intelligence.json"], ["cross_bank.json"], validator=CrossBankArtifact, fixture_provider=fixture_cross_bank),
        sources.load_json_artifact("models_lifecycle", ["mlops_lifecycle.json"], ["federated_training.json"], validator=FederatedTrainingArtifact, fixture_provider=fixture_mlops_lifecycle),
        sources.load_json_artifact("privacy", ["privacy.json"], ["privacy.json"], validator=PrivacyArtifact, fixture_provider=fixture_privacy),
        sources.load_audit_events(fixture_provider=fixture_audit_events),
    ]
    return [
        ArtifactReadinessItem(
            artifact=c.artifact_key,
            status=c.status,
            reason=c.notes[0] if c.notes else None,
        )
        for c in checks
    ]


@router.get("/health", response_model=ApiResponse[HealthData])
def get_health(request: Request, scope: Scope = Depends(get_scope)) -> ApiResponse[HealthData]:
    del scope  # Validated via get_scope
    settings = request.app.state.settings
    readiness = _probe_artifacts(request)
    ml_dir = settings.experiments_dir.parent.parent / "ml" / "models" / "global_mlp.py"
    ml_ready = ml_dir.is_file() and ml_dir.stat().st_size > 0
    has_unavail = any(a.status == "unavailable" for a in readiness)
    source = "unavailable" if all(a.status == "unavailable" for a in readiness) else (
        "live" if all(a.status == "live" for a in readiness) else (
            "mock" if all(a.status == "mock" for a in readiness) else "mixed"
        )
    )
    return ApiResponse(
        data=HealthData(
            status="degraded" if has_unavail else "ok",
            mode=settings.mode,
            ml_ready=ml_ready,
            artifacts=readiness,
        ),
        meta=MetaInfo(
            source=source,  # type: ignore[arg-type]
            generated_at=datetime.now(timezone.utc),
            seeds=[42],
            notes=[] if ml_ready else ["ML models package is currently empty; showing available artifacts or mock data."],
        ),
    )


@router.get("/meta", response_model=ApiResponse[MetaData])
def get_meta(request: Request, scope: Scope = Depends(get_scope)) -> ApiResponse[MetaData]:
    readiness = {a.artifact: a.status for a in _probe_artifacts(request)}
    sources = request.app.state.sources
    ov = sources.load_json_artifact("overview", ["overview.json"], ["overview.json"], validator=OverviewArtifact, fixture_provider=fixture_overview)
    mlops = sources.load_json_artifact("models_lifecycle", ["mlops_lifecycle.json"], ["federated_training.json"], validator=FederatedTrainingArtifact, fixture_provider=fixture_mlops_lifecycle)

    roles = [
        RoleDescriptor(
            id=rid,
            label=ROLE_SCOPES[rid].label,
            bank_id=ROLE_SCOPES[rid].bank_id,
            can_trigger_demo=ROLE_SCOPES[rid].can_trigger_demo,
            can_triage=ROLE_SCOPES[rid].can_triage_alerts,
        )
        for rid in ALL_API_ROLES
    ]
    active_role = next(r for r in roles if r.id == scope.role)

    pages = [
        PageAvailability(
            page="overview",
            allowed=True,
            scope_summary="own bank + global" if scope.is_bank_role else ("aggregate + security" if scope.can_view_overview_security else "aggregate"),
            data_status=readiness["overview"],
        ),
        PageAvailability(
            page="alerts",
            allowed=True,
            scope_summary="own bank only" if scope.is_bank_role else "counts only",
            data_status=readiness["alerts"],
        ),
        PageAvailability(
            page="network",
            allowed=scope.can_view_network_graph or scope.can_view_network_patterns,
            scope_summary="own submitted tokens + hints" if scope.is_bank_role else (
                "full token graph" if scope.can_view_all_network_tokens else (
                    "aggregate pattern results" if scope.can_view_network_patterns else "no access"
                )
            ),
            data_status=readiness["network"],
        ),
        PageAvailability(
            page="models",
            allowed=scope.can_view_models_lifecycle,
            scope_summary="own metrics + global" if scope.is_bank_role else ("read lineage" if not scope.can_view_models_training else "all"),
            data_status=readiness["models_lifecycle"],
        ),
        PageAvailability(
            page="privacy",
            allowed=scope.can_view_privacy,
            scope_summary="own events + modes" if scope.is_bank_role else "all",
            data_status=readiness["privacy"],
        ),
        PageAvailability(
            page="typology",
            allowed=scope.can_view_typology_lab,
            scope_summary="own + global curves" if scope.is_bank_role else ("all" if scope.can_view_typology_lab else "no access"),
            data_status=readiness["models_lifecycle"],
        ),
        PageAvailability(
            page="live_run",
            allowed=True,
            scope_summary="own lane" if scope.is_bank_role else "all lanes",
            data_status="live",
        ),
    ]

    dataset_name = (ov.payload or {}).get("dataset_name", "IBM AML-Data HI-Small") if isinstance(ov.payload, dict) else "IBM AML-Data HI-Small"
    active_model = mlops.model_version or ov.model_version

    return ApiResponse(
        data=MetaData(
            active_role=active_role,
            roles=roles,
            dataset=MetaDatasetInfo(
                name=str(dataset_name),
                synthetic=True,
                partition_rule="Largest-positive-transaction (LPT) source-bank ownership",
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                protocol_version=PROTOCOL_VERSION,
                primary_seed=42,
            ),
            versions={
                "active_global_model": active_model,
                "feature_schema": FEATURE_SCHEMA_VERSION,
                "protocol": PROTOCOL_VERSION,
            },
            pages=pages,
        ),
        meta=MetaInfo(
            source=ov.status,
            generated_at=ov.generated_at,
            model_version=active_model,
            seeds=[42],
            notes=list(ov.notes),
        ),
    )
