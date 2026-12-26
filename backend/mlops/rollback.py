"""Atomic rollback of Global MLP + feature schema + calibration + thresholds (PRD 11.9)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence

from backend.mlops.deployment import DeploymentBundle
from backend.mlops.model_registry import ModelRegistry
from backend.security.auditor import SecurityAuditor
from backend.security.envelope_signer import canonical_json_bytes
from shared.schemas.registry_models import RollbackEvent


class RollbackError(RuntimeError):
    """Raised when an atomic rollback cannot complete cleanly on all 4 banks."""


class RollbackManager:
    """Restores prior Global MLP, feature schema, calibration and thresholds atomically."""

    def __init__(
        self,
        registry: ModelRegistry,
        auditor: SecurityAuditor,
        expected_clients: Sequence[str] = ("bank_A", "bank_B", "bank_C", "bank_D"),
    ) -> None:
        self._registry = registry
        self._auditor = auditor
        self._expected_clients = list(expected_clients)

    def execute_rollback(
        self,
        from_version: str,
        target_bundle: DeploymentBundle,
        clients: Sequence[Any],
        reason: str,
    ) -> RollbackEvent:
        """Atomically restore target_bundle on registry and all 4 clients; fail on partial rollback."""
        if not target_bundle.feature_schema_version or not target_bundle.calibration_version or not target_bundle.threshold_version:
            raise RollbackError(
                "Target rollback bundle must include feature_schema_version, calibration_version, and threshold_version"
            )

        computed_sha = hashlib.sha256(canonical_json_bytes(target_bundle.weights)).hexdigest()
        if computed_sha != target_bundle.checksum_sha256:
            raise RollbackError(
                f"Target rollback checksum mismatch for {target_bundle.model_version}: "
                f"expected {target_bundle.checksum_sha256}, computed {computed_sha}"
            )

        by_id = {c.bank_id: c for c in clients}
        missing = [bid for bid in self._expected_clients if bid not in by_id]
        if missing:
            raise RollbackError(f"Partial rollback prevented: missing clients {missing}")

        verified_checksums: dict[str, bool] = {}
        for bid in self._expected_clients:
            client = by_id[bid]
            try:
                ok = bool(
                    client.receive_m1_bundle(
                        model_version=target_bundle.model_version,
                        weights=target_bundle.weights,
                        expected_checksum_sha256=target_bundle.checksum_sha256,
                        feature_schema_version=target_bundle.feature_schema_version,
                        calibration_version=target_bundle.calibration_version,
                        threshold_version=target_bundle.threshold_version,
                    )
                )
            except Exception:
                ok = False
            verified_checksums[bid] = ok

        if not all(verified_checksums.values()):
            self._auditor.log_rejected(
                gate="rollback_incident",
                sender_bank_id="server",
                message_type="M1",
                rule_violated="PARTIAL_ROLLBACK_FAILURE",
                reason=f"Rollback from {from_version} to {target_bundle.model_version} failed checksum verification: {verified_checksums}",
                payload_bytes=0,
                envelope_hash=target_bundle.checksum_sha256,
            )
            raise RollbackError(
                f"Partial rollback failure restoring {target_bundle.model_version}: {verified_checksums}"
            )

        event = RollbackEvent(
            rollback_id=f"rb-{uuid.uuid4().hex[:12]}",
            from_version=from_version,
            to_version=target_bundle.model_version,
            restored_feature_schema_version=target_bundle.feature_schema_version,
            restored_calibration_version=target_bundle.calibration_version,
            verified_bank_checksums=verified_checksums,
            reason=reason,
            triggered_at=datetime.now(timezone.utc),
        )
        self._registry.record_rollback(event)

        self._auditor.log_rejected(
            gate="rollback_incident",
            sender_bank_id="server",
            message_type="M1",
            rule_violated="MODEL_ROLLBACK_EXECUTED",
            reason=f"Rolled back {from_version} -> {target_bundle.model_version}: {reason}",
            payload_bytes=0,
            envelope_hash=target_bundle.checksum_sha256,
        )
        return event
