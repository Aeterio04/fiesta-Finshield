"""Tests 2 & 3: Cross-bank leakage crawl and central-role zero-alert-detail guarantee."""

from __future__ import annotations

import json
from typing import Any

from backend.api.fixtures.sample_world import get_sample_world

FORBIDDEN_RAW_KEYS = {
    "src_account",
    "dst_account",
    "account_number",
    "account",
    "entity_id",
    "entity_name",
    "from_bank",
    "to_bank",
    "is_laundering",
}


def _collect_keys(obj: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k).lower())
            keys.update(_collect_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_keys(item))
    return keys


def test_bank_roles_never_leak_other_banks_alerts_tokens_or_edges(client) -> None:
    world = get_sample_world()
    bank_role_map = {"bank_a": "bank_A", "bank_b": "bank_B", "bank_c": "bank_C", "bank_d": "bank_D"}

    for role, bank_id in bank_role_map.items():
        other_alert_ids = {a["alert_id"] for a in world["alerts"] if a["bank_id"] != bank_id}
        private_other_tokens = {
            t["token"]
            for t in world["tokens"]
            if bank_id not in t["submitted_by"]
        }

        alerts_resp = client.get("/api/alerts?page_size=100", headers={"X-FinShield-Role": role}).json()
        assert alerts_resp["data"]["counts_only"] is False
        assert alerts_resp["data"]["counts"]["total"] == 15
        assert set(alerts_resp["data"]["counts"]["by_bank"].keys()) == {bank_id}

        own_alert_id = alerts_resp["data"]["items"][0]["id"]
        responses_to_crawl = [
            client.get("/api/overview", headers={"X-FinShield-Role": role}).json(),
            alerts_resp,
            client.get(f"/api/alerts/{own_alert_id}", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/network?limit=300", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/network/patterns", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/models/lifecycle", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/models/training", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/privacy/firewall", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/audit?page_size=200", headers={"X-FinShield-Role": role}).json(),
            client.get("/api/quarantine?page_size=200", headers={"X-FinShield-Role": role}).json(),
        ]

        for payload in responses_to_crawl:
            raw_text = json.dumps(payload)
            assert not (_collect_keys(payload) & FORBIDDEN_RAW_KEYS)
            for aid in other_alert_ids:
                assert aid not in raw_text, f"Role {role} saw another bank's alert {aid}"
            for tok in private_other_tokens:
                assert tok not in raw_text, f"Role {role} saw private token {tok} submitted by another bank"


def test_bank_b_cannot_see_bank_a_tokens_in_repo_mock_artifacts(repo_mock_client) -> None:
    net_b = repo_mock_client.get("/api/network", headers={"X-FinShield-Role": "bank_b"}).json()
    assert net_b["data"]["total_nodes"] == 0
    assert net_b["data"]["total_edges"] == 0
    alerts_b = repo_mock_client.get("/api/alerts", headers={"X-FinShield-Role": "bank_b"}).json()
    assert alerts_b["data"]["counts"]["total"] == 0
    assert alerts_b["data"]["items"] == []


def test_central_roles_receive_no_alert_details_and_no_raw_identifiers(client) -> None:
    world = get_sample_world()
    all_alert_ids = {a["alert_id"] for a in world["alerts"]}

    for role in ("consortium", "security", "evaluator"):
        alerts_resp = client.get("/api/alerts?page_size=100", headers={"X-FinShield-Role": role}).json()
        assert alerts_resp["data"]["counts_only"] is True
        assert alerts_resp["data"]["items"] == []
        assert alerts_resp["data"]["counts"]["total"] == 60

        text = json.dumps(alerts_resp)
        for aid in all_alert_ids:
            assert aid not in text

        # Direct detail access forbidden (403)
        assert client.get(f"/api/alerts/{next(iter(all_alert_ids))}", headers={"X-FinShield-Role": role}).status_code == 403

    # Evaluator sees patterns with tokens redacted
    pat_eval = client.get("/api/network/patterns", headers={"X-FinShield-Role": "evaluator"}).json()
    assert pat_eval["data"]["tokens_redacted"] is True
    for pat in pat_eval["data"]["items"]:
        assert pat["tokens"] == []
