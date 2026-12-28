"""Routers for POST /api/demo/runs, GET /api/demo/runs/{id}, and SSE /events."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from backend.api.deps import Scope, get_scope, get_sse_scope, require_allowed
from backend.api.models.responses import (
    ApiResponse,
    DemoRunStartData,
    DemoRunStateData,
    MetaInfo,
)

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/runs", response_model=ApiResponse[DemoRunStartData], status_code=202)
def start_demo_run(
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[DemoRunStartData]:
    require_allowed(scope.can_trigger_demo, "starting a live demo run")
    started = request.app.state.demo_runner.start_run()
    return ApiResponse(
        data=started,
        meta=MetaInfo(
            source=started.source,
            generated_at=datetime.now(timezone.utc),
            run_id=started.run_id,
            seeds=[42],
            notes=[],
        ),
    )


@router.get("/runs/{run_id}", response_model=ApiResponse[DemoRunStateData])
def get_demo_run(
    run_id: str,
    request: Request,
    scope: Scope = Depends(get_scope),
) -> ApiResponse[DemoRunStateData]:
    state = request.app.state.demo_runner.get_run_state(run_id, scope)
    notes = (
        ["Showing events for your bank lane and bank-neutral consortium steps only."]
        if scope.is_bank_role
        else []
    )
    return ApiResponse(
        data=state,
        meta=MetaInfo(
            source=state.source,
            generated_at=datetime.now(timezone.utc),
            run_id=state.run_id,
            seeds=[42],
            notes=notes,
        ),
    )


@router.get("/runs/{run_id}/events")
async def stream_demo_run_events(
    run_id: str,
    request: Request,
    scope: Scope = Depends(get_sse_scope),
    last_event_id: Optional[int] = None,
    last_event_id_header: Optional[str] = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    last_seq: Optional[int] = last_event_id
    if last_seq is None and last_event_id_header is not None:
        try:
            last_seq = int(last_event_id_header.strip())
        except ValueError:
            last_seq = None

    # Validate run exists before returning StreamingResponse
    request.app.state.demo_runner.get_run_state(run_id, scope)
    heartbeat = request.app.state.settings.sse_heartbeat_seconds
    gen = request.app.state.demo_runner.stream_events(
        run_id,
        scope,
        last_event_id=last_seq,
        heartbeat_seconds=heartbeat,
    )
    return StreamingResponse(
        gen,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
