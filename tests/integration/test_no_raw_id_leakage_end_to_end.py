"""End-to-end Day 2 integration test verifying zero raw account/entity IDs in bus, graph, and logs."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.graph.graph_store import NetworkXGraphStore
from backend.graph.release_gate import ChannelBReleaseGate
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus
from shared.schemas.messages import M3AggregatedEdgeSketch, M4FlagReport


def test_zero_raw_ids_across_bus_graph_store_hints_and_audit_logs(tmp_path: Path) -> None:
    sentinel_src = "SENTINEL_RAW_ACCT_991122"
    sentinel_dst = "SENTINEL_RAW_ACCT_334455"
    sentinel_ent = "SENTINEL_RAW_ENT_774455"

    bank_ids = ["bank_A", "bank_B"]
    reg = ServerPublicKeyRegistry(server_pubkeys_dir=tmp_path / "pubkeys")
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=reg, replay_cache=ReplayCache(), auditor=auditor)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(bank_ids)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")

    priv_a = ed25519.Ed25519PrivateKey.generate()
    priv_b = ed25519.Ed25519PrivateKey.generate()
    reg.register_key("bank_A", priv_a.public_key())
    reg.register_key("bank_B", priv_b.public_key())

    node_a = FinShieldBankNode(
        bank_id="bank_A",
        signing_private_key=priv_a,
        tokenizer=tok,
        egress_firewall=egress,
        local_rows=[
            {
                "timestamp": datetime(2022, 9, 1, 3, 0, tzinfo=timezone.utc),
                "from_bank": "001",
                "src_account": sentinel_src,
                "to_bank": "002",
                "dst_account": sentinel_dst,
                "amount_paid": 20000.0,
                "payment_currency": "US Dollar",
                "amount_received": 20000.0,
                "receiving_currency": "US Dollar",
                "is_laundering": 1,
                "flagged": True,
                "flag_target_bank": "002",
                "flag_target_account": sentinel_dst,
            }
        ],
    )
    node_b = FinShieldBankNode(
        bank_id="bank_B",
        signing_private_key=priv_b,
        tokenizer=tok,
        egress_firewall=egress,
        local_rows=[
            {
                "timestamp": datetime(2022, 9, 1, 4, 0, tzinfo=timezone.utc),
                "from_bank": "002",
                "src_account": sentinel_dst,
                "to_bank": "001",
                "dst_account": sentinel_src,
                "amount_paid": 18000.0,
                "payment_currency": "US Dollar",
                "amount_received": 18000.0,
                "receiving_currency": "US Dollar",
                "is_laundering": 1,
                "flagged": True,
            }
        ],
    )

    store = NetworkXGraphStore()
    gate = ChannelBReleaseGate(graph_store=store)

    bus_dumps: list[str] = []
    for node in (node_a, node_b):
        for env in node.report_edges("2022-09-P1"):
            bus_dumps.append(env.model_dump_json())
            bus.send("ingress.edges", env)
        for env in node.report_flags("2022-09-P1"):
            bus_dumps.append(env.model_dump_json())
            bus.send("ingress.flags", env)

    for env in bus.receive("ingress.edges", consumer_id="server"):
        acc, edge_model = ingress.validate(env, authenticated_peer_id=env.sender_bank_id)
        assert isinstance(edge_model, M3AggregatedEdgeSketch)
        store.ingest_edge(acc.sender_bank_id, edge_model)

    for env in bus.receive("ingress.flags", consumer_id="server"):
        acc, flag_model = ingress.validate(env, authenticated_peer_id=env.sender_bank_id)
        assert isinstance(flag_model, M4FlagReport)
        store.ingest_flag(acc.sender_bank_id, flag_model)

    dst_token = tok.tokenize_account("2", sentinel_dst, "2022-09-P1")
    ent_token = tok.tokenize_entity(sentinel_ent, "2022-09-P1")
    assert ent_token not in sentinel_ent

    decisions = gate.request_hints("bank_A", [dst_token], current_bucket="2022-09-01T06_to_12")
    assert decisions[0].released is True and decisions[0].hint is not None

    subgraph_str = str(store.get_subgraph_for_tokens({dst_token}))
    hint_str = decisions[0].hint.model_dump_json()
    audit_str = auditor.log_path.read_text(encoding="utf-8")
    all_bus_str = "\n".join(bus_dumps)

    for raw_secret in (sentinel_src, sentinel_dst, sentinel_ent):
        assert raw_secret not in all_bus_str
        assert raw_secret not in subgraph_str
        assert raw_secret not in hint_str
        assert raw_secret not in audit_str
