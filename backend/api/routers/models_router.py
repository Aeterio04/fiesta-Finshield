"""Routers for GET /api/models/lifecycle and GET /api/models/training."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request

from backend.api.adapters.models_adapter import adapt_models_lifecycle, adapt_models_training
from backend.api.deps import Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_mlops_lifecycle, fixture_overview
from backend.api.models.responses import (
    ApiResponse,
    MetaInfo,
    ModelsLifecycleData,
    ModelsTrainingData,
)
from shared.schemas.artifacts import FederatedTrainingArtifact, OverviewArtifact

router = APIRouter(prefix="/models", tags=["models"])


def _default_val_prevalence(request: Request) -> Optional[float]:
    ov = request.app.state.sources.load_json_artifact(
        "overview",
        ["overview.json"],
        ["overview.json"],
        validator=OverviewArtifact,
        fixture_provider=fixture_overview,
    )
    if isinstance(ov.payload, dict):
        split = ov.payload.get("split_summary") or {}
        if isinstance(split, dict) and isinstance(split.get("val"), dict):
            val_prev = split["val"].get("prevalence")
            if isinstance(val_prev, (int, float)):
                return float(val_prev)
    return None


@router.get("/lifecycle", response_model=ApiResponse[ModelsLifecycleData])
def get_models_lifecycle(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[ModelsLifecycleData]:
    require_allowed(scope.can_view_models_lifecycle, "model lifecycle and registry")
    loaded = request.app.state.sources.load_json_artifact(
        "models_lifecycle",
        ["mlops_lifecycle.json"],
        ["federated_training.json"],
        validator=FederatedTrainingArtifact,
        fixture_provider=fixture_mlops_lifecycle,
    )
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    data = adapt_models_lifecycle(
        loaded.payload,
        scope,
        default_prevalence=_default_val_prevalence(request),
    )
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            run_id=loaded.run_id,
            model_version=data.active_version,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )


@router.get("/training", response_model=ApiResponse[ModelsTrainingData])
def get_models_training(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[ModelsTrainingData]:
    require_allowed(scope.can_view_models_training, "federated training metrics")
    loaded = request.app.state.sources.load_json_artifact(
        "models_lifecycle",
        ["mlops_lifecycle.json"],
        ["federated_training.json"],
        validator=FederatedTrainingArtifact,
        fixture_provider=fixture_mlops_lifecycle,
    )
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    data = adapt_models_training(
        loaded.payload,
        scope,
        default_prevalence=_default_val_prevalence(request),
    )
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            run_id=loaded.run_id,
            model_version=loaded.model_version,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )
