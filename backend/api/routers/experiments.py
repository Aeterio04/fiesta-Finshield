"""Router for GET /api/experiments/{exp_id} (e1..e5, e7, e8)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from backend.api.adapters.experiments_adapter import adapt_experiment
from backend.api.deps import ApiError, Scope, get_scope, require_allowed
from backend.api.fixtures.experiments import fixture_experiment
from backend.api.models.responses import ApiResponse, ExperimentData, MetaInfo

router = APIRouter(prefix="/experiments", tags=["experiments"])

EXPERIMENT_FILES: dict[str, tuple[list[str], list[str]]] = {
    "e1": (["e1_baselines.json"], []),
    "e2": (["e2_federated_uplift.json"], []),
    "e3": (["e3_privacy_utility.json"], []),
    "e4": (["e4_trust_robustness.json"], []),
    "e5": (["e5_membership_inference.json"], []),
    "e7": (["e7_heldout_typology.json"], ["typology_demo.json"]),
    "e8": (["e8_ablations.json"], []),
}


def _validate_non_empty_dict(raw: Any) -> None:
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Experiment artifact must be a non-empty JSON object.")


@router.get("/{exp_id}", response_model=ApiResponse[ExperimentData])
def get_experiment(
    exp_id: str,
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[ExperimentData]:
    norm_id = exp_id.strip().lower()
    if norm_id not in EXPERIMENT_FILES:
        raise ApiError(
            status_code=404,
            code="EXPERIMENT_NOT_FOUND",
            message=f"Unknown experiment '{exp_id}'.",
            hint=f"Allowed IDs: {', '.join(sorted(EXPERIMENT_FILES))}.",
        )
    require_allowed(norm_id in scope.can_view_experiments, f"experiment {norm_id}")

    real_files, mock_files = EXPERIMENT_FILES[norm_id]
    loaded = request.app.state.sources.load_json_artifact(
        f"experiment_{norm_id}",
        real_files,
        mock_files,
        extra_real_validator=_validate_non_empty_dict,
        fixture_provider=lambda eid=norm_id: fixture_experiment(eid),
    )
    if loaded.status == "unavailable" or not isinstance(loaded.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(source="unavailable", generated_at=loaded.generated_at, notes=list(loaded.notes)),
        )

    data = adapt_experiment(norm_id, loaded.payload, scope)
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=loaded.status,
            generated_at=loaded.generated_at,
            seeds=list(loaded.seeds) or [42],
            notes=list(loaded.notes),
        ),
    )
