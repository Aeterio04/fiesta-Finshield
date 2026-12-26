"""Candidate deployment, M1 broadcast, and 4-bank SHA-256 verification (PRD 11.8)."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from backend.mlops.model_registry import ModelRegistry
from backend.security.auditor import SecurityAuditor
from backend.security.envelope_signer import canonical_json_bytes, compute_payload_hash
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.interfaces.transport import TransportBus
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import M1GlobalModelPackage
from shared.schemas.registry_models import ModelStatus


@dataclass(frozen=True)
class DeploymentBundle:
    """Atomic model + schema + calibration/threshold bundle deployed to all 4 banks."""

    model_version: str
    weights: dict[str, Any]
    checksum_sha256: str
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    calibration_version: Optional[str] = None
    threshold_version: Optional[str] = None
    architecture_id: str = "global_mlp_v1"
    artifact_ref: Optional[str] = None
    parent_model_version: Optional[str] = None


@dataclass(frozen=True)
class DeploymentResult:
    """Outcome of a candidate deployment attempt across all 4 consortium banks."""

    succeeded: bool
    active_version: Optional[str]
    verified_bank_checksums: dict[str, bool]
    rolled_back_on_failure: bool
    error: Optional[str] = None


class ModelDeployer:
    """Registers alias, sends M1, verifies SHA-256 on all 4 clients, and auto-restores on failure."""

    def __init__(
        self,
        registry: ModelRegistry,
        bus: TransportBus,
        auditor: Optional[SecurityAuditor] = None,
        expected_clients: Sequence[str] = ("bank_A", "bank_B", "bank_C", "bank_D"),
    ) -> None:
        self._registry = registry
        self._bus = bus
        self._auditor = auditor
        self._expected_clients = list(expected_clients)
        self._seq = 0

    def deploy(
        self,
        candidate: DeploymentBundle,
        clients: Sequence[Any],
        previous_bundle: Optional[DeploymentBundle] = None,
        job_id: str = "deploy-job",
    ) -> DeploymentResult:
        """Deploy an approved candidate; restore previous alias & bundle on every client if any fails."""
        lineage = self._registry.get_lineage(candidate.model_version)
        if lineage is None:
            raise KeyError(f"Candidate '{candidate.model_version}' is not registered in ModelRegistry")
        if lineage.status != ModelStatus.APPROVED:
            raise ValueError(
                f"Refusing to deploy candidate '{candidate.model_version}' with status={lineage.status.value}"
            )

        computed_sha = hashlib.sha256(canonical_json_bytes(candidate.weights)).hexdigest()
        if computed_sha != lineage.checksum_sha256:
            raise ValueError(
                f"Candidate '{candidate.model_version}' weights SHA-256 != registry checksum"
            )

        # Save previous production alias if present
        prev_prod_record = self._registry.get_version_by_alias("production")
        prev_version = previous_bundle.model_version if previous_bundle else (
            prev_prod_record.model_version if prev_prod_record else None
        )
        if prev_prod_record is not None and prev_prod_record.model_version != candidate.model_version:
            self._registry.set_alias("rollback_candidate", prev_prod_record.model_version)

        # Promote alias to candidate before verification; restore if any bank fails
        self._registry.set_alias("production", candidate.model_version)

        m1 = M1GlobalModelPackage(
            model_version=candidate.model_version,
            architecture_id=candidate.architecture_id,
            feature_schema_version=candidate.feature_schema_version,
            artifact_ref=candidate.artifact_ref or lineage.artifact_ref,
            checksum_sha256=candidate.checksum_sha256,
            calibration_version=candidate.calibration_version,
            threshold_version=candidate.threshold_version,
            parent_model_version=candidate.parent_model_version,
        )
        payload = m1.model_dump(mode="json")
        self._seq += 1
        m1_env = MessageEnvelope(
            protocol_version=PROTOCOL_VERSION,
            sender_bank_id="server",
            recipient_id="all_banks",
            channel=Channel.CHANNEL_A,
            message_type=MessageType.M1,
            job_id=job_id,
            model_version=candidate.model_version,
            feature_schema_version=candidate.feature_schema_version,
            timestamp=datetime.now(timezone.utc),
            nonce=secrets.token_hex(16),
            sequence_number=self._seq,
            payload_hash=compute_payload_hash(payload),
            signature=None,
            payload=payload,
        )
        self._bus.send("global.model", m1_env)

        by_id = {c.bank_id: c for c in clients}
        verified: dict[str, bool] = {}
        failure_reasons: list[str] = []

        for bid in self._expected_clients:
            client = by_id.get(bid)
            if client is None:
                verified[bid] = False
                failure_reasons.append(f"{bid}: missing client")
                continue
            delivered = self._bus.receive("global.model", consumer_id=bid, max_messages=10)
            if not delivered:
                verified[bid] = False
                failure_reasons.append(f"{bid}: M1 not delivered on bus")
                continue
            latest = delivered[-1]
            pkg = M1GlobalModelPackage.model_validate(latest.payload)
            try:
                ok = bool(
                    client.receive_m1_bundle(
                        model_version=pkg.model_version,
                        weights=candidate.weights,
                        expected_checksum_sha256=pkg.checksum_sha256,
                        feature_schema_version=pkg.feature_schema_version,
                        calibration_version=pkg.calibration_version,
                        threshold_version=pkg.threshold_version,
                    )
                )
            except Exception as exc:
                ok = False
                failure_reasons.append(f"{bid}: {exc}")
            verified[bid] = ok
            if not ok:
                failure_reasons.append(f"{bid}: SHA-256 or schema verification failed")

        if all(verified.values()):
            self._registry.record_deployment(candidate.model_version, verified)
            if self._auditor is not None:
                self._auditor.log_accepted("deployment", m1_env, len(canonical_json_bytes(payload)), "m1_deploy")
            return DeploymentResult(
                succeeded=True,
                active_version=candidate.model_version,
                verified_bank_checksums=verified,
                rolled_back_on_failure=False,
            )

        # Any failure -> restore previous production alias and bundle on EVERY client
        if prev_version is not None:
            self._registry.set_alias("production", prev_version)
            if previous_bundle is not None:
                for bid in self._expected_clients:
                    client = by_id.get(bid)
                    if client is not None:
                        client.receive_m1_bundle(
                            model_version=previous_bundle.model_version,
                            weights=previous_bundle.weights,
                            expected_checksum_sha256=previous_bundle.checksum_sha256,
                            feature_schema_version=previous_bundle.feature_schema_version,
                            calibration_version=previous_bundle.calibration_version,
                            threshold_version=previous_bundle.threshold_version,
                        )
        if self._auditor is not None:
            self._auditor.log_rejected(
                gate="deployment",
                sender_bank_id="server",
                message_type=MessageType.M1.value,
                rule_violated="DEPLOYMENT_CHECKSUM_FAILED",
                reason="; ".join(failure_reasons),
                payload_bytes=len(canonical_json_bytes(payload)),
                envelope_hash=m1_env.payload_hash,
            )
        return DeploymentResult(
            succeeded=False,
            active_version=prev_version,
            verified_bank_checksums=verified,
            rolled_back_on_failure=True,
            error="; ".join(failure_reasons),
        )
