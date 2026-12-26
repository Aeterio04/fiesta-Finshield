"""Optional Redpanda/Kafka TransportBus adapter behind the PRD 20.2 topic layout.

`InProcessBus` remains the zero-setup default. This adapter requires `kafka-python-ng`
and a reachable Redpanda/Kafka bootstrap server.
"""

from __future__ import annotations

import json
from typing import Optional

from shared.interfaces.transport import TransportBus
from shared.schemas.envelopes import MessageEnvelope

CONSORTIUM_TOPICS: tuple[str, ...] = (
    "ingress.updates",
    "ingress.edges",
    "ingress.flags",
    "validated.updates",
    "validated.edges",
    "validated.flags",
    "quarantine",
    "global.model",
    "audit.log",
)


class RedpandaACLError(PermissionError):
    """Raised when a producer or consumer violates per-bank topic ACLs."""


class RedpandaBus(TransportBus):
    """Kafka/Redpanda implementation of TransportBus with per-bank ACL checks."""

    def __init__(self, bootstrap_servers: str = "127.0.0.1:9092", group_prefix: str = "finshield") -> None:
        self._bootstrap_servers = bootstrap_servers
        self._group_prefix = group_prefix
        self._read_acls: dict[str, set[str]] = {}
        self._write_acls: dict[str, set[str]] = {}
        self._producer = None

    def register_acl(self, consumer_id: str, allowed_topics: set[str]) -> None:
        self._read_acls[consumer_id] = set(allowed_topics)

    def register_write_acl(self, producer_id: str, allowed_topics: set[str]) -> None:
        self._write_acls[producer_id] = set(allowed_topics)

    def _get_kafka_module(self):
        try:
            import kafka  # type: ignore
            return kafka
        except ImportError as exc:
            raise RuntimeError(
                "kafka-python-ng is not installed; install it or use default InProcessBus"
            ) from exc

    def _ensure_producer(self):
        if self._producer is None:
            kafka = self._get_kafka_module()
            self._producer = kafka.KafkaProducer(
                bootstrap_servers=self._bootstrap_servers,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
            )
        return self._producer

    def send(self, topic: str, envelope: MessageEnvelope) -> None:
        sender = envelope.sender_bank_id
        if self._write_acls:
            allowed = self._write_acls.get(sender)
            if allowed is None or topic not in allowed:
                raise RedpandaACLError(f"Sender '{sender}' not authorized to write to '{topic}'")
        producer = self._ensure_producer()
        fut = producer.send(topic, value=envelope.model_dump(mode="json"))
        fut.get(timeout=5)

    def receive(
        self,
        topic: str,
        consumer_id: str,
        max_messages: int = 100,
        timeout_ms: int = 500,
    ) -> list[MessageEnvelope]:
        allowed = self._read_acls.get(consumer_id)
        if allowed is None or topic not in allowed:
            raise RedpandaACLError(f"Consumer '{consumer_id}' not authorized to read '{topic}'")

        kafka = self._get_kafka_module()
        consumer = kafka.KafkaConsumer(
            topic,
            bootstrap_servers=self._bootstrap_servers,
            group_id=f"{self._group_prefix}-{consumer_id}",
            auto_offset_reset="earliest",
            consumer_timeout_ms=timeout_ms,
            value_deserializer=lambda b: json.loads(b.decode("utf-8")),
        )
        try:
            envelopes: list[MessageEnvelope] = []
            for msg in consumer:
                envelopes.append(MessageEnvelope.model_validate(msg.value))
                if len(envelopes) >= max_messages:
                    break
            return envelopes
        finally:
            consumer.close()

    def topic_stats(self, topic: str) -> dict[str, Optional[int]]:
        del topic
        return {"pending_messages": None, "total_messages": None, "total_bytes": None}
