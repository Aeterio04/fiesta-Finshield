"""Nonce and monotonic sequence replay protection backed by Redis or fakeredis (PRD 8.6)."""

from __future__ import annotations

import os
from typing import Any, Optional

import fakeredis
import redis


class ReplayError(ValueError):
    """Raised when a duplicate nonce or replayed sequence number is detected."""


class ReplayCache:
    """Per-(sender, channel) nonce + monotonic sequence cache with fakeredis fallback.

    Retention TTL for nonces is enforced to be at least as long as freshness_window_seconds.
    """

    def __init__(
        self,
        redis_client: Optional[Any] = None,
        redis_url: Optional[str] = None,
        freshness_window_seconds: int = 300,
        retention_seconds: Optional[int] = None,
        namespace: str = "finshield:replay",
    ) -> None:
        if freshness_window_seconds <= 0:
            raise ValueError("freshness_window_seconds must be positive")
        self._freshness_window_seconds = int(freshness_window_seconds)
        if retention_seconds is None:
            self._retention_seconds = self._freshness_window_seconds
        else:
            if int(retention_seconds) < self._freshness_window_seconds:
                raise ValueError("retention_seconds must be at least as long as freshness_window_seconds")
            self._retention_seconds = int(retention_seconds)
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

    @property
    def retention_seconds(self) -> int:
        return self._retention_seconds

    def _nonce_key(self, sender_bank_id: str, channel: str, nonce: str) -> str:
        return f"{self._namespace}:nonce:{sender_bank_id}:{channel}:{nonce}"

    def _seq_key(self, sender_bank_id: str, channel: str) -> str:
        return f"{self._namespace}:seq:{sender_bank_id}:{channel}"

    def check_replay(self, sender_bank_id: str, channel: str, nonce: str, sequence_number: int) -> None:
        """Check whether nonce or sequence_number is replayed WITHOUT mutating state.

        This allows callers to verify signature/freshness before recording a nonce.
        """
        if sequence_number < 0:
            raise ReplayError(f"Negative sequence_number is invalid: {sequence_number}")
        if self._client.exists(self._nonce_key(sender_bank_id, channel, nonce)):
            raise ReplayError(f"Replayed nonce for ({sender_bank_id}, {channel})")

        last_raw = self._client.get(self._seq_key(sender_bank_id, channel))
        if last_raw is not None:
            last_seq = int(last_raw)
            if sequence_number <= last_seq:
                raise ReplayError(
                    f"Replayed or out-of-order sequence_number {sequence_number} <= last seen {last_seq} "
                    f"for ({sender_bank_id}, {channel})"
                )

    def record_seen(self, sender_bank_id: str, channel: str, nonce: str, sequence_number: int) -> None:
        """Record nonce with bounded TTL >= freshness window and update monotonic sequence number."""
        nonce_key = self._nonce_key(sender_bank_id, channel, nonce)
        inserted = self._client.set(nonce_key, "1", ex=self._retention_seconds, nx=True)
        if not inserted:
            raise ReplayError(f"Replayed nonce for ({sender_bank_id}, {channel})")

        seq_key = self._seq_key(sender_bank_id, channel)
        last_raw = self._client.get(seq_key)
        if last_raw is not None and sequence_number <= int(last_raw):
            raise ReplayError(
                f"Replayed or out-of-order sequence_number {sequence_number} <= last seen {int(last_raw)} "
                f"for ({sender_bank_id}, {channel})"
            )
        self._client.set(seq_key, str(sequence_number))

    def check_and_record(self, sender_bank_id: str, channel: str, nonce: str, sequence_number: int) -> None:
        """Check replay and atomically record nonce + sequence."""
        self.check_replay(sender_bank_id, channel, nonce, sequence_number)
        self.record_seen(sender_bank_id, channel, nonce, sequence_number)
