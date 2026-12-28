"""FastAPI application factory, error handlers, CORS, and optional demo SPA serving."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api.deps import ApiError
from backend.api.demo_runner import DemoRunner
from backend.api.models.responses import ErrorDetail, ErrorResponse
from backend.api.routers import (
    alerts,
    audit,
    demo,
    experiments,
    meta,
    models_router,
    network,
    overview,
    privacy,
)
from backend.api.settings import ApiSettings, get_settings
from backend.api.sources import ArtifactSourceManager
from backend.api.triage_store import TriageStore

logger = logging.getLogger("finshield.api")


def create_app(
    settings: Optional[ApiSettings] = None,
    *,
    demo_runner: Optional[DemoRunner] = None,
) -> FastAPI:
    cfg = settings if settings is not None else get_settings()
    app = FastAPI(
        title="FinShield API",
        version="0.1.0",
        description="Thin RBAC-enforced REST & SSE API between the FinShield React UI and backend artifacts/orchestrator.",
    )

    app.state.settings = cfg
    app.state.sources = ArtifactSourceManager(cfg)
    app.state.triage_store = TriageStore(cfg.triage_path, audit_log_path=cfg.audit_log_path)
    app.state.demo_runner = demo_runner if demo_runner is not None else DemoRunner(
        mlruns_dir=cfg.mlruns_dir,
        timeout_seconds=cfg.demo_timeout_seconds,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["X-FinShield-Role", "Content-Type", "Last-Event-ID"],
    )

    @app.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorDetail(code=exc.code, message=exc.message, hint=exc.hint)
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", []))
        msg = first.get("msg", "Request validation failed.")
        body = ErrorResponse(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message=f"Invalid request parameter{f' ({loc})' if loc else ''}: {msg}",
                hint="Check parameter types, ranges, and allowed values.",
            )
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(HTTPException)
    async def _http_error_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        body = ErrorResponse(
            error=ErrorDetail(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
                hint="Check the endpoint path, method, and role permissions.",
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API error: %s", type(exc).__name__)
        body = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_ERROR",
                message="An unexpected internal error occurred.",
                hint="Retry the request or inspect server logs.",
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    for r in (
        meta.router,
        overview.router,
        alerts.router,
        network.router,
        models_router.router,
        experiments.router,
        privacy.router,
        audit.router,
        demo.router,
    ):
        app.include_router(r, prefix="/api")

    # Demo mode: serve built React bundle with SPA fallback on non-/api routes
    dist_dir: Path = cfg.frontend_dist_dir
    if cfg.mode == "demo" and dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        index_html = dist_dir / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        async def _spa_fallback(full_path: str):
            if full_path.startswith("api/") or full_path in ("api", "docs", "redoc", "openapi.json"):
                raise HTTPException(status_code=404, detail="Endpoint not found.")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and dist_dir.resolve() in candidate.parents:
                return FileResponse(str(candidate))
            if index_html.is_file():
                return FileResponse(str(index_html))
            raise HTTPException(status_code=404, detail="Frontend bundle not built.")

    return app


app = create_app()
