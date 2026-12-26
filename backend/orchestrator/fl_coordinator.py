"""Synchronous inner FedAvg round coordinator over TransportBus (PRD 8.6, 8.9, 11.6)."""

from __future__ import annotations

import hashlib
import json
import math
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from backend.security.auditor import SecurityAuditor
from backend.security.envelope_signer import canonical_json_bytes, compute_payload_hash
from backend.security.ingress_validator import IngressValidationError, IngressValidator
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.interfaces.bank_client import BankClient
from shared.interfaces.transport import TransportBus
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import M1GlobalModelPackage, M2ProtectedModelUpdate, SampleWeightPolicy


class RoundAbortedError(RuntimeError):
    """Raised when a synchronous FL round is aborted due to missing/invalid client updates."""


@dataclass(frozen=True)
class RoundManifest:
    """Audit record of one completed synchronous inner FL round."""

    job_id: str
    round_id: str
    model_version: str
    next_model_version: str
    feature_schema_version: str
    participating_clients: list[str]
    effective_sample_weights: dict[str, float]
    sample_weight_policy: str
    m1_checksum_sha256: str
    new_weights_checksum_sha256: str
    aggregator_metadata: dict[str, Any]


def _shape_signature(tensor: Any) -> tuple[int, ...]:
    """Return nested list shape signature; raises ValueError on ragged or non-finite values."""
    if isinstance(tensor, (int, float)) and not isinstance(tensor, bool):
        f = float(tensor)
        if math.isnan(f) or math.isinf(f):
            raise ValueError(f"Non-finite weight value: {tensor!r}")
        return ()
    if isinstance(tensor, list):
        if not tensor:
            return (0,)
        first_shape = _shape_signature(tensor[0])
        for item in tensor[1:]:
            if _shape_signature(item) != first_shape:
                raise ValueError("Ragged tensor dimensions detected")
        return (len(tensor),) + first_shape
    raise ValueError(f"Unsupported tensor element type: {type(tensor).__name__}")


def serialize_weights_for_m2(weights: Mapping[str, Any]) -> str:
    """Serialize tensor dict into deterministic canonical JSON string for M2ProtectedModelUpdate.delta_ref."""
    return canonical_json_bytes(dict(weights)).decode("utf-8")


def deserialize_weights_from_m2(delta_ref: str) -> dict[str, Any]:
    """Parse canonical JSON tensor dict from M2 delta_ref, rejecting NaN/Infinity."""
    def _bad_const(val: str) -> Any:
        raise ValueError(f"Non-finite constant in tensor payload: {val}")

    parsed = json.loads(delta_ref, parse_constant=_bad_const)
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("delta_ref must decode to a non-empty tensor dict")
    return parsed


def verify_m1_envelope_checksum(
    envelope: MessageEnvelope,
    received_weights: Mapping[str, Any],
) -> M1GlobalModelPackage:
    """Client-side verification of server-originated M1 package via payload_hash & artifact checksum (PRD 8.6)."""
    if envelope.message_type != MessageType.M1 or envelope.sender_bank_id != "server":
        raise ValueError("Invalid M1 envelope origin/type")
    expected_payload_hash = compute_payload_hash(envelope.payload)
    if envelope.payload_hash != expected_payload_hash:
        raise ValueError("M1 envelope payload_hash mismatch")
    pkg = M1GlobalModelPackage.model_validate(envelope.payload)
    actual_weights_sha = hashlib.sha256(canonical_json_bytes(dict(received_weights))).hexdigest()
    if actual_weights_sha != pkg.checksum_sha256:
        raise ValueError(
            f"M1 global weights checksum mismatch: expected {pkg.checksum_sha256}, got {actual_weights_sha}"
        )
    return pkg


