"""Integration tests for optional RedpandaBus (skips cleanly when no broker is available)."""

from __future__ import annotations

import socket
from datetime import datetime, timezone

import pytest

from backend.transport.redpanda_bus import CONSORTIUM_TOPICS, RedpandaACLError, RedpandaBus
from shared import PROTOCOL_VERSION
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType


def _broker_reachable(host: str = "127.0.0.1", port: int = 9092) -> bool:
    try:
        import kafka  # noqa: F401
    except ImportError:
        return False
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def test_redpanda_topic_layout_and_acl_enforcement() -> None:
    for required in ("ingress.updates", "ingress.edges", "ingress.flags", "quarantine", "global.model", "audit.log"):
        assert required in CONSORTIUM_TOPICS

    bus = RedpandaBus()
    bus.register_acl("bank_A", {"global.model", "hints.bank_A"})
    bus.register_write_acl("bank_A", {"ingress.updates"})

    with pytest.raises(RedpandaACLError, match="not authorized to read"):
        bus.receive("hints.bank_B", consumer_id="bank_A")

    env = MessageEnvelope(
        protocol_version=PROTOCOL_VERSION,
        sender_bank_id="bank_A",
        recipient_id="server",
        channel=Channel.CHANNEL_A,
        message_type=MessageType.M2,
        timestamp=datetime.now(timezone.utc),
        nonce="0123456789abcdef",
        sequence_number=1,
        payload_hash="a" * 64,
        payload={"ok": 1},
    )
    with pytest.raises(RedpandaACLError, match="not authorized to write"):
        bus.send("global.model", env)


@pytest.mark.skipif(
    not _broker_reachable(),
    reason="No Redpanda/Kafka broker or kafka-python-ng available locally",
)
def test_redpanda_live_broker_roundtrip() -> None:  # pragma: no cover
    bus = RedpandaBus()
    bus.register_acl("bank_A", {"global.model"})
    bus.register_write_acl("server", {"global.model"})
    assert bus.topic_stats("global.model") is not None
