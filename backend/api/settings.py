"""Configuration settings for the FinShield FastAPI layer."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ApiSettings:
    """Immutable runtime settings resolved from environment variables."""

    host: str = "127.0.0.1"
    port: int = 8000
    mode: Literal["dev", "demo"] = "dev"
    experiments_dir: Path = field(default_factory=lambda: _repo_root() / "artifacts" / "experiments")
    mock_dir: Path = field(default_factory=lambda: _repo_root() / "artifacts" / "mock")
    ui_state_dir: Path = field(default_factory=lambda: _repo_root() / "artifacts" / "ui_state")
    audit_log_path: Path = field(default_factory=lambda: _repo_root() / "artifacts" / "audit" / "audit.log")
    mlruns_dir: Path = field(default_factory=lambda: _repo_root() / "artifacts" / "models" / "mlruns")
    configs_dir: Path = field(default_factory=lambda: _repo_root() / "configs")
    frontend_dist_dir: Path = field(default_factory=lambda: _repo_root() / "frontend" / "dist")
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )
    use_fixtures: bool = True
    prefer_coherent_fixtures: bool = False
    demo_timeout_seconds: float = 60.0
    sse_heartbeat_seconds: float = 10.0

    @property
    def triage_path(self) -> Path:
        return self.ui_state_dir / "triage.json"


def get_settings() -> ApiSettings:
    """Load ApiSettings from environment variables with safe defaults."""
    root = _repo_root()
    raw_mode = os.getenv("FINSHIELD_API_MODE", "dev").strip().lower()
    mode: Literal["dev", "demo"] = "demo" if raw_mode == "demo" else "dev"
    cors_raw = os.getenv("FINSHIELD_CORS_ORIGINS")
    if cors_raw:
        cors_origins = tuple(o.strip() for o in cors_raw.split(",") if o.strip())
    else:
        cors_origins = ("http://localhost:5173", "http://127.0.0.1:5173")

    return ApiSettings(
        host=os.getenv("FINSHIELD_API_HOST", "127.0.0.1"),
        port=int(os.getenv("FINSHIELD_API_PORT", "8000")),
        mode=mode,
        experiments_dir=Path(os.getenv("FINSHIELD_EXPERIMENTS_DIR", str(root / "artifacts" / "experiments"))),
        mock_dir=Path(os.getenv("FINSHIELD_MOCK_DIR", str(root / "artifacts" / "mock"))),
        ui_state_dir=Path(os.getenv("FINSHIELD_UI_STATE_DIR", str(root / "artifacts" / "ui_state"))),
        audit_log_path=Path(os.getenv("FINSHIELD_AUDIT_LOG", str(root / "artifacts" / "audit" / "audit.log"))),
        mlruns_dir=Path(os.getenv("FINSHIELD_MLRUNS_DIR", str(root / "artifacts" / "models" / "mlruns"))),
        configs_dir=Path(os.getenv("FINSHIELD_CONFIGS_DIR", str(root / "configs"))),
        frontend_dist_dir=Path(os.getenv("FINSHIELD_FRONTEND_DIST", str(root / "frontend" / "dist"))),
        cors_origins=cors_origins,
        use_fixtures=os.getenv("FINSHIELD_USE_FIXTURES", "true").lower() in ("1", "true", "yes"),
        prefer_coherent_fixtures=os.getenv("FINSHIELD_PREFER_COHERENT_FIXTURES", "false").lower() in ("1", "true", "yes"),
        demo_timeout_seconds=float(os.getenv("FINSHIELD_DEMO_TIMEOUT_SECONDS", "60.0")),
        sse_heartbeat_seconds=float(os.getenv("FINSHIELD_SSE_HEARTBEAT_SECONDS", "10.0")),
    )
