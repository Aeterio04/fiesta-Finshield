"""Test 6: SSE ordering, Last-Event-ID reconnect, 409 conflict, ?role= scoping, and fallback."""

from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient

from backend.api.demo_runner import DemoRunner
from backend.api.main import create_app


def _parse_sse_events(body: str) -> list[tuple[int, dict]]:
    parsed: list[tuple[int, dict]] = []
    blocks = [b.strip() for b in body.split("\n\n") if b.strip()]
    for blk in blocks:
        if blk.startswith(":"):
            continue
        ev_id = None
        data_json = None
        for line in blk.splitlines():
            if line.startswith("id: "):
                ev_id = int(line[4:].strip())
            elif line.startswith("data: "):
                data_json = json.loads(line[6:])
        if ev_id is not None and data_json is not None:
            parsed.append((ev_id, data_json))
    return parsed


def test_demo_run_live_sse_ordering_reconnect_and_bank_scoping(client) -> None:
    start = client.post("/api/demo/runs", headers={"X-FinShield-Role": "consortium"})
    assert start.status_code == 202
    run_id = start.json()["data"]["run_id"]

    # Stream full SSE as consortium
    sse_full = client.get(f"/api/demo/runs/{run_id}/events?role=consortium")
    assert sse_full.status_code == 200
    events_full = _parse_sse_events(sse_full.text)
    seqs = [eid for eid, _ in events_full]
    assert seqs == sorted(seqs)
    assert len(seqs) >= 5
    stages = {ev["stage"] for _, ev in events_full}
    assert {"local_score", "gate1", "gate2", "fedavg", "promotion_gate", "deploy"} <= stages

    # Missing ?role and header on SSE returns 401
    assert client.get(f"/api/demo/runs/{run_id}/events").status_code == 401

    # Reconnect with Last-Event-ID returns strictly later events
    cutoff = seqs[2]
    sse_resume = client.get(
        f"/api/demo/runs/{run_id}/events?role=consortium",
        headers={"Last-Event-ID": str(cutoff)},
    )
    resumed = _parse_sse_events(sse_resume.text)
    assert all(eid > cutoff for eid, _ in resumed)
    assert len(resumed) == len(events_full) - 3

    # Bank role receives ONLY its own lane + bank-neutral global events (never bank_B..D)
    sse_bank_a = client.get(f"/api/demo/runs/{run_id}/events?role=bank_a")
    bank_a_events = [ev for _, ev in _parse_sse_events(sse_bank_a.text)]
    assert all(ev["bank"] in (None, "bank_A") for ev in bank_a_events)
    assert any(ev["bank"] == "bank_A" for ev in bank_a_events)

    # Audit log for the same run_id matches final DemoEvent audit_seq and respects bank RBAC
    aud_cons = client.get(f"/api/audit?run_id={run_id}&page_size=200", headers={"X-FinShield-Role": "consortium"})
    assert aud_cons.status_code == 200
    aud_items = aud_cons.json()["data"]["items"]
    aud_seqs = {item["seq"] for item in aud_items}
    event_aud_seqs = {ev["audit_seq"] for _, ev in events_full if ev.get("audit_seq") is not None}
    assert event_aud_seqs <= aud_seqs

    aud_bank_a = client.get(f"/api/audit?run_id={run_id}&page_size=200", headers={"X-FinShield-Role": "bank_a"})
    assert aud_bank_a.status_code == 200
    assert all(item["bank"] == "bank_A" for item in aud_bank_a.json()["data"]["items"])


def test_demo_run_conflict_409_and_error_end_event(api_settings_coherent) -> None:
    gate = threading.Event()

    def _slow_trigger(**kwargs):
        del kwargs
        gate.wait(timeout=2.0)
        raise RuntimeError("Injected trigger failure")

    runner = DemoRunner(
        mlruns_dir=api_settings_coherent.mlruns_dir,
        timeout_seconds=5.0,
        trigger_fn=_slow_trigger,
    )
    tc = TestClient(create_app(api_settings_coherent, demo_runner=runner))

    first = tc.post("/api/demo/runs", headers={"X-FinShield-Role": "consortium"})
    assert first.status_code == 202
    run_id = first.json()["data"]["run_id"]

    # Concurrent start returns 409 with active run_id
    conflict = tc.post("/api/demo/runs", headers={"X-FinShield-Role": "consortium"})
    assert conflict.status_code == 409
    assert run_id in conflict.json()["error"]["message"]

    gate.set()
    time.sleep(0.1)
    sse_err = tc.get(f"/api/demo/runs/{run_id}/events?role=consortium")
    events = [ev for _, ev in _parse_sse_events(sse_err.text)]
    assert events[-1]["status"] == "failed"


def test_demo_run_fallback_replay_marked_mock(api_settings_coherent) -> None:
    import backend.api.demo_runner as dr

    original = dr.run_demo_cycle
    try:
        dr.run_demo_cycle = None  # type: ignore[assignment]
        runner = DemoRunner(mlruns_dir=api_settings_coherent.mlruns_dir)
    finally:
        dr.run_demo_cycle = original  # type: ignore[assignment]

    tc = TestClient(create_app(api_settings_coherent, demo_runner=runner))
    start = tc.post("/api/demo/runs", headers={"X-FinShield-Role": "consortium"})
    assert start.status_code == 202
    run_id = start.json()["data"]["run_id"]
    sse = tc.get(f"/api/demo/runs/{run_id}/events?role=consortium")
    events = [ev for _, ev in _parse_sse_events(sse.text)]
    assert len(events) >= 5
    assert all(ev["source"] == "mock" for ev in events)
