"""Tests for Task 7 backend API extensions (firewall gate counts, audit filters, scaling, and stripping)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.main import create_app
from backend.api.settings import ApiSettings


def _make_client(tmp_path: Path, *, use_fixtures: bool = True) -> TestClient:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    app = create_app(
        settings=ApiSettings(
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=tmp_path / "audit.log",
            use_fixtures=use_fixtures,
        )
    )
    return TestClient(app)


def test_audit_filters_and_bank_isolation_prevent_cross_bank_peek(tmp_path: Path) -> None:
    with _make_client(tmp_path, use_fixtures=True) as client:
        # Security sees Gate 1 & Gate 2 passed/blocked counts + bank filters
        fw = client.get("/api/privacy/firewall", headers={"X-FinShield-Role": "security"})
        assert fw.status_code == 200
        fw_data = fw.json()["data"]
        assert fw_data["gate1_passed"] > 0
        assert fw_data["gate1_blocked"] > 0
        assert fw_data["gate2_passed"] > 0
        assert fw_data["gate2_blocked"] > 0

        # Filtering by gate=1&outcome=blocked as security returns only Gate 1 blocked items
        aud_g1 = client.get("/api/audit?gate=1&outcome=blocked", headers={"X-FinShield-Role": "security"})
        assert aud_g1.status_code == 200
        items_g1 = aud_g1.json()["data"]["items"]
        assert len(items_g1) > 0
        assert all(i["gate"] == "1" and i["outcome"] == "blocked" for i in items_g1)

        # Bank A passing ?bank=bank_B must STILL receive 0 items (never leaks bank_B)
        aud_a_peek = client.get("/api/audit?bank=bank_B", headers={"X-FinShield-Role": "bank_a"})
        assert aud_a_peek.status_code == 200
        assert aud_a_peek.json()["data"]["total_items"] == 0
        assert aud_a_peek.json()["data"]["items"] == []

        # Bank A without bank param only receives bank_A rows
        aud_a = client.get("/api/audit", headers={"X-FinShield-Role": "bank_a"})
        assert aud_a.status_code == 200
        assert all(i["bank"] == "bank_A" for i in aud_a.json()["data"]["items"])


def test_audit_strips_forbidden_payload_fields_and_handles_zero_and_10000_events(tmp_path: Path) -> None:
    for d in ("exp", "mock", "ui"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    log_path = tmp_path / "audit.log"

    # 1. Zero events
    log_path.write_text("", encoding="utf-8")
    app = create_app(
        settings=ApiSettings(
            experiments_dir=tmp_path / "exp",
            mock_dir=tmp_path / "mock",
            ui_state_dir=tmp_path / "ui",
            audit_log_path=log_path,
            use_fixtures=False,
        )
    )
    with TestClient(app) as client:
        r0 = client.get("/api/audit", headers={"X-FinShield-Role": "security"})
        assert r0.status_code == 200
        assert r0.json()["meta"]["source"] == "unavailable"
        assert r0.json()["data"] is None

    # 2. Extra forbidden payload fields injected into audit log never appear in API output
    #    plus 10,000 events paginate and filter fast
    lines = []
    for seq in range(1, 10_001):
        lines.append(
            json.dumps(
                {
                    "seq": seq,
                    "at": "2022-09-08T00:00:00+00:00",
                    "bank": "bank_A" if seq % 2 == 1 else "bank_B",
                    "message_type": "M4",
                    "gate": "1" if seq % 5 == 0 else "2",
                    "outcome": "blocked" if seq % 10 == 0 else "passed",
                    "reason_code": "FORBIDDEN_FIELD" if seq % 10 == 0 else "M4_ACCEPTED",
                    "reason_text": "<script>alert(1)</script>" if seq == 10000 else "ok",
                    "signature": "valid",
                    "bytes": 512,
                    "secret_payload_leak": "RAW_ACCT_99999999",
                }
            )
        )
    log_path.write_text("\n".join(lines), encoding="utf-8")

    with TestClient(app) as client:
        r10k = client.get("/api/audit?page=1&page_size=50", headers={"X-FinShield-Role": "security"})
        assert r10k.status_code == 200
        body = r10k.json()["data"]
        assert body["total_items"] == 10_000
        assert body["items"][0]["seq"] == 10_000
        raw_text = json.dumps(r10k.json())
        assert "secret_payload_leak" not in raw_text
        assert "RAW_ACCT_99999999" not in raw_text

        r_seq = client.get("/api/audit?seq_min=9990&seq_max=10000&outcome=blocked", headers={"X-FinShield-Role": "security"})
        assert r_seq.status_code == 200
        assert r_seq.json()["data"]["total_items"] == 2

        # Zero matching events returns 200 with total_items == 0
        r_none = client.get("/api/audit?reason=DOES_NOT_EXIST", headers={"X-FinShield-Role": "security"})
        assert r_none.status_code == 200
        assert r_none.json()["data"]["total_items"] == 0


def test_triage_audit_log_preserves_sample_security_events_in_fixture_mode(tmp_path: Path) -> None:
    with _make_client(tmp_path, use_fixtures=True) as client:
        # Triage writes UI_TRIAGE into audit.log while use_fixtures=True
        patch_res = client.patch(
            "/api/alerts/alert-smpl-001/triage",
            headers={"X-FinShield-Role": "bank_a"},
            json={"status": "in_review"},
        )
        assert patch_res.status_code == 200

        fw = client.get("/api/privacy/firewall", headers={"X-FinShield-Role": "security"})
        assert fw.status_code == 200
        assert fw.json()["meta"]["source"] == "mixed"
        assert fw.json()["data"]["gate1_blocked"] > 0
        assert fw.json()["data"]["gate2_blocked"] > 0

        aud = client.get("/api/audit?gate=1&outcome=blocked", headers={"X-FinShield-Role": "security"})
        assert aud.status_code == 200
        assert aud.json()["data"]["total_items"] > 0
