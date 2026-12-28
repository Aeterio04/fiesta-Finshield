"""Test 5: Triage state transitions, validation guards, metadata audit, and concurrent writes."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor

from backend.api.main import create_app


def test_triage_lifecycle_and_validation_guards(client, api_settings_coherent) -> None:
    headers = {"X-FinShield-Role": "bank_a"}

    # Transition through multiple states cleanly
    for st in ("in_review", "escalated", "false_positive", "new"):
        r = client.patch(
            "/api/alerts/alert-smpl-001/triage",
            headers=headers,
            json={"status": st, "note": f"Moved to {st} for tok smpl_acct_01"},
        )
        assert r.status_code == 200
        assert r.json()["data"]["triage_status"] == st

    # Verify atomic persistence & audit metadata without note text
    persisted = json.loads(api_settings_coherent.triage_path.read_text(encoding="utf-8"))
    assert persisted["alert-smpl-001"]["status"] == "new"
    assert len(persisted["alert-smpl-001"]["history"]) == 4

    audit_lines = api_settings_coherent.audit_log_path.read_text(encoding="utf-8")
    assert "TRIAGE_STATUS_CHANGED" in audit_lines
    assert "Moved to in_review" not in audit_lines

    # Reject >= 8 consecutive digits (account-number leak guard)
    r_digits = client.patch(
        "/api/alerts/alert-smpl-001/triage",
        headers=headers,
        json={"status": "escalated", "note": "Check raw account 12345678 ASAP"},
    )
    assert r_digits.status_code == 422
    assert "account" in r_digits.json()["error"]["hint"].lower()

    # Reject > 500 char note
    r_long = client.patch(
        "/api/alerts/alert-smpl-001/triage",
        headers=headers,
        json={"status": "escalated", "note": "x" * 501},
    )
    assert r_long.status_code == 422


def test_triage_concurrent_writes_stay_consistent(api_settings_coherent) -> None:
    app = create_app(api_settings_coherent)
    from fastapi.testclient import TestClient

    tc = TestClient(app)
    statuses = ["in_review", "escalated", "false_positive", "new"] * 5

    def _patch(idx: int) -> int:
        res = tc.patch(
            "/api/alerts/alert-smpl-001/triage",
            headers={"X-FinShield-Role": "bank_a"},
            json={"status": statuses[idx], "note": f"Thread step {idx}"},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(_patch, range(len(statuses))))

    assert all(c == 200 for c in codes)
    persisted = json.loads(api_settings_coherent.triage_path.read_text(encoding="utf-8"))
    assert len(persisted["alert-smpl-001"]["history"]) == len(statuses)
