"""Tests 4 & 7: Missing, empty, corrupt artifacts, cache mtime refresh, nullability, and extra-field stripping."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.settings import ApiSettings

ADAPTER_ENDPOINT_CASES = [
    ("overview.json", "/api/overview", "consortium"),
    ("investigation_alerts.json", "/api/alerts", "bank_a"),
    ("cross_bank_intelligence.json", "/api/network", "consortium"),
    ("e6_graph_patterns.json", "/api/network/evaluation", "consortium"),
    ("mlops_lifecycle.json", "/api/models/lifecycle", "consortium"),
    ("privacy.json", "/api/privacy", "consortium"),
    ("e1_baselines.json", "/api/experiments/e1", "consortium"),
    ("e2_federated_uplift.json", "/api/experiments/e2", "consortium"),
    ("e3_privacy_utility.json", "/api/experiments/e3", "consortium"),
    ("e4_trust_robustness.json", "/api/experiments/e4", "consortium"),
    ("e5_membership_inference.json", "/api/experiments/e5", "consortium"),
    ("e7_heldout_typology.json", "/api/experiments/e7", "consortium"),
    ("e8_ablations.json", "/api/experiments/e8", "consortium"),
]


def _bare_client(tmp_path: Path, use_fixtures: bool = False) -> tuple[TestClient, ApiSettings]:
    exp = tmp_path / "experiments"
    mock = tmp_path / "mock"
    exp.mkdir(parents=True, exist_ok=True)
    mock.mkdir(parents=True, exist_ok=True)
    cfg = ApiSettings(
        experiments_dir=exp,
        mock_dir=mock,
        ui_state_dir=tmp_path / "ui_state",
        audit_log_path=tmp_path / "audit" / "audit.log",
        mlruns_dir=tmp_path / "mlruns",
        use_fixtures=use_fixtures,
    )
    return TestClient(create_app(cfg)), cfg


@pytest.mark.parametrize("filename,endpoint,role", ADAPTER_ENDPOINT_CASES)
def test_missing_empty_and_corrupt_artifact_yields_unavailable_not_500(
    tmp_path: Path, filename: str, endpoint: str, role: str
) -> None:
    tc, cfg = _bare_client(tmp_path, use_fixtures=False)

    # 1. Missing completely -> unavailable
    res_missing = tc.get(endpoint, headers={"X-FinShield-Role": role})
    assert res_missing.status_code == 200
    body_m = res_missing.json()
    assert body_m["data"] is None
    assert body_m["meta"]["source"] == "unavailable"
    assert body_m["meta"]["notes"]

    # 2. Empty (0 bytes) in experiments_dir -> unavailable
    target = cfg.experiments_dir / filename
    target.write_text("", encoding="utf-8")
    res_empty = tc.get(endpoint, headers={"X-FinShield-Role": role})
    assert res_empty.status_code == 200
    assert res_empty.json()["meta"]["source"] == "unavailable"

    # 3. Corrupt JSON -> unavailable (even when fixtures are enabled, corrupt real file does not silently mask)
    target.write_text("{broken json", encoding="utf-8")
    tc_with_fix = TestClient(
        create_app(
            ApiSettings(
                experiments_dir=cfg.experiments_dir,
                mock_dir=cfg.mock_dir,
                ui_state_dir=cfg.ui_state_dir,
                audit_log_path=cfg.audit_log_path,
                mlruns_dir=cfg.mlruns_dir,
                use_fixtures=True,
            )
        )
    )
    res_corrupt = tc_with_fix.get(endpoint, headers={"X-FinShield-Role": role})
    assert res_corrupt.status_code == 200
    assert res_corrupt.json()["data"] is None
    assert res_corrupt.json()["meta"]["source"] == "unavailable"


def test_audit_log_missing_empty_corrupt(tmp_path: Path) -> None:
    tc, cfg = _bare_client(tmp_path, use_fixtures=False)
    assert tc.get("/api/audit", headers={"X-FinShield-Role": "security"}).json()["meta"]["source"] == "unavailable"

    cfg.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.audit_log_path.write_text("", encoding="utf-8")
    assert tc.get("/api/audit", headers={"X-FinShield-Role": "security"}).json()["meta"]["source"] == "unavailable"

    cfg.audit_log_path.write_text("not-json-line\n", encoding="utf-8")
    assert tc.get("/api/audit", headers={"X-FinShield-Role": "security"}).json()["meta"]["source"] == "unavailable"


def test_mtime_cache_refreshes_on_artifact_update_and_strips_forbidden_extra_fields(tmp_path: Path) -> None:
    tc, cfg = _bare_client(tmp_path, use_fixtures=True)
    inv_file = cfg.experiments_dir / "investigation_alerts.json"
    first_payload = {
        "is_mock": False,
        "alerts": [
            {
                "alert_id": "alert-live-001",
                "bank_id": "bank_A",
                "sender_token": "tok_live_111",
                "fused_score": 0.91,
                "local_score": 0.85,
                "global_score": 0.77,
                "graph_score": None,
                "threshold": None,
                "src_account": "RAW_ACCT_99999999",
                "evil_injected_field": "SHOULD_NEVER_APPEAR",
            }
        ],
    }
    inv_file.write_text(json.dumps(first_payload), encoding="utf-8")

    r1 = tc.get("/api/alerts/alert-live-001", headers={"X-FinShield-Role": "bank_a"})
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["meta"]["source"] == "live"
    text1 = json.dumps(body1)
    assert "RAW_ACCT_99999999" not in text1
    assert "SHOULD_NEVER_APPEAR" not in text1
    assert "evil_injected_field" not in text1
    # Nullable missing scores stay null, never defaulted to 0
    assert body1["data"]["summary"]["graph_score"] is None
    assert body1["data"]["summary"]["threshold"] is None
    assert body1["data"]["hint"] is None

    # Update artifact on disk with bumped mtime & size -> picks up live change immediately
    second_payload = {
        "is_mock": False,
        "alerts": [
            {
                "alert_id": "alert-live-002",
                "bank_id": "bank_A",
                "sender_token": "tok_live_222",
                "fused_score": 0.82,
            }
        ],
    }
    inv_file.write_text(json.dumps(second_payload), encoding="utf-8")
    stat = inv_file.stat()
    os.utime(inv_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))

    r2 = tc.get("/api/alerts", headers={"X-FinShield-Role": "bank_a"})
    assert r2.status_code == 200
    assert [a["id"] for a in r2.json()["data"]["items"]] == ["alert-live-002"]


def test_sample_world_includes_nulls_long_values_and_no_hint_alert(client) -> None:
    alerts = client.get("/api/alerts?page_size=100", headers={"X-FinShield-Role": "bank_b"}).json()["data"]["items"]
    assert any(a["id"] == "alert-smpl-002" for a in alerts)
    detail_no_hint = client.get("/api/alerts/alert-smpl-002", headers={"X-FinShield-Role": "bank_b"}).json()["data"]
    assert detail_no_hint["hint"] is None
    assert detail_no_hint["summary"]["cross_bank"] == "none"
    assert detail_no_hint["summary"]["graph_score"] is None

    alerts_a = client.get("/api/alerts?page_size=100", headers={"X-FinShield-Role": "bank_a"}).json()["data"]["items"]
    assert any(a["id"] == "alert-smpl-005" for a in alerts_a)
    detail_long = client.get("/api/alerts/alert-smpl-005", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
    assert len(detail_long["summary"]["payment_format"]) > 50
