"""Append-only metadata-only security audit log sink (PRD 8.14)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from shared.schemas.envelopes import MessageEnvelope, QuarantineRecord


FORBIDDEN_AUDIT_KEYS = {
    "payload",
    "raw_payload",
    "raw_row",
    "account",
    "account_number",
    "src_account",
    "dst_account",
    "entity_id",
    "entity_name",
    "private_key",
    "hmac_key",
    "hmac_key_hex",
    "secret",
    "delta_ref",
}


class SecurityAuditor:
    """Writes append-only metadata-only JSONL records to artifacts/audit/audit.log."""

    def __init__(self, log_path: Optional[Path | str] = None) -> None:
        self._log_path = Path(log_path) if log_path is not None else Path("artifacts/audit/audit.log")
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def log_path(self) -> Path:
        return self._log_path

    def _append_record(self, record: Mapping[str, Any]) -> dict[str, Any]:
        for key in record:
            if key.lower() in FORBIDDEN_AUDIT_KEYS:
                raise ValueError(f"Refusing to write forbidden key '{key}' to security audit log")
        entry = dict(record)
        line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with self._log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return entry

    def log_accepted(
        self,
        gate: str,
        envelope: MessageEnvelope,
        payload_bytes: int,
        envelope_hash: str,
    ) -> dict[str, Any]:
        """Record metadata-only acceptance event."""
        return self._append_record(
            {
                "event_id": str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "gate": gate,
                "outcome": "accepted",
                "sender_bank_id": envelope.sender_bank_id,
                "recipient_id": envelope.recipient_id,
                "message_type": envelope.message_type.value,
                "channel": envelope.channel.value,
                "protocol_version": envelope.protocol_version,
                "round_id": envelope.round_id,
                "job_id": envelope.job_id,
                "model_version": envelope.model_version,
                "feature_schema_version": envelope.feature_schema_version,
                "key_version": envelope.key_version,
                "token_period_id": envelope.token_period_id,
                "payload_bytes": int(payload_bytes),
                "approved_field_names": sorted(envelope.payload.keys()),
                "envelope_hash": envelope_hash,
                "rule_violated": None,
                "reason": None,
            }
        )

    def log_rejected(
        self,
        gate: str,
        sender_bank_id: str,
        message_type: Optional[str],
        rule_violated: str,
        reason: str,
        payload_bytes: int,
        envelope_hash: str,
        recipient_id: Optional[str] = None,
        channel: Optional[str] = None,
        protocol_version: Optional[str] = None,
        round_id: Optional[str] = None,
        job_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Record metadata-only rejection event (never logs raw payload)."""
        return self._append_record(
            {
                "event_id": str(uuid.uuid4()),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "gate": gate,
                "outcome": "rejected",
                "sender_bank_id": sender_bank_id,
                "recipient_id": recipient_id,
                "message_type": message_type,
                "channel": channel,
                "protocol_version": protocol_version,
                "round_id": round_id,
                "job_id": job_id,
                "payload_bytes": int(payload_bytes),
                "envelope_hash": envelope_hash,
                "rule_violated": rule_violated,
                "reason": reason,
            }
        )

    def log_quarantine(self, record: QuarantineRecord) -> dict[str, Any]:
        """Record a Gate 2 QuarantineRecord into the append-only audit log."""
        return self.log_rejected(
            gate="ingress_quarantine",
            sender_bank_id=record.sender_bank_id,
            message_type=record.message_type,
            rule_violated=record.rule_violated,
            reason=record.reason,
            payload_bytes=record.byte_count,
            envelope_hash=record.envelope_hash,
        )

    def read_events(self) -> list[dict[str, Any]]:
        """Read all recorded JSONL audit events."""
        if not self._log_path.is_file():
            return []
        events: list[dict[str, Any]] = []
        for line in self._log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
        return events
