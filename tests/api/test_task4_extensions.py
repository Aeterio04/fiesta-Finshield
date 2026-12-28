"""Tests for Task 4 backend API extensions (overview participants, alert filters/sorts, related alerts)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_overview_consortium_table_redacts_other_banks_and_provides_bank_band_matrix(client: TestClient) -> None:
    ov_bank_a = client.get("/api/overview", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
    participants = {p["bank_id"]: p for p in ov_bank_a["participants"]}
    assert set(participants.keys()) == {"bank_A", "bank_B", "bank_C", "bank_D"}
    assert participants["bank_A"]["is_own_bank"] is True
    assert participants["bank_A"]["transaction_count"] is not None
    for other in ("bank_B", "bank_C", "bank_D"):
        assert participants[other]["is_own_bank"] is False
        assert participants[other]["transaction_count"] is None
        assert participants[other]["entity_count"] is None
        assert participants[other]["prevalence_val"] is None
        assert participants[other]["active_model_version"] is not None

    ov_cons = client.get("/api/overview", headers={"X-FinShield-Role": "consortium"}).json()["data"]
    matrix = ov_cons["alert_counts"]["by_bank_and_band"]
    assert set(matrix.keys()) == {"bank_A", "bank_B", "bank_C", "bank_D"}
    assert sum(sum(v.values()) for v in matrix.values()) == 60


def test_alerts_views_cross_bank_filter_priority_sort_and_related_alerts(client: TestClient) -> None:
    r_all = client.get("/api/alerts?view=all_open&page_size=50", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
    assert r_all["counts"]["by_view"]["all_open"] == 15
    assert r_all["counts"]["by_view"]["high_risk"] >= 1
    assert r_all["counts"]["by_view"]["cross_bank"] >= 1

    # Default priority sort puts high risk alerts first
    bands = [a["risk_band"] for a in r_all["items"]]
    rank = {"high": 3, "medium": 2, "low": 1}
    assert all(rank[bands[i]] >= rank[bands[i + 1]] for i in range(len(bands) - 1))

    # cross_bank filter
    r_cb = client.get("/api/alerts?cross_bank=released", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
    assert len(r_cb["items"]) >= 1
    assert all(a["cross_bank"] == "released" for a in r_cb["items"])

    # AlertDetail includes same-bank related alerts and computed typical scores
    detail = client.get("/api/alerts/alert-smpl-001", headers={"X-FinShield-Role": "bank_a"}).json()["data"]
    assert detail["typical_scores"] is not None
    assert detail["typical_scores"]["local_score"] is not None
    for rel in detail["related_alerts"]:
        assert rel["id"] != "alert-smpl-001"
