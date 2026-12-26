"""Deterministic <15s live federated + Channel B demo cycle trigger (Sprint Plan 3.3).

Every click runs in a completely isolated namespace (ReplayCache, ReleaseGate,
sequence numbers, audit log, and non-production evaluation context) so repeated
clicks never hit replay or rate-limit rejections and never mutate the production alias.
All Day 1-2 security checks (Ed25519 signatures, Gate 1, Gate 2, k >= 2) remain enabled.
"""

from __future__ import annotations

import secrets
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

import fakeredis
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.graph.graph_store import NetworkXGraphStore
from backend.graph.release_gate import ChannelBReleaseGate
from backend.mlops.model_registry import ModelRegistry, compute_weights_sha256
from backend.mlops.promotion_gates import PromotionGateEvaluator
from backend.orchestrator.fl_coordinator import FLCoordinator
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall, EgressViolationError
from backend.security.envelope_signer import sign_envelope
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.interfaces.aggregator import AggregatorStrategy
from shared.schemas.envelopes import Channel, MessageType
from shared.schemas.messages import M3AggregatedEdgeSketch, M4FlagReport


class _DemoFedAvg(AggregatorStrategy):
    """Deterministic sample-weighted FedAvg for the isolated live demo mini-batch."""

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        del config
        total_w = sum(sample_weights.values())
        ws = list(sample_weights.values())
        new_weights: dict[str, Any] = {}
        for layer, base in global_weights.items():
            new_weights[layer] = [
                round(
                    base[i]
                    + sum(client_updates[c][layer][i] * ws[c] for c in range(len(client_updates))) / total_w,
                    8,
                )
                for i in range(len(base))
            ]
        return new_weights, {"aggregator": "demo_fedavg", "clients": len(client_updates)}


@dataclass(frozen=True)
class DemoCycleResult:
    """Metadata-only outcome of one deterministic live demo cycle."""

    run_id: str
    duration_seconds: float
    rounds_completed: int
    new_weights_checksum: str
    egress_block_rule: str
    k_release_status: str
    corroboration_band: str
    gate_decision: str
    gate_checks_summary: list[dict[str, Any]]
    audit_entries: list[dict[str, Any]]
    firewall_rejections: list[dict[str, Any]]
    production_alias_untouched: bool