class FLCoordinator:
    """Coordinates synchronous 4-bank inner FedAvg rounds over TransportBus + Gate 2."""

    def __init__(
        self,
        bus: TransportBus,
        ingress_validator: IngressValidator,
        aggregator: AggregatorStrategy,
        expected_clients: Sequence[str] = ("bank_A", "bank_B", "bank_C", "bank_D"),
        auditor: Optional[SecurityAuditor] = None,
    ) -> None:
        self._bus = bus
        self._ingress = ingress_validator
        self._aggregator = aggregator
        self._expected_clients = list(expected_clients)
        self._auditor = auditor

    def broadcast_m1(
        self,
        global_weights: Mapping[str, Any],
        model_version: str,
        next_model_version: str,
        job_id: str,
        round_id: str,
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        architecture_id: str = "global_mlp_v1",
        artifact_ref: Optional[str] = None,
        parent_model_version: Optional[str] = None,
        sequence_number: int = 1,
    ) -> tuple[MessageEnvelope, str]:
        """Broadcast server-originated M1 package (authenticated by checksum, not bank signature)."""
        del next_model_version
        checksum = hashlib.sha256(canonical_json_bytes(dict(global_weights))).hexdigest()
        m1 = M1GlobalModelPackage(
            model_version=model_version,
            architecture_id=architecture_id,
            feature_schema_version=feature_schema_version,
            artifact_ref=artifact_ref or f"inmem://global_mlp/{model_version}",
            checksum_sha256=checksum,
            parent_model_version=parent_model_version,
        )
        payload = m1.model_dump(mode="json")
        env = MessageEnvelope(
            protocol_version=PROTOCOL_VERSION,
            sender_bank_id="server",
            recipient_id="all_banks",
            channel=Channel.CHANNEL_A,
            message_type=MessageType.M1,
            round_id=round_id,
            job_id=job_id,
            model_version=model_version,
            feature_schema_version=feature_schema_version,
            timestamp=datetime.now(timezone.utc),
            nonce=secrets.token_hex(16),
            sequence_number=sequence_number,
            payload_hash=compute_payload_hash(payload),
            signature=None,  # Server-originated M1 uses checksum per PRD 8.6
            payload=payload,
        )
        self._bus.send("global.model", env)
        return env, checksum

    def run_round(
        self,
        clients: Sequence[BankClient],
        global_weights: Mapping[str, Any],
        job_id: str,
        round_id: str,
        model_version: str,
        next_model_version: str,
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        round_config: Optional[Mapping[str, Any]] = None,
        m1_sequence_number: int = 1,
    ) -> tuple[dict[str, Any], RoundManifest]:
        """Execute one synchronous inner FedAvg round across all expected clients."""
        expected_shapes = {k: _shape_signature(v) for k, v in global_weights.items()}

        # Configure validator context for this exact round
        self._ingress.expected_round_id = round_id
        self._ingress.expected_model_version = model_version
        self._ingress.expected_feature_schema_version = feature_schema_version

        m1_env, m1_checksum = self.broadcast_m1(
            global_weights=global_weights,
            model_version=model_version,
            next_model_version=next_model_version,
            job_id=job_id,
            round_id=round_id,
            feature_schema_version=feature_schema_version,
            sequence_number=m1_sequence_number,
        )

        # Clients verify M1 checksum and submit M2 updates over bus
        cfg = dict(round_config or {})
        cfg.update(
            {
                "job_id": job_id,
                "round_id": round_id,
                "model_version": model_version,
                "feature_schema_version": feature_schema_version,
                "m1_checksum_sha256": m1_checksum,
            }
        )

        # Let each client consume M1 from global.model to verify delivery & checksum
        for client in clients:
            delivered = self._bus.receive("global.model", consumer_id=client.bank_id, max_messages=10)
            if not delivered:
                raise RoundAbortedError(
                    f"Round {round_id} aborted: client '{client.bank_id}' did not receive M1 broadcast"
                )
            verify_m1_envelope_checksum(delivered[-1], global_weights)
            m2_env = client.get_update(dict(global_weights), cfg)
            self._bus.send("ingress.updates", m2_env)

        # Server consumes ingress.updates and validates all envelopes through Gate 2
        incoming = self._bus.receive("ingress.updates", consumer_id="server", max_messages=100)
        validated_updates: dict[str, dict[str, Any]] = {}
        effective_weights: dict[str, float] = {}
        weight_policies: set[str] = set()

        for env in incoming:
            try:
                accepted_env, payload_model = self._ingress.validate(
                    env, authenticated_peer_id=env.sender_bank_id
                )
            except IngressValidationError as exc:
                raise RoundAbortedError(
                    f"Round {round_id} aborted: Gate 2 rejected update from '{env.sender_bank_id}' "
                    f"([{exc.rule_violated}] {exc.reason})"
                ) from exc

            if not isinstance(payload_model, M2ProtectedModelUpdate):
                raise RoundAbortedError(f"Round {round_id} aborted: unexpected payload type")

            bank_id = accepted_env.sender_bank_id
            if bank_id in validated_updates:
                raise RoundAbortedError(f"Round {round_id} aborted: duplicate update from {bank_id}")

            try:
                delta_tensors = deserialize_weights_from_m2(payload_model.delta_ref)
            except Exception as exc:
                raise RoundAbortedError(f"Round {round_id} aborted: invalid tensor delta from {bank_id}: {exc}") from exc

            if set(delta_tensors.keys()) != set(expected_shapes.keys()):
                raise RoundAbortedError(
                    f"Round {round_id} aborted: tensor layer names mismatch from {bank_id}"
                )
            for layer_name, expected_shape in expected_shapes.items():
                try:
                    actual_shape = _shape_signature(delta_tensors[layer_name])
                except ValueError as exc:
                    raise RoundAbortedError(
                        f"Round {round_id} aborted: invalid tensor from {bank_id} layer '{layer_name}': {exc}"
                    ) from exc
                if actual_shape != expected_shape:
                    raise RoundAbortedError(
                        f"Round {round_id} aborted: shape mismatch on '{layer_name}' from {bank_id}: "
                        f"expected {expected_shape}, got {actual_shape}"
                    )

            validated_updates[bank_id] = delta_tensors
            effective_weights[bank_id] = float(payload_model.effective_sample_weight)
            weight_policies.add(payload_model.sample_weight_policy.value)

        missing = [b for b in self._expected_clients if b not in validated_updates]
        if missing:
            raise RoundAbortedError(
                f"Round {round_id} aborted: missing required client updates: {missing}"
            )

        ordered_updates = [validated_updates[b] for b in self._expected_clients]
        new_weights, agg_meta = self._aggregator.aggregate(
            dict(global_weights),
            ordered_updates,
            effective_weights,
            cfg,
        )
        new_checksum = hashlib.sha256(canonical_json_bytes(new_weights)).hexdigest()
        policy_str = ",".join(sorted(weight_policies)) if weight_policies else SampleWeightPolicy.BUCKETED.value

        manifest = RoundManifest(
            job_id=job_id,
            round_id=round_id,
            model_version=model_version,
            next_model_version=next_model_version,
            feature_schema_version=feature_schema_version,
            participating_clients=list(self._expected_clients),
            effective_sample_weights=effective_weights,
            sample_weight_policy=policy_str,
            m1_checksum_sha256=m1_checksum,
            new_weights_checksum_sha256=new_checksum,
            aggregator_metadata=dict(agg_meta),
        )
        return new_weights, manifest
