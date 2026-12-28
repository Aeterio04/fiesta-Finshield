"""Router for GET /api/overview."""

from __future__ import annotations

from collections import Counter
from fastapi import APIRouter, Depends, Request

from backend.api.adapters.common import combine_sources, normalize_risk_band, opt_float
from backend.api.adapters.overview_adapter import adapt_overview
from backend.api.deps import Scope, get_scope
from backend.api.fixtures.experiments import (
    fixture_audit_events,
    fixture_cross_bank,
    fixture_investigation,
    fixture_mlops_lifecycle,
    fixture_overview,
)
from backend.api.models.responses import ApiResponse, MetaInfo, OverviewData
from shared.schemas.artifacts import (
    CrossBankArtifact,
    FederatedTrainingArtifact,
    InvestigationArtifact,
    OverviewArtifact,
)

router = APIRouter(tags=["overview"])


@router.get("/overview", response_model=ApiResponse[OverviewData])
def get_overview(request: Request, scope: Scope = Depends(get_scope)) -> ApiResponse[OverviewData]:
    sources = request.app.state.sources
    ov = sources.load_json_artifact(
        "overview",
        ["overview.json"],
        ["overview.json"],
        validator=OverviewArtifact,
        fixture_provider=fixture_overview,
    )
    if ov.status == "unavailable" or not isinstance(ov.payload, dict):
        return ApiResponse(
            data=None,
            meta=MetaInfo(
                source="unavailable",
                generated_at=ov.generated_at,
                notes=list(ov.notes),
            ),
        )

    inv = sources.load_json_artifact(
        "alerts",
        ["investigation_alerts.json"],
        ["investigation.json"],
        validator=InvestigationArtifact,
        fixture_provider=fixture_investigation,
    )
    cb = sources.load_json_artifact(
        "network",
        ["cross_bank_intelligence.json"],
        ["cross_bank.json"],
        validator=CrossBankArtifact,
        fixture_provider=fixture_cross_bank,
    )
    mlops = sources.load_json_artifact(
        "models_lifecycle",
        ["mlops_lifecycle.json"],
        ["federated_training.json"],
        validator=FederatedTrainingArtifact,
        fixture_provider=fixture_mlops_lifecycle,
    )
    audit = sources.load_audit_events(fixture_provider=fixture_audit_events)
    triage_map = request.app.state.triage_store.get_all()

    by_bank: Counter[str] = Counter()
    by_band: Counter[str] = Counter()
    by_bank_and_band: dict[str, dict[str, int]] = {}
    if isinstance(inv.payload, dict) and isinstance(inv.payload.get("alerts"), list):
        for a in inv.payload["alerts"]:
            if not isinstance(a, dict):
                continue
            bid = a.get("bank") or a.get("bank_id")
            aid = a.get("id") or a.get("alert_id")
            if not bid or not scope.allows_bank(str(bid)):
                continue
            t_status = (triage_map.get(str(aid)) or {}).get("status", "new")
            if t_status == "false_positive":
                continue
            bid_s = str(bid)
            by_bank[bid_s] += 1
            rb = normalize_risk_band(
                a.get("risk_band"),
                fused_score=opt_float(a.get("fused_score", a.get("fused_risk_score"))),
            )
            by_band[rb] += 1
            band_map = by_bank_and_band.setdefault(bid_s, {"high": 0, "medium": 0, "low": 0})
            band_map[rb] += 1

    verified_banks: set[str] | None = None
    extra_pipeline: dict[str, int | None] = {}
    if isinstance(mlops.payload, dict):
        cycles = mlops.payload.get("outer_cycles")
        if isinstance(cycles, list):
            extra_pipeline["periodic_completed_cycles"] = len(cycles)
        active_ver = ov.payload.get("active_global_model_version") or mlops.payload.get("active_version")
        for rv in mlops.payload.get("registry_versions") or []:
            if isinstance(rv, dict) and rv.get("version") == active_ver and isinstance(rv.get("verified_banks"), list):
                verified_banks = {str(b) for b in rv["verified_banks"]}
                break

    if isinstance(cb.payload, dict):
        edges = cb.payload.get("edges")
        if isinstance(edges, list) and not scope.is_bank_role:
            extra_pipeline["near_real_time_edges"] = len(edges)
        rel = cb.payload.get("release_gate_summary")
        if isinstance(rel, dict) and isinstance(rel.get("hints_released"), int) and not scope.is_bank_role:
            extra_pipeline["near_real_time_hints_released"] = rel["hints_released"]

    if isinstance(inv.payload, dict) and isinstance(inv.payload.get("alerts"), list):
        scoped_flags = [
            a
            for a in inv.payload["alerts"]
            if isinstance(a, dict)
            and scope.allows_bank(str(a.get("bank") or a.get("bank_id") or ""))
            and (a.get("cross_bank") in ("released", "held") or a.get("hint") is not None)
        ]
        extra_pipeline["near_real_time_flags"] = len(scoped_flags)
        if scope.is_bank_role:
            extra_pipeline["near_real_time_hints_released"] = sum(
                1 for a in scoped_flags if a.get("cross_bank") == "released" or a.get("hint") is not None
            )

    data = adapt_overview(
        ov.payload,
        scope,
        {
            "by_bank": dict(by_bank),
            "by_band": dict(by_band),
            "by_bank_and_band": by_bank_and_band,
        },
        audit.payload if isinstance(audit.payload, list) else None,
        verified_banks=verified_banks,
        extra_pipeline_counts=extra_pipeline,
    )
    combined_source = combine_sources([ov.status, audit.status])
    notes = list(dict.fromkeys([*ov.notes, *audit.notes]))
    return ApiResponse(
        data=data,
        meta=MetaInfo(
            source=combined_source,
            generated_at=ov.generated_at,
            run_id=ov.run_id,
            model_version=ov.model_version,
            seeds=list(ov.seeds) or [42],
            notes=notes,
        ),
    )
