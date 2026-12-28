"""Tests for Task 5 backend API extensions (network pattern fallback & E7 per-bank scoping)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.settings import ApiSettings


def test_patterns_sorted_by_ring_score_descending(tmp_path: Path) -> None:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir()
    settings = ApiSettings(
        experiments_dir=tmp_path / "exp",
        mock_dir=tmp_path / "mock",
        ui_state_dir=tmp_path / "ui",
        audit_log_path=tmp_path / "audit.log",
        use_fixtures=True,
    )

    test_app = create_app(settings=settings)
    with TestClient(test_app) as client:
        res = client.get("/api/network/patterns", headers={"X-FinShield-Role": "consortium"})
        assert res.status_code == 200
        scores = [item["ring_score"] for item in res.json()["data"]["items"]]
        assert scores == sorted(scores, reverse=True)


def test_summary_only_mock_pattern_falls_back_for_consortium_not_empty_tokens(tmp_path: Path) -> None:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir()
    (tmp_path / "mock" / "cross_bank.json").write_text(
        json.dumps(
            {
                "is_mock": True,
                "nodes": [
                    {"id": "tok_a", "namespace": "acct", "risk_band": "high", "bank_count": 2},
                    {"id": "tok_b", "namespace": "acct", "risk_band": "medium", "bank_count": 2},
                ],
                "edges": [
                    {"src": "tok_a", "dst": "tok_b", "amount_bucket": "10k_to_50k", "time_bucket": "2022-09-07T00_to_06", "count": 2}
                ],
                "detected_patterns": [
                    {"pattern_id": "pat-no-toks-field", "pattern_type": "CYCLE", "component_size": 2, "bank_count": 2, "ring_score": 80, "release_status": "released"},
                    {"pattern_id": "pat-explicit-empty", "pattern_type": "FAN-IN", "component_size": 0, "bank_count": 1, "ring_score": 40, "release_status": "held", "tokens": []},
                ],
                "release_gate_summary": {"k_threshold": 2, "hints_released": 1, "hints_suppressed_k_lt_2": 1},
                "e6_evaluation_summary": {},
            }
        ),
        encoding="utf-8",
    )
    from backend.api.main import create_app

    test_app = create_app(
        settings=ApiSettings(
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=tmp_path / "audit.log",
            use_fixtures=False,
        )
    )
    with TestClient(test_app) as client:
        r_missing = client.get("/api/network?pattern_id=pat-no-toks-field", headers={"X-FinShield-Role": "consortium"})
        assert r_missing.status_code == 200
        assert r_missing.json()["data"]["total_nodes"] == 2

        r_empty = client.get("/api/network?pattern_id=pat-explicit-empty", headers={"X-FinShield-Role": "consortium"})
        assert r_empty.status_code == 200
        assert r_empty.json()["data"]["total_nodes"] == 0


def test_e7_per_bank_curves_scoped_by_role_and_omits_unexported_fields(tmp_path: Path) -> None:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir()
    from backend.api.main import create_app

    fixture_app = create_app(
        settings=ApiSettings(
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=tmp_path / "audit.log",
            use_fixtures=True,
        )
    )
    with TestClient(fixture_app) as client:
        r_bank_a = client.get("/api/experiments/e7", headers={"X-FinShield-Role": "bank_a"})
        assert r_bank_a.status_code == 200
        pb_a = r_bank_a.json()["data"]["per_bank_curves"]
        assert [c["bank_id"] for c in pb_a] == ["bank_A"]

        r_cons = client.get("/api/experiments/e7", headers={"X-FinShield-Role": "consortium"})
        assert r_cons.status_code == 200
        pb_cons = r_cons.json()["data"]["per_bank_curves"]
        assert [c["bank_id"] for c in pb_cons] == ["bank_A", "bank_B", "bank_D"]
        assert r_cons.json()["data"]["support"] == 36
        assert r_cons.json()["data"]["seed_count"] == 4
