"""Canonical JSON serialization and Ed25519 envelope signing/verification (PRD 8.6)."""

from __future__ import annotations

import base64
import hashlib
import json
import math
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519

from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType


class CanonicalSerializationError(ValueError):
    """Raised when an object contains non-finite numbers or unsupported non-canonical values."""


class PayloadHashMismatchError(ValueError):
    """Raised when envelope.payload_hash does not match canonical payload bytes."""


class EnvelopeSignatureError(ValueError):
    """Raised when an envelope signature is missing, malformed, or fails Ed25519 verification."""


def _normalize_value(obj: Any) -> Any:
    """Recursively normalize objects for deterministic canonical JSON, rejecting NaN/Infinity."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise CanonicalSerializationError(f"Non-finite float value is forbidden: {obj!r}")
        return obj
    if isinstance(obj, Enum):
        return _normalize_value(obj.value)
    if isinstance(obj, datetime):
        dt = obj.replace(tzinfo=timezone.utc) if obj.tzinfo is None else obj.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(obj, Mapping):
        normalized: dict[str, Any] = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise CanonicalSerializationError(f"JSON object keys must be strings, got {type(k).__name__}")
            normalized[k] = _normalize_value(v)
        return normalized
    if isinstance(obj, (list, tuple)):
        return [_normalize_value(item) for item in obj]
    raise CanonicalSerializationError(f"Unsupported type for canonical JSON: {type(obj).__name__}")


def canonical_json_bytes(obj: Any) -> bytes:
    """Serialize obj to deterministic UTF-8 canonical JSON bytes; rejects NaN and Infinity."""
    normalized = _normalize_value(obj)
    text = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return text.encode("utf-8")


def compute_payload_hash(payload: Mapping[str, Any]) -> str:
    """Compute SHA-256 hex digest of canonical payload bytes."""
    return hashlib.sha256(canonical_json_bytes(dict(payload))).hexdigest()


def _envelope_metadata_dict(envelope: MessageEnvelope | Mapping[str, Any]) -> dict[str, Any]:
    """Extract canonical envelope metadata fields (excluding signature and payload body)."""
    if isinstance(envelope, MessageEnvelope):
        raw = {
            "protocol_version": envelope.protocol_version,
            "sender_bank_id": envelope.sender_bank_id,
            "recipient_id": envelope.recipient_id,
            "channel": envelope.channel.value,
            "message_type": envelope.message_type.value,
            "round_id": envelope.round_id,
            "job_id": envelope.job_id,
            "model_version": envelope.model_version,
            "feature_schema_version": envelope.feature_schema_version,
            "timestamp": envelope.timestamp,
            "nonce": envelope.nonce,
            "sequence_number": envelope.sequence_number,
            "key_version": envelope.key_version,
            "token_period_id": envelope.token_period_id,
            "payload_hash": envelope.payload_hash,
        }
    else:
        raw = {
            "protocol_version": envelope.get("protocol_version", "1.0.0"),
            "sender_bank_id": envelope["sender_bank_id"],
            "recipient_id": envelope["recipient_id"],
            "channel": envelope["channel"].value if isinstance(envelope["channel"], Channel) else envelope["channel"],
            "message_type": (
                envelope["message_type"].value
                if isinstance(envelope["message_type"], MessageType)
                else envelope["message_type"]
            ),
            "round_id": envelope.get("round_id"),
            "job_id": envelope.get("job_id"),
            "model_version": envelope.get("model_version"),
            "feature_schema_version": envelope.get("feature_schema_version"),
            "timestamp": envelope["timestamp"],
            "nonce": envelope["nonce"],
            "sequence_number": envelope["sequence_number"],
            "key_version": envelope.get("key_version"),
            "token_period_id": envelope.get("token_period_id"),
            "payload_hash": envelope["payload_hash"],
        }
    return raw


def canonical_envelope_signing_bytes(envelope: MessageEnvelope | Mapping[str, Any]) -> bytes:
    """Return canonical bytes covering envelope metadata plus payload_hash."""
    return canonical_json_bytes(_envelope_metadata_dict(envelope))


def compute_envelope_hash(envelope: MessageEnvelope) -> str:
    """Compute SHA-256 hex digest of canonical envelope metadata + payload_hash for quarantine/audit."""
    return hashlib.sha256(canonical_envelope_signing_bytes(envelope)).hexdigest()


def sign_envelope(
    envelope_fields: Mapping[str, Any],
    private_key: ed25519.Ed25519PrivateKey,
) -> MessageEnvelope:
    """Compute payload_hash, sign canonical metadata + payload_hash with Ed25519, and build MessageEnvelope."""
    fields = dict(envelope_fields)
    payload = fields.get("payload")
    if payload is None or not isinstance(payload, Mapping):
        raise CanonicalSerializationError("Envelope payload must be a mapping")

    payload_hash = compute_payload_hash(payload)
    fields["payload_hash"] = payload_hash
    fields.pop("signature", None)

    signing_bytes = canonical_envelope_signing_bytes(fields)
    sig_bytes = private_key.sign(signing_bytes)
    fields["signature"] = base64.b64encode(sig_bytes).decode("ascii")
    return MessageEnvelope.model_validate(fields)


def verify_envelope_signature(
    envelope: MessageEnvelope,
    public_key: ed25519.Ed25519PublicKey,
) -> None:
    """Verify payload_hash and Ed25519 signature over canonical envelope metadata + payload_hash."""
    expected_hash = compute_payload_hash(envelope.payload)
    if envelope.payload_hash != expected_hash:
        raise PayloadHashMismatchError(
            f"Payload hash mismatch: expected {expected_hash}, got {envelope.payload_hash}"
        )
    if not envelope.signature:
        raise EnvelopeSignatureError("Missing envelope signature")
    try:
        sig_bytes = base64.b64decode(envelope.signature, validate=True)
    except Exception as exc:
        raise EnvelopeSignatureError(f"Malformed base64 signature: {exc}") from exc

    signing_bytes = canonical_envelope_signing_bytes(envelope)
    try:
        public_key.verify(sig_bytes, signing_bytes)
    except InvalidSignature as exc:
        raise EnvelopeSignatureError("Invalid Ed25519 envelope signature") from exc
