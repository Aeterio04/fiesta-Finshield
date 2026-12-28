"""Shared fixtures for tests/api/."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.settings import ApiSettings


@pytest.fixture()
def api_settings_coherent(tmp_path: Path) -> ApiSettings:
    """Isolated settings pointing to empty experiments/mock dirs so coherent sample_world is active."""
    exp = tmp_path / "experiments"
    mock = tmp_path / "mock"
    ui_state = tmp_path / "ui_state"
    audit = tmp_path / "audit" / "audit.log"
    mlruns = tmp_path / "mlruns"
    exp.mkdir(parents=True)
    mock.mkdir(parents=True)
    return ApiSettings(
        mode="dev",
        experiments_dir=exp,
        mock_dir=mock,
        ui_state_dir=ui_state,
        audit_log_path=audit,
        mlruns_dir=mlruns,
        use_fixtures=True,
        prefer_coherent_fixtures=False,
        demo_timeout_seconds=30.0,
        sse_heartbeat_seconds=0.2,
    )


@pytest.fixture()
def client(api_settings_coherent: ApiSettings) -> TestClient:
    """FastAPI TestClient backed by isolated coherent sample_world."""
    app = create_app(api_settings_coherent)
    return TestClient(app)


@pytest.fixture()
def repo_mock_client(tmp_path: Path) -> TestClient:
    """FastAPI TestClient backed by the repository's real artifacts/mock/ directory."""
    repo_root = Path(__file__).resolve().parents[2]
    settings = ApiSettings(
        mode="dev",
        experiments_dir=tmp_path / "empty_experiments",
        mock_dir=repo_root / "artifacts" / "mock",
        ui_state_dir=tmp_path / "ui_state",
        audit_log_path=tmp_path / "audit" / "audit.log",
        mlruns_dir=tmp_path / "mlruns",
        use_fixtures=True,
    )
    settings.experiments_dir.mkdir(parents=True)
    return TestClient(create_app(settings))
