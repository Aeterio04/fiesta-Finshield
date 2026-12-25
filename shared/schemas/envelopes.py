"""Signed consortium message envelope contract (PRD Section 8.6)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class Channel(str, Enum):
    CHANNEL_A = "channel_a"
    CHANNEL_B = "channel_b"


class MessageType(str, Enum):
    M1 = "M1"  # Global model package (Server -> banks)
    M2 = "M2"  # Protected model update (Bank -> server)
    M3 = "M3"  # Aggregated edge sketch (Bank -> server)
    M4 = "M4"  # Flag report (Bank -> server)
    M5 = "M5"  # Behaviour sketch (DISABLED in baseline)
    M6 = "M6"  # Cross-bank hint (Server -> eligible bank)


class MessageEnvelope(BaseModel):
    """Canonical envelope wrapping all bank-to-server and server-to-bank messages."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    protocol_version: str = Field(default="1.0.0")
    sender_bank_id: str = Field(..., description="Authenticated consortium client or 'server'")
    recipient_id: str = Field(..., description="Intended server or specific bank ID")
    channel: Channel
    message_type: MessageType
    round_id: Optional[str] = None
    job_id: Optional[str] = None
    model_version: Optional[str] = None
    feature_schema_version: Optional[str] = None
    timestamp: datetime = Field(..., description="Message creation timestamp in UTC")
    nonce: str = Field(..., min_length=16, description="Cryptographically random one-time nonce")
    sequence_number: int = Field(..., ge=0, description="Monotonic sequence per sender/channel")
    key_version: Optional[str] = Field(default=None, description="HMAC token-key version")
    token_period_id: Optional[str] = Field(default=None, description="Token namespace/period")
    payload_hash: str = Field(..., description="SHA-256 hex digest of canonical payload bytes")
    signature: Optional[str] = Field(
        default=None,
        description="Bank signature over canonical envelope metadata + payload_hash",
    )
    payload: dict[str, Any] = Field(default_factory=dict)


class QuarantineRecord(BaseModel):
    """Metadata-only rejection record for Gate 2 quarantine & audit logs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sender_bank_id: str
    message_type: Optional[str] = None
    rule_violated: str
    reason: str
    timestamp: datetime
    byte_count: int = Field(..., ge=0)
    envelope_hash: str
