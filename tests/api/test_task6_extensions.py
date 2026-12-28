"""Tests for Task 6 backend API extensions (model lifecycle/training provenance & E1/E2/E8 bank scoping)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.settings import ApiSettings


def _fixture_client(tmp_path: Path) -> TestClient:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    app = create_app(
        settings=ApiSettings(
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=tmp_path / "audit.log",
            use_fixtures=True,
        )
    )
    return TestClient(app)


def test_lifecycle_provenance_and_role_scoping(tmp_path: Path) -> None:
    with _fixture_client(tmp_path) as client:
        r_cons = client.get("/api/models/lifecycle", headers={"X-FinShield-Role": "consortium"})
        assert r_cons.status_code == 200
        d_cons = r_cons.json()["data"]
        prod = next(v for v in d_cons["versions"] if v["version"] == d_cons["active_version"])
        assert prod["verified_bank_count"] == 4
        assert len(prod["gates"]) == 9
        assert prod["data_hash"] is not None
        assert len(prod["round_ids"]) == 6

        r_bank_a = client.get("/api/models/lifecycle", headers={"X-FinShield-Role": "bank_a"})
        assert r_bank_a.status_code == 200
        d_a = r_bank_a.json()["data"]
        prod_a = next(v for v in d_a["versions"] if v["version"] == d_a["active_version"])
        assert list(prod_a["metrics"]["per_bank"].keys()) == ["bank_A"]
        assert prod_a["verified_bank_count"] == 4


def test_training_per_bank_rounds_and_rejected_updates_scoped(tmp_path: Path) -> None:
    with _fixture_client(tmp_path) as client:
        r_cons = client.get("/api/models/training", headers={"X-FinShield-Role": "consortium"})
        assert r_cons.status_code == 200
        d_cons = r_cons.json()["data"]
        assert len(d_cons["per_bank_round_metrics"]) > 0
        assert len(d_cons["rejected_updates"]) == 1
        assert {x["bank_id"] for x in d_cons["per_bank_round_metrics"]} == {
            "bank_A",
            "bank_B",
            "bank_C",
            "bank_D",
        }

        r_bank_a = client.get("/api/models/training", headers={"X-FinShield-Role": "bank_a"})
        assert r_bank_a.status_code == 200
        d_a = r_bank_a.json()["data"]
        assert {x["bank_id"] for x in d_a["per_bank_round_metrics"]} == {"bank_A"}
        # Rejected update at bank_B is not exposed to bank_a
        assert d_a["rejected_updates"] == []


def test_e1_e2_e8_per_bank_results_scoped(tmp_path: Path) -> None:
    with _fixture_client(tmp_path) as client:
        for exp_id, field in (
            ("e1", "per_bank_baselines"),
            ("e2", "per_bank_uplift"),
            ("e8", "per_bank"),
        ):
            r_a = client.get(f"/api/experiments/{exp_id}", headers={"X-FinShield-Role": "bank_a"})
            assert r_a.status_code == 200
            rows_a = r_a.json()["data"][field]
            assert all(row["bank_id"] == "bank_A" for row in rows_a)

            r_c = client.get(f"/api/experiments/{exp_id}", headers={"X-FinShield-Role": "consortium"})
            assert r_c.status_code == 200
            rows_c = r_c.json()["data"][field]
            assert {row["bank_id"] for row in rows_c} == {"bank_A", "bank_B", "bank_C", "bank_D"}
