"""Abstract transport bus interface (send/receive behind in-process or Redpanda)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from shared.schemas.envelopes import MessageEnvelope


class TransportBus(ABC):
    """Narrow message-passing boundary between banks and the central server."""

    @abstractmethod
    def send(self, topic: str, envelope: MessageEnvelope) -> None:
        """Publish a signed message envelope to a consortium topic."""

    @abstractmethod
    def receive(
        self,
        topic: str,
        consumer_id: str,
        max_messages: int = 100,
        timeout_ms: int = 500,
    ) -> list[MessageEnvelope]:
        """Consume up to max_messages allowed for consumer_id from topic."""

    @abstractmethod
    def register_acl(self, consumer_id: str, allowed_topics: set[str]) -> None:
        """Register topic-level read/write ACLs for a bank or server identity."""

    @abstractmethod
    def topic_stats(self, topic: str) -> dict[str, Optional[int]]:
        """Return lightweight count/byte metrics without exposing raw payloads."""
