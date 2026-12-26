"""Gate 1: Bank-side fail-closed egress firewall and DLP allow-list (PRD 8.7-8.8)."""

from __future__ import annotations

import json
import math
from typing import Any, Mapping, Optional, Type

from pydantic import BaseModel, ValidationError

from backend.security.auditor import SecurityAuditor
from backend.security.envelope_signer import (
    CanonicalSerializationError,
    canonical_json_bytes,
    compute_envelope_hash,
)
from shared import PROTOCOL_VERSION
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import (
    M2ProtectedModelUpdate,
    M3AggregatedEdgeSketch,
    M4FlagReport,
    M5BehaviourSketch,
)

# Canonicalized forbidden field names (lowercased, spaces/dots normalized to underscore)
FORBIDDEN_FIELD_KEYS: frozenset[str] = frozenset(
    {
        "account",
        "account_1",
        "src_account",
        "dst_account",
        "account_number",
        "account_id",
        "from_bank",
        "to_bank",
        "bank_id",
        "entity_id",
        "entity_name",
        "name",
        "customer_name",
        "tx_id",
        "transaction_id",
        "amount",
        "amount_paid",
        "amount_received",
        "exact_amount",
        "timestamp",
        "tx_timestamp",
        "exact_timestamp",
        "is_laundering",
        "label",
        "labels",
        "pattern_id",
        "pattern_membership",
        "pattern_type",
        "feature_vector",
        "features",
        "local_features",
        "free_text",
        "notes",
        "description",
        "comment",
        "raw_row",
        "raw_data",
    }
)

BANK_OUTBOUND_SCHEMAS: dict[MessageType, Type[BaseModel]] = {
    MessageType.M2: M2ProtectedModelUpdate,
    MessageType.M3: M3AggregatedEdgeSketch,
    MessageType.M4: M4FlagReport,
}


class EgressViolationError(ValueError):
    """Raised when an outbound message violates Gate 1 fail-closed DLP policy."""

    def __init__(self, rule_violated: str, reason: str) -> None:
        self.rule_violated = rule_violated
        self.reason = reason
        super().__init__(f"[{rule_violated}] {reason}")


def _norm_key(key: str) -> str:
    return key.strip().lower().replace(" ", "_").replace(".", "_").replace("-", "_")


def _reject_non_finite_json_constant(val: str) -> Any:
    raise ValueError(f"Non-finite JSON constant forbidden: {val}")


def _inspect_tensor_structure(
    obj: Any,
    max_dims: int,
    max_elements: int,
    max_abs_value: float,
    depth: int = 0,
) -> int:
    """Validate nested numeric tensor lists for dimension, element count, and finiteness."""
    if depth > max_dims:
        raise EgressViolationError(
            "TENSOR_DIM_EXCEEDED",
            f"Tensor nesting depth {depth} exceeds maximum {max_dims}",
        )
    if isinstance(obj, dict):
        if depth > 0:
            raise EgressViolationError("NESTED_OBJECT_FORBIDDEN", "Unexpected nested dict inside tensor payload")
        total = 0
        for key, val in obj.items():
            if not isinstance(key, str) or _norm_key(key) in FORBIDDEN_FIELD_KEYS:
                raise EgressViolationError("FORBIDDEN_FIELD", f"Forbidden key in tensor payload: {key!r}")
            total += _inspect_tensor_structure(val, max_dims, max_elements - total, max_abs_value, depth + 1)
            if total > max_elements:
                raise EgressViolationError(
                    "TENSOR_SIZE_EXCEEDED",
                    f"Total tensor elements exceed limit {max_elements}",
                )
        return total
    if isinstance(obj, list):
        total = 0
        for item in obj:
            total += _inspect_tensor_structure(item, max_dims, max_elements - total, max_abs_value, depth + 1)
            if total > max_elements:
                raise EgressViolationError(
                    "TENSOR_SIZE_EXCEEDED",
                    f"Total tensor elements exceed limit {max_elements}",
                )
        return total
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        fval = float(obj)
        if math.isnan(fval) or math.isinf(fval):
            raise EgressViolationError("NON_FINITE_VALUE", f"Non-finite tensor value: {obj!r}")
        if abs(fval) > max_abs_value:
            raise EgressViolationError(
                "VALUE_OUT_OF_RANGE",
                f"Tensor element |{fval}| exceeds bound {max_abs_value}",
            )
        return 1
    raise EgressViolationError("INVALID_TENSOR_ELEMENT", f"Unexpected type in tensor payload: {type(obj).__name__}")


