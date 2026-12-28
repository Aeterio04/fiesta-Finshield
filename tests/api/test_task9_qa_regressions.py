"""Task 9 QA regression tests: edge values, security probes, cross-page count parity, and demo SPA deep-link fallback."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.adapters.common import opt_float
from backend.api.main import create_app
from backend.api.settings import ApiSettings


def _make_client(tmp_path: Path, *, mode: str = "dev", use_fixtures: bool = True, dist_dir: Path | None = None) -> TestClient:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    app = create_app(
        settings=ApiSettings(
            mode=mode,  # type: ignore[arg-type]
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=tmp_path / "audit.log",
            frontend_dist_dir=dist_dir or (tmp_path / "dist"),
            use_fixtures=use_fixtures,
        )
    )
    return TestClient(app)


def test_opt_float_and_adapter_handle_nan_infinity_and_unknown_enums(tmp_path: Path) -> None:
    assert opt_float(float("nan")) is None
    assert opt_float(float("inf")) is None
    assert opt_float("-inf") is None
    assert opt_float("0.812") == 0.812

    (tmp_path / "exp").mkdir(parents=True, exist_ok=True)
    (tmp_path / "exp" / "investigation_alerts.json").write_text(
        json.dumps(
            {
                "is_mock": False,
                "alerts": [
                    {
                        "alert_id": "alert-edge-1",
                        "bank_id": "bank_A",
                        "sender_token": "tok_edge_1",
                        "fused_score": "NaN",
                        "local_score": 0.42,
                        "global_score": "Infinity",
                        "graph_score": None,
                        "risk_band": "unclassified_band",
                        "cross_bank": "future_state",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with _make_client(tmp_path, use_fixtures=True) as client:
        res = client.get("/api/alerts", headers={"X-FinShield-Role": "bank_a"})
        assert res.status_code == 200
        item = res.json()["data"]["items"][0]
        assert item["fused_score"] is None
        assert item["global_score"] is None
        assert item["local_score"] == 0.42
        assert item["risk_band"] == "low"
        assert item["cross_bank"] == "none"


def test_security_probes_path_traversal_odd_roles_and_oversized_queries(tmp_path: Path) -> None:
    with _make_client(tmp_path, use_fixtures=True) as client:
        for bad_role in ("", "admin", "bank_z", "../../root"):
            r = client.get("/api/overview", headers={"X-FinShield-Role": bad_role})
            assert r.status_code == 401
            assert set(r.json()["error"].keys()) == {"code", "message", "hint"}
            assert "traceback" not in r.text.lower()
            assert "d:\\" not in r.text.lower()

        # Path traversal in alert ID cannot escape or disclose stack traces
        trav = client.get("/api/alerts/..%2F..%2Fetc%2Fpasswd", headers={"X-FinShield-Role": "bank_a"})
        assert trav.status_code in (400, 404)
        assert "etc/passwd" not in trav.text.lower() or trav.status_code == 404
        assert "traceback" not in trav.text.lower()

        # Oversized query parameter rejected with typed 422
        big_q = "x" * 200
        over = client.get(f"/api/alerts?q={big_q}", headers={"X-FinShield-Role": "bank_a"})
        assert over.status_code == 422
        assert over.json()["error"]["code"] == "VALIDATION_ERROR"


def test_overview_and_alerts_counts_remain_consistent_after_triage(tmp_path: Path) -> None:
    with _make_client(tmp_path, use_fixtures=True) as client:
        ov1 = client.get("/api/overview", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
        al1 = client.get("/api/alerts", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
        assert ov1["alert_counts"]["total_open"] == al1["counts"]["by_view"]["all_open"]
        assert ov1["alert_counts"]["by_band"]["high"] == al1["counts"]["by_view"]["high_risk"]

        # Move first high-risk alert to false_positive and re-verify exact parity
        high_id = next(i["id"] for i in al1["items"] if i["risk_band"] == "high")
        patch = client.patch(
            f"/api/alerts/{high_id}/triage",
            headers={"X-FinShield-Role": "bank_a"},
            json={"status": "false_positive"},
        )
        assert patch.status_code == 200

        ov2 = client.get("/api/overview", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
        al2 = client.get("/api/alerts", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
        assert ov2["alert_counts"]["total_open"] == al1["counts"]["by_view"]["all_open"] - 1
        assert ov2["alert_counts"]["total_open"] == al2["counts"]["by_view"]["all_open"]
        assert ov2["alert_counts"]["by_band"]["high"] == al2["counts"]["by_view"]["high_risk"]


def test_demo_mode_spa_deep_link_fallback_serves_index_not_404(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>SPA OK</body></html>", encoding="utf-8")

    with _make_client(tmp_path, mode="demo", dist_dir=dist_dir) as client:
        for route in ("/alerts/alert-smpl-001", "/models?tab=training", "/privacy?tab=audit", "/live"):
            res = client.get(route)
            assert res.status_code == 200
            assert "SPA OK" in res.text

        api_miss = client.get("/api/does-not-exist", headers={"X-FinShield-Role": "consortium"})
        assert api_miss.status_code == 404