def run_demo_cycle(
    audit_dir: Optional[Path | str] = None,
    production_registry: Optional[ModelRegistry] = None,
    config_path: Path | str = "configs/mlops_schedule.yaml",
) -> DemoCycleResult:
    """Execute 2 inner FedAvg rounds, 1 raw-field egress block, 1 k>=2 hint release, and 1 gate check."""
    t_start = time.perf_counter()
    run_id = f"demo-{uuid.uuid4().hex[:12]}"
    prod_before = None
    if production_registry is not None:
        rec = production_registry.get_version_by_alias("production")
        prod_before = rec.model_version if rec else None

    bank_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    # Isolated per-click in-memory Redis & namespace so repeated clicks never collide
    isolated_redis = fakeredis.FakeRedis(decode_responses=True)
    replay_cache = ReplayCache(redis_client=isolated_redis, namespace=f"finshield:{run_id}:replay")
    key_registry = ServerPublicKeyRegistry()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        log_path = (Path(audit_dir) / f"{run_id}.log") if audit_dir else (tmp_path / f"{run_id}.log")
        auditor = SecurityAuditor(log_path=log_path)
        egress = EgressFirewall(auditor=auditor)
        ingress = IngressValidator(key_registry=key_registry, replay_cache=replay_cache, auditor=auditor)
        bus = InProcessBus()
        bus.configure_default_consortium_acls(bank_ids)

        # Deterministic per-run HMAC secret & signing keys (ephemeral in memory, never logged)
        hmac_secret = b"finshield-demo-fixed-hmac-32byte"
        tokenizer = HmacTokenizer(hmac_key=hmac_secret, key_version="v1")

        # Fixed deterministic deltas per bank so outcomes are identical across clicks
        deltas_by_bank = {
            "bank_A": {"w": [0.01, -0.01], "b": [0.002]},
            "bank_B": {"w": [0.02, -0.01], "b": [0.004]},
            "bank_C": {"w": [0.01, -0.02], "b": [0.002]},
            "bank_D": {"w": [0.02, -0.02], "b": [0.004]},
        }

        priv_keys: dict[str, ed25519.Ed25519PrivateKey] = {}
        clients: list[FinShieldBankNode] = []
        demo_rows_by_bank: dict[str, list[dict[str, Any]]] = {
            "bank_A": [
                {
                    "timestamp": datetime(2022, 9, 7, 1, 0, tzinfo=timezone.utc),
                    "from_bank": "1",
                    "src_account": "DEMO_SYN_SRC_A1",
                    "to_bank": "2",
                    "dst_account": "DEMO_SYN_DST_B1",
                    "amount_paid": 25000.0,
                    "payment_currency": "US Dollar",
                    "amount_received": 25000.0,
                    "receiving_currency": "US Dollar",
                    "is_laundering": 1,
                    "flagged": True,
                    "flag_target_bank": "2",
                    "flag_target_account": "DEMO_SYN_DST_B1",
                }
            ],
            "bank_B": [
                {
                    "timestamp": datetime(2022, 9, 7, 2, 0, tzinfo=timezone.utc),
                    "from_bank": "2",
                    "src_account": "DEMO_SYN_DST_B1",
                    "to_bank": "1",
                    "dst_account": "DEMO_SYN_SRC_A1",
                    "amount_paid": 24000.0,
                    "payment_currency": "US Dollar",
                    "amount_received": 24000.0,
                    "receiving_currency": "US Dollar",
                    "is_laundering": 1,
                    "flagged": True,
                }
            ],
            "bank_C": [],
            "bank_D": [],
        }

        for idx, bid in enumerate(bank_ids):
            priv = ed25519.Ed25519PrivateKey.generate()
            priv_keys[bid] = priv
            key_registry.register_key(bid, priv.public_key())

            def _make_trainer(b_id: str, weight: float):
                def _train(gw: dict[str, Any], cfg: dict[str, Any]):
                    del gw, cfg
                    return deltas_by_bank[b_id], {
                        "effective_sample_weight": weight,
                        "privacy_mode": "P2",
                        "record_dp_epsilon": 4.5,
                    }
                return _train

            clients.append(
                FinShieldBankNode(
                    bank_id=bid,
                    signing_private_key=priv,
                    tokenizer=tokenizer,
                    egress_firewall=egress,
                    trainer_fn=_make_trainer(bid, 50000.0 * (idx + 1)),
                    local_rows=demo_rows_by_bank[bid],
                )
            )

        # 1. Two deterministic inner FedAvg rounds over real bus & Gate 1/2
        coordinator = FLCoordinator(
            bus=bus,
            ingress_validator=ingress,
            aggregator=_DemoFedAvg(),
            expected_clients=bank_ids,
            auditor=auditor,
        )
        curr_weights: dict[str, Any] = {"w": [0.1, 0.2], "b": [0.0]}
        for r_idx in (1, 2):
            curr_weights, _ = coordinator.run_round(
                clients=clients,
                global_weights=curr_weights,
                job_id=f"{run_id}-job",
                round_id=f"{run_id}-r{r_idx}",
                model_version="v0.demo.0",
                next_model_version=f"v0.demo.{r_idx}",
                feature_schema_version=FEATURE_SCHEMA_VERSION,
                m1_sequence_number=r_idx,
            )
        new_weights_checksum = compute_weights_sha256(curr_weights)

        # 2. Intentional raw-field egress block at Gate 1 (never reaches bus)
        blocked_rule = "NONE"
        bad_env = sign_envelope(
            {
                "protocol_version": PROTOCOL_VERSION,
                "sender_bank_id": "bank_A",
                "recipient_id": "server",
                "channel": Channel.CHANNEL_B,
                "message_type": MessageType.M4,
                "timestamp": datetime.now(timezone.utc),
                "nonce": secrets.token_hex(16),
                "sequence_number": 99,
                "key_version": "v1",
                "token_period_id": "2022-09-P1",
                "payload": {
                    "token": tokenizer.tokenize_account("2", "DEMO_SYN_DST_B1", "2022-09-P1"),
                    "token_namespace": "acct",
                    "risk_band": "high",
                    "typology_category": "CYCLE",
                    "coarse_reporting_period": "2022-09-07",
                    "expiry_bucket": "2022-09-14T00_to_06",
                    "key_version": "v1",
                    "token_period_id": "2022-09-P1",
                    "src_account": "FORBIDDEN_RAW_ACCOUNT_DEMO",
                },
            },
            priv_keys["bank_A"],
        )
        try:
            egress.inspect(bad_env)
        except EgressViolationError as exc:
            blocked_rule = exc.rule_violated

        # 3. Channel B M3/M4 through Gate 1 -> Bus -> Gate 2 -> GraphStore -> k >= 2 hint release
        graph_store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")
        release_gate = ChannelBReleaseGate(
            graph_store=graph_store,
            redis_client=isolated_redis,
            namespace=f"finshield:{run_id}:gate",
        )
        for node in clients[:2]:
            for env in node.report_edges("2022-09-07"):
                bus.send("ingress.edges", env)
            for env in node.report_flags("2022-09-07"):
                bus.send("ingress.flags", env)

        for env in bus.receive("ingress.edges", consumer_id="server"):
            acc, edge_model = ingress.validate(env, authenticated_peer_id=env.sender_bank_id)
            if isinstance(edge_model, M3AggregatedEdgeSketch):
                graph_store.ingest_edge(acc.sender_bank_id, edge_model)
        for env in bus.receive("ingress.flags", consumer_id="server"):
            acc, flag_model = ingress.validate(env, authenticated_peer_id=env.sender_bank_id)
            if isinstance(flag_model, M4FlagReport):
                graph_store.ingest_flag(acc.sender_bank_id, flag_model)

        target_tok = tokenizer.tokenize_account("2", "DEMO_SYN_DST_B1", "2022-09-P1")
        decisions = release_gate.request_hints("bank_A", [target_tok], current_bucket="2022-09-07T06_to_12")
        dec0 = decisions[0]
        corrob_band = dec0.hint.corroboration_band.value if dec0.hint else "none"

        # 4. Promotion-gate check (isolated evaluation only; never mutates production alias)
        gate_eval = PromotionGateEvaluator(config_path=config_path)
        gate_outcome = gate_eval.evaluate(
            model_version=f"{run_id}-candidate",
            candidate_global_metrics={"pr_auc": 0.36, "recall": 0.60, "fpr": 0.02, "brier_score": 0.012},
            candidate_per_bank_metrics={
                bid: {"pr_auc": 0.36, "recall": 0.60, "fpr": 0.02, "val_positives": 30}
                for bid in bank_ids
            },
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            reproducibility_hashes={
                "data_release_hash": "demo_synthetic_batch",
                "code_commit": "demo",
                "config_hash": "demo_cfg",
                "checksum_sha256": new_weights_checksum,
            },
            privacy_mode="P2",
            privacy_state={"record_level_epsilon": 4.5},
            baseline_global_metrics={"pr_auc": 0.35, "recall": 0.59, "fpr": 0.02, "brier_score": 0.012},
            baseline_per_bank_metrics={
                bid: {"pr_auc": 0.35, "recall": 0.59, "fpr": 0.02, "val_positives": 30}
                for bid in bank_ids
            },
            weights=curr_weights,
            metrics_split="val",
        )

        events = auditor.read_events()
        rejections = [ev for ev in events if ev.get("outcome") == "rejected"]

    prod_after = None
    if production_registry is not None:
        rec2 = production_registry.get_version_by_alias("production")
        prod_after = rec2.model_version if rec2 else None

    duration = time.perf_counter() - t_start
    return DemoCycleResult(
        run_id=run_id,
        duration_seconds=round(duration, 4),
        rounds_completed=2,
        new_weights_checksum=new_weights_checksum,
        egress_block_rule=blocked_rule,
        k_release_status=dec0.reason_code,
        corroboration_band=corrob_band,
        gate_decision=gate_outcome.decision,
        gate_checks_summary=[
            {"gate": c.gate_name, "passed": c.passed, "details": c.details}
            for c in gate_outcome.result.checks
        ],
        audit_entries=events,
        firewall_rejections=rejections,
        production_alias_untouched=(prod_before == prod_after),
    )