def scan_payload_safety(
    payload: Mapping[str, Any],
    max_list_length: int = 256,
    max_tensor_dims: int = 4,
    max_tensor_elements: int = 500_000,
    max_tensor_abs_value: float = 1e6,
) -> None:
    """Recursively scan payload for forbidden fields, nested unknown dicts, non-finite values, and bounds."""
    if not isinstance(payload, Mapping):
        raise EgressViolationError("INVALID_PAYLOAD_TYPE", "Payload must be a mapping")

    def _walk(node: Any, path: str, in_list: bool = False) -> None:
        if isinstance(node, Mapping):
            if path != "":
                raise EgressViolationError(
                    "NESTED_OBJECT_FORBIDDEN",
                    f"Nested object is not permitted in allow-listed payload at '{path}'",
                )
            for k, v in node.items():
                if not isinstance(k, str):
                    raise EgressViolationError("INVALID_KEY_TYPE", f"Non-string key at '{path}'")
                if _norm_key(k) in FORBIDDEN_FIELD_KEYS:
                    raise EgressViolationError(
                        "FORBIDDEN_FIELD",
                        f"Forbidden field '{k}' detected in outbound payload",
                    )
                _walk(v, k, in_list=False)
        elif isinstance(node, (list, tuple)):
            if len(node) > max_list_length:
                raise EgressViolationError(
                    "LIST_LENGTH_EXCEEDED",
                    f"List at '{path}' length {len(node)} exceeds max {max_list_length}",
                )
            for idx, item in enumerate(node):
                if isinstance(item, Mapping):
                    raise EgressViolationError(
                        "NESTED_OBJECT_FORBIDDEN",
                        f"Nested dict inside list at '{path}[{idx}]' is forbidden",
                    )
                _walk(item, f"{path}[{idx}]", in_list=True)
        elif isinstance(node, float):
            if math.isnan(node) or math.isinf(node):
                raise EgressViolationError("NON_FINITE_VALUE", f"Non-finite float at '{path}'")
        elif isinstance(node, str):
            if path in {"src_token", "dst_token", "token"}:
                if node.startswith(("acct|", "entity|")) or any(ch.isspace() for ch in node):
                    raise EgressViolationError(
                        "RAW_TOKEN_INPUT_DETECTED",
                        f"Field '{path}' appears to contain raw/unhashed identifier text",
                    )

    _walk(payload, "")

    # If M2 delta_ref carries serialized JSON tensors, validate tensor dimensions & finiteness.
    delta_ref = payload.get("delta_ref")
    if isinstance(delta_ref, str) and delta_ref.lstrip().startswith(("{", "[")):
        try:
            parsed = json.loads(delta_ref, parse_constant=_reject_non_finite_json_constant)
        except ValueError as exc:
            raise EgressViolationError("INVALID_TENSOR_PAYLOAD", f"Malformed or non-finite delta_ref JSON: {exc}") from exc
        if not isinstance(parsed, dict) or not parsed:
            raise EgressViolationError("INVALID_TENSOR_PAYLOAD", "Serialized delta_ref tensors must be a non-empty JSON object")
        _inspect_tensor_structure(
            parsed,
            max_dims=max_tensor_dims,
            max_elements=max_tensor_elements,
            max_abs_value=max_tensor_abs_value,
        )


