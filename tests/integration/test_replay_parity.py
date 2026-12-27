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
        return callable(getattr(mw, "compute_rolling_and_flow_features", None))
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
    reason="BLOCKED: ml/features/windows.py missing compute_rolling_and_flow_features",
)
def test_event_counters_parity_against_ml_windows() -> None:
    import polars as pl
    from ml.features.windows import compute_rolling_and_flow_features  # type: ignore

    # Minute-resolution synthetic stream covering:
    # - 1h, 6h, 24h window boundaries (e.g. t - 1h and t - 6h1m, t - 24h1m)
    # - repeated counterparties (unique_counterparties vs tx_count)
    # - same-minute events (must exclude each other under strict t' < t)
    # - both src and dst sides with single currency ("US Dollar") so volume units match 1:1
    t0 = datetime(2022, 9, 1, 0, 0, tzinfo=timezone.utc)
    rows = [
        ("p1", t0, "1:A", "2:B", 10.0, 10.0),
        ("p2", t0 + timedelta(hours=18), "1:A", "2:B", 20.0, 20.0),
        ("p3", t0 + timedelta(hours=23), "1:A", "2:C", 30.0, 30.0),
        ("p4", t0 + timedelta(hours=24), "1:A", "2:D", 40.0, 40.0),
        ("p5", t0 + timedelta(hours=24), "1:A", "2:B", 50.0, 50.0),
        ("p6", t0 + timedelta(hours=24, minutes=30), "2:B", "1:A", 60.0, 60.0),
        ("p7", t0 + timedelta(hours=25), "1:A", "2:B", 70.0, 70.0),
    ]

    df = pl.DataFrame(
        {
            "timestamp_utc": [r[1] for r in rows],
            "src_entity_key": [r[2] for r in rows],
            "dst_entity_key": [r[3] for r in rows],
            "_paid_vol_unit": [r[4] for r in rows],
            "_recv_vol_unit": [r[5] for r in rows],
        }
    )
    ml_out = compute_rolling_and_flow_features(df)

    counters = EventTimeCounters(bank_id="bank_A_parity")
    for eid, ts, src, dst, paid, recv in rows:
        counters.record_event(eid, ts, src, dst, paid, "US Dollar", recv, "US Dollar")

    for idx, (eid, ts, src, dst, _, _) in enumerate(rows):
        ctx = counters.query_transaction_context(src, dst, ts)
        for side in ("src", "dst"):
            for win in ("1h", "6h", "24h"):
                ec = ctx[side][win]
                ec_vol = float(ec["currency_aware_volume"].get("US Dollar", 0.0))
                assert ec["tx_count"] == pytest.approx(
                    float(ml_out[f"{side}_{win}_tx_count"][idx]), rel=1e-5, abs=1e-5
                ), f"{eid} {side} {win} tx_count mismatch"
                assert ec["unique_counterparties"] == pytest.approx(
                    float(ml_out[f"{side}_{win}_unique_counterparties"][idx]), rel=1e-5, abs=1e-5
                ), f"{eid} {side} {win} unique_counterparties mismatch"
                assert ec_vol == pytest.approx(
                    float(ml_out[f"{side}_{win}_currency_aware_volume"][idx]), rel=1e-5, abs=1e-5
                ), f"{eid} {side} {win} currency_aware_volume mismatch"
                assert ec["tx_velocity_per_hour"] == pytest.approx(
                    float(ml_out[f"{side}_{win}_tx_velocity"][idx]), rel=1e-5, abs=1e-5
                ), f"{eid} {side} {win} tx_velocity mismatch"
