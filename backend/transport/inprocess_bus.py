"""In-process prototype transport bus implementing TransportBus with per-bank ACLs.

NOTE: There is NO real TLS or mTLS in this in-process prototype bus.
Peer identity and topic isolation are enforced via per-bank read/write ACLs
and sender checks. Production deployments replace this adapter with Redpanda/Kafka
over TLS 1.3 / mTLS behind the identical TransportBus interface.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Optional

from backend.security.envelope_signer import canonical_json_bytes
from shared.interfaces.transport import TransportBus
from shared.schemas.envelopes import MessageEnvelope


class TransportACLError(PermissionError):
    """Raised when a producer or consumer violates per-bank topic ACLs."""


class InProcessBus(TransportBus):
    """Thread-local / in-memory queue bus with strict per-bank topic ACLs."""

    def __init__(self) -> None:
        self._topics: dict[str, deque[MessageEnvelope]] = defaultdict(deque)
        self._broadcast_topics: set[str] = {"global.model"}
        self._broadcast_logs: dict[str, list[MessageEnvelope]] = defaultdict(list)
        self._broadcast_offsets: dict[tuple[str, str], int] = defaultdict(int)
        self._read_acls: dict[str, set[str]] = {}
        self._write_acls: dict[str, set[str]] = {}
        self._total_messages: dict[str, int] = defaultdict(int)
        self._total_bytes: dict[str, int] = defaultdict(int)

    def register_acl(self, consumer_id: str, allowed_topics: set[str]) -> None:
        """Register topic-level READ ACLs for a bank or server identity."""
        self._read_acls[consumer_id] = set(allowed_topics)

    def register_write_acl(self, producer_id: str, allowed_topics: set[str]) -> None:
        """Register topic-level WRITE ACLs for a bank or server identity."""
        self._write_acls[producer_id] = set(allowed_topics)

    def configure_default_consortium_acls(self, bank_ids: list[str]) -> None:
        """Configure standard FinShield per-bank and server topic ACLs (PRD 20.2)."""
        self.register_acl(
            "server",
            {
                "ingress.updates",
                "ingress.edges",
                "ingress.flags",
                "validated.updates",
                "validated.edges",
                "validated.flags",
            },
        )
        server_write = {
            "validated.updates",
            "validated.edges",
            "validated.flags",
            "quarantine",
            "global.model",
            "audit.log",
        } | {f"hints.{bid}" for bid in bank_ids}
        self.register_write_acl("server", server_write)

        for bank_id in bank_ids:
            self.register_acl(bank_id, {"global.model", f"hints.{bank_id}"})
            self.register_write_acl(bank_id, {"ingress.updates", "ingress.edges", "ingress.flags"})

    def send(self, topic: str, envelope: MessageEnvelope) -> None:
        """Publish an envelope to topic after enforcing write ACLs."""
        sender = envelope.sender_bank_id
        if self._write_acls:
            allowed_write = self._write_acls.get(sender)
            if allowed_write is None or topic not in allowed_write:
                raise TransportACLError(
                    f"Sender '{sender}' is not authorized to write to topic '{topic}'"
                )

        # Prevent a bank from publishing directly into another bank's hint topic or server-only topics
        if topic.startswith("hints.") and sender != "server":
            raise TransportACLError(f"Only 'server' may publish to '{topic}'")
        if topic == "global.model" and sender != "server":
            raise TransportACLError("Only 'server' may publish to 'global.model'")

        if topic in self._broadcast_topics:
            self._broadcast_logs[topic].append(envelope)
        else:
            self._topics[topic].append(envelope)
        self._total_messages[topic] += 1
        try:
            nbytes = len(canonical_json_bytes(envelope.payload))
        except Exception:
            nbytes = len(str(envelope.payload).encode("utf-8"))
        self._total_bytes[topic] += nbytes

    def receive(
        self,
        topic: str,
        consumer_id: str,
        max_messages: int = 100,
        timeout_ms: int = 500,
    ) -> list[MessageEnvelope]:
        """Consume up to max_messages from topic after enforcing read ACLs."""
        del timeout_ms  # In-process queue is synchronous and non-blocking
        allowed_read = self._read_acls.get(consumer_id)
        if allowed_read is None or topic not in allowed_read:
            raise TransportACLError(
                f"Consumer '{consumer_id}' is not authorized to read from topic '{topic}'"
            )

        if topic in self._broadcast_topics:
            log = self._broadcast_logs[topic]
            offset = self._broadcast_offsets[(topic, consumer_id)]
            batch = log[offset : offset + max_messages]
            self._broadcast_offsets[(topic, consumer_id)] = offset + len(batch)
            return list(batch)

        queue = self._topics[topic]
        consumed: list[MessageEnvelope] = []
        while queue and len(consumed) < max_messages:
            consumed.append(queue.popleft())
        return consumed

    def topic_stats(self, topic: str) -> dict[str, Optional[int]]:
        """Return count/byte metrics without exposing raw payloads."""
        pending = (
            len(self._broadcast_logs.get(topic, ()))
            if topic in self._broadcast_topics
            else len(self._topics.get(topic, ()))
        )
        return {
            "pending_messages": pending,
            "total_messages": self._total_messages.get(topic, 0),
            "total_bytes": self._total_bytes.get(topic, 0),
        }