class EgressFirewall:
    """Gate 1: Bank-side fail-closed egress firewall (PRD Section 8.8)."""

    def __init__(
        self,
        max_payload_bytes: int = 1_048_576,
        max_list_length: int = 256,
        max_tensor_dims: int = 4,
        max_tensor_elements: int = 500_000,
        max_tensor_abs_value: float = 1e6,
        max_aggregate_count: int = 1_000_000,
        auditor: Optional[SecurityAuditor] = None,
    ) -> None:
        self.max_payload_bytes = max_payload_bytes
        self.max_list_length = max_list_length
        self.max_tensor_dims = max_tensor_dims
        self.max_tensor_elements = max_tensor_elements
        self.max_tensor_abs_value = max_tensor_abs_value
        self.max_aggregate_count = max_aggregate_count
        self._auditor = auditor

    def _reject(
        self,
        envelope: MessageEnvelope,
        rule: str,
        reason: str,
        payload_bytes: int = 0,
    ) -> None:
        if self._auditor is not None:
            try:
                env_hash = compute_envelope_hash(envelope)
            except Exception:
                env_hash = "unhashable"
            self._auditor.log_rejected(
                gate="egress_gate_1",
                sender_bank_id=envelope.sender_bank_id,
                message_type=envelope.message_type.value,
                rule_violated=rule,
                reason=reason,
                payload_bytes=payload_bytes,
                envelope_hash=env_hash,
                recipient_id=envelope.recipient_id,
                channel=envelope.channel.value,
                protocol_version=envelope.protocol_version,
                round_id=envelope.round_id,
                job_id=envelope.job_id,
            )
        raise EgressViolationError(rule, reason)

    def inspect(self, envelope: MessageEnvelope) -> BaseModel:
        """Validate outbound bank envelope and payload; fail closed on any violation."""
        payload_bytes = 0
        try:
            raw_bytes = canonical_json_bytes(envelope.payload)
            payload_bytes = len(raw_bytes)
        except CanonicalSerializationError as exc:
            self._reject(envelope, "NON_CANONICAL_PAYLOAD", str(exc), 0)

        if payload_bytes > self.max_payload_bytes:
            self._reject(
                envelope,
                "PAYLOAD_TOO_LARGE",
                f"Payload size {payload_bytes} bytes exceeds limit {self.max_payload_bytes}",
                payload_bytes,
            )

        if envelope.protocol_version != PROTOCOL_VERSION:
            self._reject(
                envelope,
                "UNSUPPORTED_PROTOCOL_VERSION",
                f"Expected protocol_version={PROTOCOL_VERSION}, got {envelope.protocol_version}",
                payload_bytes,
            )

        if envelope.message_type == MessageType.M5:
            # Also exercise M5BehaviourSketch so the disabled contract is enforced consistently.
            try:
                M5BehaviourSketch()
            except ValueError:
                pass
            self._reject(
                envelope,
                "M5_DISABLED",
                "M5 Behaviour Sketch is disabled in baseline (PRD 8.7)",
                payload_bytes,
            )

        schema_cls = BANK_OUTBOUND_SCHEMAS.get(envelope.message_type)
        if schema_cls is None:
            self._reject(
                envelope,
                "UNAPPROVED_EGRESS_MESSAGE_TYPE",
                f"Message type {envelope.message_type.value} is not allowed on bank egress",
                payload_bytes,
            )

        expected_channel = Channel.CHANNEL_A if envelope.message_type == MessageType.M2 else Channel.CHANNEL_B
        if envelope.channel != expected_channel:
            self._reject(
                envelope,
                "CHANNEL_MESSAGE_MISMATCH",
                f"Message {envelope.message_type.value} requires {expected_channel.value}, got {envelope.channel.value}",
                payload_bytes,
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
            self._reject(envelope, exc.rule_violated, exc.reason, payload_bytes)

        try:
            validated = schema_cls.model_validate(envelope.payload)
        except ValidationError as exc:
            self._reject(
                envelope,
                "SCHEMA_ALLOWLIST_VIOLATION",
                f"Payload failed strict {schema_cls.__name__} allow-list: {exc.errors()}",
                payload_bytes,
            )

        if isinstance(validated, M3AggregatedEdgeSketch):
            if validated.aggregate_count > self.max_aggregate_count:
                self._reject(
                    envelope,
                    "RANGE_LIMIT_EXCEEDED",
                    f"aggregate_count {validated.aggregate_count} exceeds max {self.max_aggregate_count}",
                    payload_bytes,
                )

        if self._auditor is not None:
            self._auditor.log_accepted(
                gate="egress_gate_1",
                envelope=envelope,
                payload_bytes=payload_bytes,
                envelope_hash=compute_envelope_hash(envelope),
            )
        return validated
