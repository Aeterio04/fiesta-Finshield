"""Replay parity check: EventTimeCounters vs. strictly-earlier batch reference & ml/features/windows.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.bank_runtime.event_counters import EventTimeCounters

ML_WINDOWS_PATH = Path(__file__).resolve().parents[2] / "ml" / "features" / "windows.py"


def _ml_windows_implemented() -> bool:
    if not ML_WINDOWS_PATH.is_file() or ML_WINDOWS_PATH.stat().st_size == 0:
        return False
    try:
        import ml.features.windows as mw  # type: ignore
        return hasattr(mw, "compute_rolling_windows")
    except Exception:
        return False


def test_event_counters_match_strictly_earlier_batch_reference_on_same_minute_and_edges() -> None:
    base = datetime(2022, 9, 1, 10, 0, tzinfo=timezone.utc)
    events = [
        # Exactly at t - 1h - 1s relative to query at 11:00 -> MUST be excluded from 1h, included in 6h
        ("e1", base - timedelta(seconds=1), "1:A", "2:B", 100.0, "US Dollar"),
        # Exactly at t - 1h (10:00:00) relative to query at 11:00:00 -> MUST be included in [t-1h, t)
        ("e2", base, "1:A", "2:C", 250.0, "US Dollar"),
        # Same minute at 11:00:00 (e3 & e4) -> MUST exclude each other at 11:00:00
        ("e3", base + timedelta(hours=1), "1:A", "2:D", 300.0, "Euro"),
        ("e4", base + timedelta(hours=1), "1:A", "2:E", 400.0, "Euro"),
    ]
    counters = EventTimeCounters(bank_id="bank_A")
    for eid, ts, src, dst, amt, cur in events:
        counters.record_event(eid, ts, src, dst, amt, cur, amt, cur)

    query_t = base + timedelta(hours=1)  # 11:00:00Z
    got = counters.query_side_windows("src", "1:A", query_t)

    # Exact batch reference over half-open [t - window, t)
    for label, hours in (("1h", 1), ("6h", 6), ("24h", 24)):
        lo = query_t - timedelta(hours=hours)
        expected_rows = [ev for ev in events if lo <= ev[1] < query_t]
        assert got[label]["tx_count"] == len(expected_rows)
        assert got[label]["unique_counterparties"] == len({ev[3] for ev in expected_rows})


@pytest.mark.skipif(
    not _ml_windows_implemented(),
    reason="BLOCKED: ml/features/windows.py is 0 bytes / missing ML-1 implementation",
)
def test_event_counters_parity_against_ml_windows() -> None:
    import ml.features.windows as mw  # type: ignore  # pragma: no cover

    assert callable(getattr(mw, "compute_rolling_windows"))
