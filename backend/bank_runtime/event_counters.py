"""Event-time 1h/6h/24h rolling sender/receiver counters backed by Redis or fakeredis (PRD 5.3 & 20.1)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Optional

import fakeredis
import redis

WINDOWS_SECONDS: dict[str, int] = {
    "1h": 3600,
    "6h": 6 * 3600,
    "24h": 24 * 3600,
}


def _to_utc_epoch(ts: datetime | str) -> float:
    if isinstance(ts, str):
        cleaned = ts.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
    else:
        dt = ts
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.timestamp()


class EventTimeCounters:
    """Strictly-earlier event-time rolling counters over [t - window, t).

    - Events sharing the exact same timestamp t are NEVER counted for each other.
    - Replaying an event with the same event_id is idempotent (no double counting).
    - Never uses wall-clock Redis TTL for window expiry.
    """

    def __init__(
        self,
        bank_id: str,
        redis_client: Optional[Any] = None,
        redis_url: Optional[str] = None,
        namespace: str = "finshield:counters",
    ) -> None:
        self._bank_id = bank_id
        self._namespace = namespace
        self._using_fakeredis = False

        if redis_client is not None:
            self._client = redis_client
        else:
            url = redis_url or os.environ.get("FINSHIELD_REDIS_URL")
            if url:
                try:
                    candidate = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1)
                    candidate.ping()
                    self._client = candidate
                except Exception:
                    self._client = fakeredis.FakeRedis(decode_responses=True)
                    self._using_fakeredis = True
            else:
                self._client = fakeredis.FakeRedis(decode_responses=True)
                self._using_fakeredis = True

    @property
    def using_fakeredis(self) -> bool:
        return self._using_fakeredis

    def _dedup_key(self) -> str:
        return f"{self._namespace}:{self._bank_id}:seen_events"

    def _zset_key(self, side: str, account_key: str) -> str:
        return f"{self._namespace}:{self._bank_id}:{side}:{account_key}"

    def record_event(
        self,
        event_id: str,
        timestamp: datetime | str,
        src_account_key: str,
        dst_account_key: str,
        amount_paid: float,
        payment_currency: str,
        amount_received: float,
        receiving_currency: str,
    ) -> bool:
        """Record a local transaction event idempotently on event time.

        Returns True if newly recorded, False if event_id was already seen (replay).
        """
        if not event_id:
            raise ValueError("event_id must be non-empty for replay-safe counting")
        if amount_paid < 0 or amount_received < 0:
            raise ValueError("Transaction amounts cannot be negative")

        added = self._client.sadd(self._dedup_key(), event_id)
        if not added:
            return False

        epoch = _to_utc_epoch(timestamp)
        src_member = json.dumps(
            {
                "event_id": event_id,
                "counterparty": dst_account_key,
                "amount": float(amount_paid),
                "currency": payment_currency,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        dst_member = json.dumps(
            {
                "event_id": event_id,
                "counterparty": src_account_key,
                "amount": float(amount_received),
                "currency": receiving_currency,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        # Note: NO Redis TTL/EXPIRE is attached; windowing is purely event-time.
        self._client.zadd(self._zset_key("src", src_account_key), {src_member: epoch})
        self._client.zadd(self._zset_key("dst", dst_account_key), {dst_member: epoch})
        return True

    def query_side_windows(
        self,
        side: str,
        account_key: str,
        at_time: datetime | str,
    ) -> dict[str, dict[str, Any]]:
        """Query 1h/6h/24h counters over half-open [t - window, t) strictly before at_time."""
        if side not in ("src", "dst"):
            raise ValueError(f"side must be 'src' or 'dst', got {side!r}")
        t_epoch = _to_utc_epoch(at_time)
        zkey = self._zset_key(side, account_key)

        max_window = max(WINDOWS_SECONDS.values())
        # Exclusive upper bound '(' ensures events sharing the exact timestamp t are never included
        raw_members = self._client.zrangebyscore(
            zkey,
            min=t_epoch - max_window,
            max=f"({t_epoch}",
            withscores=True,
        )
        parsed: list[tuple[float, dict[str, Any]]] = [
            (float(score), json.loads(member)) for member, score in raw_members
        ]

        results: dict[str, dict[str, Any]] = {}
        for label, win_sec in WINDOWS_SECONDS.items():
            lower = t_epoch - win_sec
            in_win = [item for ts_val, item in parsed if lower <= ts_val < t_epoch]
            counterparties = {item["counterparty"] for item in in_win}
            currency_volume: dict[str, float] = {}
            for item in in_win:
                cur = str(item["currency"])
                currency_volume[cur] = currency_volume.get(cur, 0.0) + float(item["amount"])
            results[label] = {
                "tx_count": len(in_win),
                "unique_counterparties": len(counterparties),
                "currency_aware_volume": currency_volume,
                "tx_velocity_per_hour": len(in_win) / (win_sec / 3600.0),
            }
        return results

    def query_transaction_context(
        self,
        src_account_key: str,
        dst_account_key: str,
        at_time: datetime | str,
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Return both sender and receiver 1h/6h/24h counters strictly before at_time."""
        return {
            "src": self.query_side_windows("src", src_account_key, at_time),
            "dst": self.query_side_windows("dst", dst_account_key, at_time),
        }

    def prune_before_event_time(self, cutoff_time: datetime | str) -> int:
        """Evict stored counter entries strictly older than cutoff_time (event-time retention)."""
        cutoff_epoch = _to_utc_epoch(cutoff_time)
        removed = 0
        pattern = f"{self._namespace}:{self._bank_id}:*:*"
        for key in self._client.keys(pattern):
            if key == self._dedup_key():
                continue
            removed += int(self._client.zremrangebyscore(key, "-inf", f"({cutoff_epoch}"))
        return removed
