"""Unit tests for strictly-earlier event-time rolling counters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.bank_runtime.event_counters import EventTimeCounters


def test_event_counters_strictly_earlier_same_minute_and_replay_safe() -> None:
    counters = EventTimeCounters(bank_id="bank_A")
    assert counters.using_fakeredis is True

    t0 = datetime(2022, 9, 1, 10, 0, tzinfo=timezone.utc)
    t_same = datetime(2022, 9, 1, 10, 0, tzinfo=timezone.utc)
    t_1030 = datetime(2022, 9, 1, 10, 30, tzinfo=timezone.utc)
    t_1200 = datetime(2022, 9, 1, 12, 0, tzinfo=timezone.utc)
    t_2000 = datetime(2022, 9, 1, 20, 0, tzinfo=timezone.utc)

    # Record e1 and e2 sharing exact same minute t0
    assert counters.record_event("e1", t0, "1:A", "2:B", 100.0, "US Dollar", 100.0, "US Dollar") is True
    assert counters.record_event("e2", t_same, "1:A", "2:C", 200.0, "Euro", 200.0, "Euro") is True

    # Replay of e1 must NOT double count
    assert counters.record_event("e1", t0, "1:A", "2:B", 100.0, "US Dollar", 100.0, "US Dollar") is False

    # Querying AT t0 must exclude both e1 and e2 (same minute never counts each other)
    ctx_at_t0 = counters.query_transaction_context("1:A", "2:B", t0)
    assert ctx_at_t0["src"]["1h"]["tx_count"] == 0
    assert ctx_at_t0["dst"]["1h"]["tx_count"] == 0

    # Record e3 at 10:30
    counters.record_event("e3", t_1030, "1:A", "2:B", 50.0, "US Dollar", 50.0, "US Dollar")

    # At 10:30, e1 and e2 (at 10:00) ARE strictly earlier, while e3 (at 10:30) is excluded
    ctx_at_1030 = counters.query_transaction_context("1:A", "2:B", t_1030)
    assert ctx_at_1030["src"]["1h"]["tx_count"] == 2
    assert ctx_at_1030["src"]["1h"]["unique_counterparties"] == 2
    assert ctx_at_1030["src"]["1h"]["currency_aware_volume"] == {"US Dollar": 100.0, "Euro": 200.0}
    assert ctx_at_1030["dst"]["1h"]["tx_count"] == 1

    # At 12:00: 1h window [11:00, 12:00) is 0, 6h window [06:00, 12:00) has all 3
    ctx_at_1200 = counters.query_transaction_context("1:A", "2:B", t_1200)
    assert ctx_at_1200["src"]["1h"]["tx_count"] == 0
    assert ctx_at_1200["src"]["6h"]["tx_count"] == 3

    # At 20:00 (10h later): 6h window is 0, 24h window has all 3 (no wall-clock TTL expiry!)
    ctx_at_2000 = counters.query_transaction_context("1:A", "2:B", t_2000)
    assert ctx_at_2000["src"]["6h"]["tx_count"] == 0
    assert ctx_at_2000["src"]["24h"]["tx_count"] == 3

    # Verify Redis keys have no wall-clock TTL (-1)
    assert counters._client.ttl(counters._zset_key("src", "1:A")) == -1
