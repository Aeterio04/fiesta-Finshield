"""End-to-end unit tests for BE-2 FLCoordinator over real InProcessBus, signer, and both gates."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.orchestrator.fl_coordinator import (
    FLCoordinator,
    RoundAbortedError,
    serialize_weights_for_m2,
)
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.envelope_signer import sign_envelope
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.interfaces.bank_client import BankClient
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import M6CrossBankHint


class DummyAggregator(AggregatorStrategy):
    """Test double implementing AggregatorStrategy with weighted averaging."""

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        del config
        total_w = sum(sample_weights.values())
        ordered_weights = list(sample_weights.values())
        new_weights: dict[str, Any] = {}
        for layer, base_vals in global_weights.items():
            updated = []
            for idx, bval in enumerate(base_vals):
                delta_avg = sum(
                    client_updates[c_idx][layer][idx] * ordered_weights[c_idx]
                    for c_idx in range(len(client_updates))
                ) / total_w
                updated.append(round(bval + delta_avg, 8))
            new_weights[layer] = updated
        return new_weights, {"total_effective_weight": total_w, "client_count": len(client_updates)}


class DummyBankClient(BankClient):
    """Test double implementing BankClient with real Gate 1 + Ed25519 signing."""

    def __init__(
        self,
        bank_id: str,
        private_key: ed25519.Ed25519PrivateKey,
        egress: EgressFirewall,
        effective_weight: float = 50000.0,
        override_delta: dict[str, Any] | None = None,
        override_model_version: str | None = None,
    ) -> None:
        self._bank_id = bank_id
        self._private_key = private_key
        self._egress = egress
        self._effective_weight = effective_weight
        self._override_delta = override_delta
        self._override_model_version = override_model_version
        self._seq = 0

    @property
    def bank_id(self) -> str:
        return self._bank_id

    def get_update(self, global_weights: dict[str, Any], config: dict[str, Any]) -> MessageEnvelope:
        self._seq += 1
        delta = self._override_delta or {
            k: [0.01 for _ in v] for k, v in global_weights.items()
        }
        model_ver = self._override_model_version or config["model_version"]
        payload = {
            "round_id": config["round_id"],
            "job_id": config["job_id"],
            "model_version": model_ver,
            "feature_schema_version": config["feature_schema_version"],
            "privacy_mode": "P2",
            "update_clip_norm": 1.0,
            "effective_sample_weight": self._effective_weight,
            "sample_weight_policy": "bucketed",
            "delta_ref": serialize_weights_for_m2(delta),
            "is_masked_p3": False,
            "record_dp_epsilon": 2.0,
        }
        env = sign_envelope(
            {
                "protocol_version": PROTOCOL_VERSION,
                "sender_bank_id": self._bank_id,
                "recipient_id": "server",
                "channel": Channel.CHANNEL_A,
                "message_type": MessageType.M2,
                "round_id": config["round_id"],
                "job_id": config["job_id"],
                "model_version": model_ver,
                "feature_schema_version": config["feature_schema_version"],
                "timestamp": datetime.now(timezone.utc),
                "nonce": secrets.token_hex(16),
                "sequence_number": self._seq,
                "payload": payload,
            },
            self._private_key,
        )
        self._egress.inspect(env)
        return env

    def report_flags(self, period: str) -> list[MessageEnvelope]:
        return []

    def report_edges(self, period: str) -> list[MessageEnvelope]:
        return []

    def apply_server_features(self, hints: list[M6CrossBankHint]) -> None:
        return None

    def validate(self, global_weights: dict[str, Any], model_version: str) -> dict[str, float]:
        return {"pr_auc": 0.35, "recall": 0.60, "fpr": 0.02, "val_positives": 30.0}

    def get_data_quality_summary(self, period: str) -> dict[str, Any]:
        return {"row_count": 1000, "positive_count": 30}


def _setup_consortium(tmp_path: Path):
    bank_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    registry = ServerPublicKeyRegistry(server_pubkeys_dir=tmp_path / "server_pubkeys")
    priv_keys: dict[str, ed25519.Ed25519PrivateKey] = {}
    for bid in bank_ids:
        priv = ed25519.Ed25519PrivateKey.generate()
        priv_keys[bid] = priv
        registry.register_key(bid, priv.public_key())

    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=registry, replay_cache=ReplayCache(), auditor=auditor)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(bank_ids)
    coordinator = FLCoordinator(
        bus=bus,
        ingress_validator=ingress,
        aggregator=DummyAggregator(),
        expected_clients=bank_ids,
        auditor=auditor,
    )
    return bank_ids, priv_keys, egress, coordinator, auditor


def test_fl_coordinator_end_to_end_4_banks_over_real_bus_and_gates(tmp_path: Path) -> None:
    bank_ids, priv_keys, egress, coordinator, auditor = _setup_consortium(tmp_path)
    clients = [
        DummyBankClient(bid, priv_keys[bid], egress, effective_weight=50000.0 * (idx + 1))
        for idx, bid in enumerate(bank_ids)
    ]
    global_weights = {"layer0.weight": [0.1, 0.2, 0.3], "layer0.bias": [0.0]}

    new_weights, manifest = coordinator.run_round(
        clients=clients,
        global_weights=global_weights,
        job_id="job-001",
        round_id="round-001",
        model_version="v0.1.0",
        next_model_version="v0.2.0",
    )
    assert manifest.participating_clients == bank_ids
    assert manifest.sample_weight_policy == "bucketed"
    assert manifest.effective_sample_weights["bank_A"] == 50000.0
    assert manifest.effective_sample_weights["bank_D"] == 200000.0
    assert new_weights["layer0.weight"] == [0.11, 0.21, 0.31]
    assert len(auditor.read_events()) == 8  # 4 Gate 1 accepts + 4 Gate 2 accepts


def test_fl_coordinator_aborts_on_missing_client(tmp_path: Path) -> None:
    bank_ids, priv_keys, egress, coordinator, _ = _setup_consortium(tmp_path)
    clients = [DummyBankClient(bid, priv_keys[bid], egress) for bid in bank_ids[:3]]  # Missing bank_D

    with pytest.raises(RoundAbortedError, match="missing required client updates.*bank_D"):
        coordinator.run_round(
            clients=clients,
            global_weights={"w": [0.1, 0.2]},
            job_id="job-001",
            round_id="round-001",
            model_version="v0.1.0",
            next_model_version="v0.2.0",
        )


def test_fl_coordinator_aborts_on_shape_and_version_mismatch(tmp_path: Path) -> None:
    bank_ids, priv_keys, egress, coordinator, _ = _setup_consortium(tmp_path)
    clients = [DummyBankClient(bid, priv_keys[bid], egress) for bid in bank_ids]
    clients[2] = DummyBankClient(
        "bank_C", priv_keys["bank_C"], egress, override_delta={"w": [0.01]}  # Wrong shape
    )

    with pytest.raises(RoundAbortedError, match="shape mismatch"):
        coordinator.run_round(
            clients=clients,
            global_weights={"w": [0.1, 0.2]},
            job_id="job-001",
            round_id="round-001",
            model_version="v0.1.0",
            next_model_version="v0.2.0",
        )

    # Version mismatch fails Gate 2 inside coordinator (use fresh consortium so sequence numbers start clean)
    bank_ids2, priv_keys2, egress2, coordinator2, _ = _setup_consortium(tmp_path / "run2")
    clients2 = [DummyBankClient(bid, priv_keys2[bid], egress2) for bid in bank_ids2]
    clients2[2] = DummyBankClient(
        "bank_C", priv_keys2["bank_C"], egress2, override_model_version="v9.9.9"
    )
    with pytest.raises(RoundAbortedError, match="MODEL_VERSION_MISMATCH"):
        coordinator2.run_round(
            clients=clients2,
            global_weights={"w": [0.1, 0.2]},
            job_id="job-002",
            round_id="round-002",
            model_version="v0.1.0",
            next_model_version="v0.2.0",
        )
