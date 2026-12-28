"""Test 1: Role x Endpoint matrix asserting exact status codes and allow-list schemas."""

from __future__ import annotations

import pytest

from backend.api.deps import ALL_API_ROLES

READ_MATRIX: list[tuple[str, dict[str, int]]] = [
    ("/api/health", {r: 200 for r in ALL_API_ROLES}),
    ("/api/meta", {r: 200 for r in ALL_API_ROLES}),
    ("/api/overview", {r: 200 for r in ALL_API_ROLES}),
    ("/api/alerts", {r: 200 for r in ALL_API_ROLES}),
    (
        "/api/alerts/alert-smpl-001",
        {"bank_a": 200, "bank_b": 404, "bank_c": 404, "bank_d": 404, "consortium": 403, "security": 403, "evaluator": 403},
    ),
    (
        "/api/network",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 403},
    ),
    (
        "/api/network/patterns",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    (
        "/api/network/evaluation",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    ("/api/models/lifecycle", {r: 200 for r in ALL_API_ROLES}),
    (
        "/api/models/training",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    (
        "/api/experiments/e1",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    (
        "/api/experiments/e2",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    ("/api/experiments/e3", {r: 200 for r in ALL_API_ROLES}),
    (
        "/api/experiments/e4",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    ("/api/experiments/e5", {r: 200 for r in ALL_API_ROLES}),
    (
        "/api/experiments/e7",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    (
        "/api/experiments/e8",
        {"bank_a": 200, "bank_b": 200, "bank_c": 200, "bank_d": 200, "consortium": 200, "security": 403, "evaluator": 200},
    ),
    ("/api/privacy", {r: 200 for r in ALL_API_ROLES}),
    ("/api/privacy/firewall", {r: 200 for r in ALL_API_ROLES}),
    ("/api/audit", {r: 200 for r in ALL_API_ROLES}),
    ("/api/quarantine", {r: 200 for r in ALL_API_ROLES}),
]


@pytest.mark.parametrize("path,expected_by_role", READ_MATRIX)
def test_endpoint_role_matrix(client, path: str, expected_by_role: dict[str, int]) -> None:
    # Missing role -> 401
    r_missing = client.get(path)
    assert r_missing.status_code == 401
    err = r_missing.json()["error"]
    assert set(err.keys()) == {"code", "message", "hint"}

    # Unknown role -> 401
    r_bad = client.get(path, headers={"X-FinShield-Role": "attacker"})
    assert r_bad.status_code == 401

    for role, expected_status in expected_by_role.items():
        resp = client.get(path, headers={"X-FinShield-Role": role})
        assert resp.status_code == expected_status, f"{path} for role={role} returned {resp.status_code}: {resp.text}"
        body = resp.json()
        if expected_status == 200:
            assert set(body.keys()) == {"data", "meta"}
            assert body["meta"]["source"] in ("live", "mock", "mixed", "unavailable")
        else:
            assert set(body.keys()) == {"error"}
            assert set(body["error"].keys()) == {"code", "message", "hint"}


def test_triage_and_demo_role_matrix(client) -> None:
    for role in ALL_API_ROLES:
        patch_resp = client.patch(
            "/api/alerts/alert-smpl-001/triage",
            headers={"X-FinShield-Role": role},
            json={"status": "in_review"},
        )
        if role == "bank_a":
            assert patch_resp.status_code == 200
        elif role in ("bank_b", "bank_c", "bank_d"):
            assert patch_resp.status_code == 404
        else:
            assert patch_resp.status_code == 403

        demo_resp = client.post("/api/demo/runs", headers={"X-FinShield-Role": role})
        if role == "consortium":
            assert demo_resp.status_code == 202
        else:
            assert demo_resp.status_code == 403


def test_openapi_and_docs_available(client) -> None:
    docs = client.get("/docs")
    assert docs.status_code == 200
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    for expected in (
        "/api/health",
        "/api/meta",
        "/api/overview",
        "/api/alerts",
        "/api/alerts/{alert_id}",
        "/api/alerts/{alert_id}/triage",
        "/api/network",
        "/api/network/patterns",
        "/api/network/evaluation",
        "/api/models/lifecycle",
        "/api/models/training",
        "/api/experiments/{exp_id}",
        "/api/privacy",
        "/api/privacy/firewall",
        "/api/audit",
        "/api/quarantine",
        "/api/demo/runs",
        "/api/demo/runs/{run_id}",
        "/api/demo/runs/{run_id}/events",
    ):
        assert expected in paths
    assert client.get("/api/experiments/unknown", headers={"X-FinShield-Role": "consortium"}).status_code == 404
