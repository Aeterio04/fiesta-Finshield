"""Gate 2: Server-side fail-closed ingress validator and metadata-only quarantine (PRD 8.6 & 8.8)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from pydantic import BaseModel, ValidationError

from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import (
    BANK_OUTBOUND_SCHEMAS,
    EgressViolationError,
    scan_payload_safety,
)
from backend.security.envelope_signer import (
    CanonicalSerializationError,
    EnvelopeSignatureError,
    PayloadHashMismatchError,
    canonical_json_bytes,
    compute_envelope_hash,
    verify_envelope_signature,
)
from backend.security.keys import (
    ExpiredKeyError,
    RevokedKeyError,
    ServerPublicKeyRegistry,
    UnknownKeyError,
)
from backend.security.replay_cache import ReplayCache, ReplayError
from shared import PROTOCOL_VERSION
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType, QuarantineRecord
from shared.schemas.messages import M2ProtectedModelUpdate, M3AggregatedEdgeSketch, M4FlagReport


class IngressValidationError(ValueError):
    """Raised when Gate 2 rejects an incoming bank message and quarantines its metadata."""

    def __init__(self, rule_violated: str, reason: str, quarantine_record: QuarantineRecord) -> None:
        self.rule_violated = rule_violated
        self.reason = reason
        self.quarantine_record = quarantine_record
        super().__init__(f"[{rule_violated}] {reason}")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class IngressValidator:
    """Gate 2: Server-side ingress validator enforcing PRD 8.6 validation order."""

    def __init__(
        self,
        key_registry: ServerPublicKeyRegistry,
        replay_cache: ReplayCache,
        auditor: Optional[SecurityAuditor] = None,
        freshness_window_seconds: int = 300,
        max_clock_skew_seconds: int = 60,
        max_payload_bytes: int = 1_048_576,
        max_list_length: int = 256,
        max_tensor_dims: int = 4,
        max_tensor_elements: int = 500_000,
        max_tensor_abs_value: float = 1e6,
        max_aggregate_count: int = 1_000_000,
        expected_recipient_id: str = "server",
        expected_model_version: Optional[str] = None,
        expected_feature_schema_version: Optional[str] = None,
        expected_round_id: Optional[str] = None,
        allowed_key_versions: Optional[set[str]] = None,
        allowed_token_periods: Optional[set[str]] = None,
    ) -> None:
        self._key_registry = key_registry
        self._replay_cache = replay_cache
        self._auditor = auditor
        self.freshness_window_seconds = freshness_window_seconds
        self.max_clock_skew_seconds = max_clock_skew_seconds
        self.max_payload_bytes = max_payload_bytes
        self.max_list_length = max_list_length
        self.max_tensor_dims = max_tensor_dims
        self.max_tensor_elements = max_tensor_elements
        self.max_tensor_abs_value = max_tensor_abs_value
        self.max_aggregate_count = max_aggregate_count
        self.expected_recipient_id = expected_recipient_id
        self.expected_model_version = expected_model_version
        self.expected_feature_schema_version = expected_feature_schema_version
        self.expected_round_id = expected_round_id
        self.allowed_key_versions = allowed_key_versions
        self.allowed_token_periods = allowed_token_periods
        self._quarantine: list[QuarantineRecord] = []

    @property
    def quarantine_records(self) -> list[QuarantineRecord]:
        """Return metadata-only quarantine records (never contains raw payloads)."""
        return list(self._quarantine)

    def _quarantine_and_raise(
        self,
        sender_bank_id: str,
        message_type: Optional[str],
        rule_violated: str,
        reason: str,
        byte_count: int,
        envelope_hash: str,
    ) -> None:
        record = QuarantineRecord(
            sender_bank_id=sender_bank_id,
            message_type=message_type,
            rule_violated=rule_violated,
            reason=reason,
            timestamp=datetime.now(timezone.utc),
            byte_count=max(0, int(byte_count)),
            envelope_hash=envelope_hash,
        )
        self._quarantine.append(record)
        if self._auditor is not None:
            self._auditor.log_quarantine(record)
        raise IngressValidationError(rule_violated, reason, record)

    def validate(
        self,
        raw_or_envelope: MessageEnvelope | Mapping[str, Any],
        authenticated_peer_id: str,
        now: Optional[datetime] = None,
    ) -> tuple[MessageEnvelope, BaseModel]:
        """Validate bank-originated message strictly in PRD 8.6 steps 1-9."""
        # Pre-compute safe metadata for quarantine even if envelope parsing fails
        if isinstance(raw_or_envelope, MessageEnvelope):
            envelope = raw_or_envelope
            raw_sender = envelope.sender_bank_id
            raw_mtype = envelope.message_type.value
            try:
                byte_count = len(canonical_json_bytes(envelope.payload))
            except Exception:
                byte_count = 0
            try:
                env_hash = compute_envelope_hash(envelope)
            except Exception:
                env_hash = "unhashable"
        else:
            raw_sender = str(raw_or_envelope.get("sender_bank_id", authenticated_peer_id or "unknown"))
            raw_mtype = str(raw_or_envelope.get("message_type")) if raw_or_envelope.get("message_type") else None
            byte_count = len(str(raw_or_envelope.get("payload", {})).encode("utf-8"))
            env_hash = "unparsed_envelope"
            envelope = None

        # Step 1: Peer identity authentication
        if not authenticated_peer_id or authenticated_peer_id == "server":
            self._quarantine_and_raise(
                raw_sender, raw_mtype, "PEER_IDENTITY_INVALID", "Missing or invalid authenticated peer identity", byte_count, env_hash
            )
        if raw_sender != authenticated_peer_id:
            self._quarantine_and_raise(
                raw_sender,
                raw_mtype,
                "PEER_IDENTITY_MISMATCH",
                f"Authenticated peer '{authenticated_peer_id}' does not match sender_bank_id '{raw_sender}'",
                byte_count,
                env_hash,
            )

        # Step 2: Envelope structure and protocol version
        if envelope is None:
            try:
                envelope = MessageEnvelope.model_validate(raw_or_envelope)
                byte_count = len(canonical_json_bytes(envelope.payload))
                env_hash = compute_envelope_hash(envelope)
            except (ValidationError, CanonicalSerializationError, Exception) as exc:
                self._quarantine_and_raise(
                    raw_sender, raw_mtype, "INVALID_ENVELOPE", f"Malformed message envelope: {exc}", byte_count, env_hash
                )

        if envelope.protocol_version != PROTOCOL_VERSION:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "PROTOCOL_VERSION_MISMATCH",
                f"Unsupported protocol_version '{envelope.protocol_version}', expected '{PROTOCOL_VERSION}'",
                byte_count,
                env_hash,
            )

        if envelope.message_type == MessageType.M5:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "M5_DISABLED",
                "M5 Behaviour Sketch is disabled in baseline (PRD 8.7)",
                byte_count,
                env_hash,
            )

        # Step 3: Resolve sender bank's active public signing key
        eval_now = _ensure_utc(now) if now is not None else datetime.now(timezone.utc)
        try:
            key_record = self._key_registry.get_active_key(envelope.sender_bank_id, at_time=eval_now)
        except UnknownKeyError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, "UNKNOWN_KEY", str(exc), byte_count, env_hash
            )
        except RevokedKeyError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, "REVOKED_KEY", str(exc), byte_count, env_hash
            )
        except ExpiredKeyError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, "EXPIRED_KEY", str(exc), byte_count, env_hash
            )

        # Step 4: Verify signature and payload hash BEFORE touching replay cache
        try:
            verify_envelope_signature(envelope, key_record.public_key)
        except PayloadHashMismatchError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, "PAYLOAD_HASH_MISMATCH", str(exc), byte_count, env_hash
            )
        except (EnvelopeSignatureError, CanonicalSerializationError) as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, "INVALID_SIGNATURE", str(exc), byte_count, env_hash
            )

        # Step 5: Timestamp freshness and clock skew
        msg_ts = _ensure_utc(envelope.timestamp)
        age = (eval_now - msg_ts).total_seconds()
        if age > self.freshness_window_seconds:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "STALE_TIMESTAMP",
                f"Message age {age:.1f}s exceeds freshness window {self.freshness_window_seconds}s",
                byte_count,
                env_hash,
            )
        if age < -self.max_clock_skew_seconds:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "FUTURE_TIMESTAMP",
                f"Message timestamp is {-age:.1f}s in the future (skew limit {self.max_clock_skew_seconds}s)",
                byte_count,
                env_hash,
            )

        # Step 6: Replay check + record (only after signature and freshness verified)
        try:
            self._replay_cache.check_and_record(
                envelope.sender_bank_id,
                envelope.channel.value,
                envelope.nonce,
                envelope.sequence_number,
            )
        except ReplayError as exc:
            msg = str(exc)
            rule = "REPLAYED_NONCE" if "nonce" in msg.lower() else "REPLAYED_SEQUENCE"
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, rule, msg, byte_count, env_hash
            )

        # Step 7: Type, recipient, job/round context, model/schema/token versions
        schema_cls = BANK_OUTBOUND_SCHEMAS.get(envelope.message_type)
        if schema_cls is None:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "UNAPPROVED_INGRESS_TYPE",
                f"Message type {envelope.message_type.value} is not valid for bank->server ingress",
                byte_count,
                env_hash,
            )

        expected_channel = Channel.CHANNEL_A if envelope.message_type == MessageType.M2 else Channel.CHANNEL_B
        if envelope.channel != expected_channel:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "CHANNEL_MISMATCH",
                f"Expected channel {expected_channel.value} for {envelope.message_type.value}, got {envelope.channel.value}",
                byte_count,
                env_hash,
            )

        if envelope.recipient_id != self.expected_recipient_id:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "RECIPIENT_MISMATCH",
                f"Expected recipient '{self.expected_recipient_id}', got '{envelope.recipient_id}'",
                byte_count,
                env_hash,
            )

        if envelope.message_type == MessageType.M2:
            if not envelope.round_id or not envelope.job_id or not envelope.model_version or not envelope.feature_schema_version:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "MISSING_MODEL_CONTEXT",
                    "M2 envelope requires round_id, job_id, model_version, and feature_schema_version",
                    byte_count,
                    env_hash,
                )
            if self.expected_round_id and envelope.round_id != self.expected_round_id:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "ROUND_MISMATCH",
                    f"Expected round_id '{self.expected_round_id}', got '{envelope.round_id}'",
                    byte_count,
                    env_hash,
                )
            if self.expected_model_version and envelope.model_version != self.expected_model_version:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "MODEL_VERSION_MISMATCH",
                    f"Expected model_version '{self.expected_model_version}', got '{envelope.model_version}'",
                    byte_count,
                    env_hash,
                )
            if self.expected_feature_schema_version and envelope.feature_schema_version != self.expected_feature_schema_version:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "FEATURE_SCHEMA_MISMATCH",
                    f"Expected feature_schema_version '{self.expected_feature_schema_version}', got '{envelope.feature_schema_version}'",
                    byte_count,
                    env_hash,
                )
        else:
            if not envelope.key_version or not envelope.token_period_id:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "MISSING_TOKEN_CONTEXT",
                    f"{envelope.message_type.value} envelope requires key_version and token_period_id",
                    byte_count,
                    env_hash,
                )
            if self.allowed_key_versions is not None and envelope.key_version not in self.allowed_key_versions:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "TOKEN_KEY_VERSION_REJECTED",
                    f"Token key_version '{envelope.key_version}' is not active/allowed",
                    byte_count,
                    env_hash,
                )
            if self.allowed_token_periods is not None and envelope.token_period_id not in self.allowed_token_periods:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "TOKEN_PERIOD_REJECTED",
                    f"Token period '{envelope.token_period_id}' is not allowed",
                    byte_count,
                    env_hash,
                )

        # Step 8 & 9: Strict payload schema, policy, size & range limits
        if byte_count > self.max_payload_bytes:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "PAYLOAD_TOO_LARGE",
                f"Payload size {byte_count} bytes exceeds limit {self.max_payload_bytes}",
                byte_count,
                env_hash,
            )

        try:
            scan_payload_safety(
                envelope.payload,
                max_list_length=self.max_list_length,
                max_tensor_dims=self.max_tensor_dims,
                max_tensor_elements=self.max_tensor_elements,
                max_tensor_abs_value=self.max_tensor_abs_value,
            )
        except EgressViolationError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id, envelope.message_type.value, exc.rule_violated, exc.reason, byte_count, env_hash
            )

        try:
            validated_payload = schema_cls.model_validate(envelope.payload)
        except ValidationError as exc:
            self._quarantine_and_raise(
                envelope.sender_bank_id,
                envelope.message_type.value,
                "SCHEMA_ALLOWLIST_VIOLATION",
                f"Payload failed strict {schema_cls.__name__} allow-list: {exc.errors()}",
                byte_count,
                env_hash,
            )

        # Cross-check envelope metadata against validated payload fields
        if isinstance(validated_payload, M2ProtectedModelUpdate):
            if (
                validated_payload.round_id != envelope.round_id
                or validated_payload.job_id != envelope.job_id
                or validated_payload.model_version != envelope.model_version
                or validated_payload.feature_schema_version != envelope.feature_schema_version
            ):
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "ENVELOPE_PAYLOAD_CONTEXT_MISMATCH",
                    "M2 payload round/job/model/schema fields do not match envelope headers",
                    byte_count,
                    env_hash,
                )
        elif isinstance(validated_payload, (M3AggregatedEdgeSketch, M4FlagReport)):
            if (
                validated_payload.key_version != envelope.key_version
                or validated_payload.token_period_id != envelope.token_period_id
            ):
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "ENVELOPE_TOKEN_CONTEXT_MISMATCH",
                    "Channel B payload key_version/token_period_id do not match envelope headers",
                    byte_count,
                    env_hash,
                )
            if isinstance(validated_payload, M3AggregatedEdgeSketch) and validated_payload.aggregate_count > self.max_aggregate_count:
                self._quarantine_and_raise(
                    envelope.sender_bank_id,
                    envelope.message_type.value,
                    "RANGE_LIMIT_EXCEEDED",
                    f"aggregate_count {validated_payload.aggregate_count} exceeds max {self.max_aggregate_count}",
                    byte_count,
                    env_hash,
                )

        if self._auditor is not None:
            self._auditor.log_accepted(
                gate="ingress_gate_2",
                envelope=envelope,
                payload_bytes=byte_count,
                envelope_hash=env_hash,
            )
        return envelope, validated_payload
