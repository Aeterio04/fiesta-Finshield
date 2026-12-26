"""Unit tests for BE-1 security boundary, tokenizer, gates, audit log, and transport ACLs."""

from __future__ import annotations

import json
import math
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall, EgressViolationError
from backend.security.envelope_signer import (
    CanonicalSerializationError,
    canonical_json_bytes,
    compute_payload_hash,
    sign_envelope,
)
from backend.security.ingress_validator import IngressValidationError, IngressValidator
from backend.security.keys import (
    ServerPublicKeyRegistry,
    load_bank_hmac_secret,
    load_bank_signing_private_key,
)
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer, normalize_bank_id
from backend.transport.inprocess_bus import InProcessBus, TransportACLError
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType


def _write_test_keys(base_dir: Path, bank_ids: tuple[str, ...] = ("bank_A", "bank_B")) -> None:
    banks_dir = base_dir / "banks"
    pubkeys_dir = base_dir / "server" / "bank_pubkeys"
    banks_dir.mkdir(parents=True, exist_ok=True)
    pubkeys_dir.mkdir(parents=True, exist_ok=True)

    for bank_id in bank_ids:
        priv = ed25519.Ed25519PrivateKey.generate()
        pub = priv.public_key()
        bdir = banks_dir / bank_id
        bdir.mkdir(exist_ok=True)
        (bdir / "signing_private.pem").write_bytes(
            priv.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        pub_bytes = pub.public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        (pubkeys_dir / f"{bank_id}.pem").write_bytes(pub_bytes)

    hmac_meta = {
        "key_version": "v1",
        "token_period_id": "2022-09-P1",
        "hmac_key_hex": secrets.token_hex(32),
    }
    (banks_dir / "hmac_v1.json").write_text(json.dumps(hmac_meta), encoding="utf-8")


def _make_m3_payload(tokenizer: HmacTokenizer) -> dict:
    return {
        "src_token": tokenizer.tokenize_account("001", "00012345", "2022-09-P1"),
        "dst_token": tokenizer.tokenize_account("002", "00099999", "2022-09-P1"),
        "currency_aware_amount_bucket": "USD:10k_to_50k",
        "coarse_time_bucket": "2022-09-01T00_to_06",
        "aggregate_count": 3,
        "edge_type": "account_to_account",
        "key_version": tokenizer.key_version,
        "token_period_id": "2022-09-P1",
    }


def _make_m2_payload(round_id: str = "round-1", job_id: str = "job-1") -> dict:
    return {
        "round_id": round_id,
        "job_id": job_id,
        "model_version": "v0.1.0",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "privacy_mode": "P2",
        "update_clip_norm": 1.0,
        "effective_sample_weight": 50000.0,
        "sample_weight_policy": "bucketed",
        "delta_ref": json.dumps({"layer0.weight": [0.01, -0.02], "layer0.bias": [0.005]}),
        "is_masked_p3": False,
        "record_dp_epsilon": 2.5,
    }


@pytest.fixture()
def security_env(tmp_path: Path):
    keys_dir = tmp_path / "keys"
    _write_test_keys(keys_dir, ("bank_A", "bank_B"))
    registry = ServerPublicKeyRegistry(base_path=keys_dir)
    registry.load_from_directory()
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    replay_cache = ReplayCache(freshness_window_seconds=300)
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(
        key_registry=registry,
        replay_cache=replay_cache,
        auditor=auditor,
        freshness_window_seconds=300,
    )
    tokenizer = HmacTokenizer.from_key_file("v1", base_path=keys_dir)
    priv_a = load_bank_signing_private_key("bank_A", base_path=keys_dir)
    priv_b = load_bank_signing_private_key("bank_B", base_path=keys_dir)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(["bank_A", "bank_B"])
    return {
        "keys_dir": keys_dir,
        "registry": registry,
        "auditor": auditor,
        "replay_cache": replay_cache,
        "egress": egress,
        "ingress": ingress,
        "tokenizer": tokenizer,
        "priv_a": priv_a,
        "priv_b": priv_b,
        "bus": bus,
    }


def _signed_m3(priv_key, tokenizer: HmacTokenizer, sender: str = "bank_A", seq: int = 1, nonce: str | None = None, ts: datetime | None = None) -> MessageEnvelope:
    return sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": sender,
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M3,
            "timestamp": ts or datetime.now(timezone.utc),
            "nonce": nonce or secrets.token_hex(16),
            "sequence_number": seq,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": _make_m3_payload(tokenizer),
        },
        priv_key,
    )


def test_valid_message_passes_both_gates_and_bus(security_env) -> None:
    env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1)
    validated_out = security_env["egress"].inspect(env)
    assert validated_out.key_version == "v1"

    bus: InProcessBus = security_env["bus"]
    bus.send("ingress.edges", env)
    received = bus.receive("ingress.edges", consumer_id="server")
    assert len(received) == 1

    accepted_env, validated_in = security_env["ingress"].validate(received[0], authenticated_peer_id="bank_A")
    assert accepted_env.sender_bank_id == "bank_A"
    assert validated_in.aggregate_count == 3

    # M2 end-to-end as well
    m2_env = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_A,
            "message_type": MessageType.M2,
            "round_id": "round-1",
            "job_id": "job-1",
            "model_version": "v0.1.0",
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 1,
            "payload": _make_m2_payload(),
        },
        security_env["priv_a"],
    )
    security_env["egress"].inspect(m2_env)
    bus.send("ingress.updates", m2_env)
    m2_rec = bus.receive("ingress.updates", consumer_id="server")[0]
    _, validated_m2 = security_env["ingress"].validate(m2_rec, authenticated_peer_id="bank_A")
    assert validated_m2.round_id == "round-1"

    events = security_env["auditor"].read_events()
    assert len(events) == 4
    assert all(ev["outcome"] == "accepted" for ev in events)


def test_forged_signature_rejected_and_does_not_burn_nonce(security_env) -> None:
    nonce = secrets.token_hex(16)
    valid_env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1, nonce=nonce)
    # Forge by signing with bank_B's key while claiming bank_A
    forged_env = valid_env.model_copy(
        update={
            "signature": _signed_m3(security_env["priv_b"], security_env["tokenizer"], seq=1, nonce=nonce).signature
        }
    )

    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(forged_env, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "INVALID_SIGNATURE"

    # Valid message with the exact same nonce and sequence MUST still succeed (forged msg didn't record nonce)
    accepted_env, _ = security_env["ingress"].validate(valid_env, authenticated_peer_id="bank_A")
    assert accepted_env.nonce == nonce


def test_modified_payload_rejected_with_hash_mismatch(security_env) -> None:
    env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1)
    tampered_payload = dict(env.payload)
    tampered_payload["aggregate_count"] = 999
    tampered_env = env.model_copy(update={"payload": tampered_payload})

    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(tampered_env, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "PAYLOAD_HASH_MISMATCH"


def test_unknown_key_rejected(security_env) -> None:
    rogue_priv = ed25519.Ed25519PrivateKey.generate()
    env = _signed_m3(rogue_priv, security_env["tokenizer"], sender="bank_Z", seq=1)

    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_Z")
    assert exc_info.value.rule_violated == "UNKNOWN_KEY"


def test_revoked_key_rejected(security_env) -> None:
    security_env["registry"].revoke_key("bank_A", reason="compromised_key")
    env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1)

    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "REVOKED_KEY"
    assert "compromised_key" in exc_info.value.reason


def test_stale_timestamp_rejected(security_env) -> None:
    stale_ts = datetime.now(timezone.utc) - timedelta(seconds=600)
    env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1, ts=stale_ts)

    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "STALE_TIMESTAMP"


def test_replayed_nonce_rejected(security_env) -> None:
    shared_nonce = secrets.token_hex(16)
    env1 = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1, nonce=shared_nonce)
    env2 = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=2, nonce=shared_nonce)

    security_env["ingress"].validate(env1, authenticated_peer_id="bank_A")
    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env2, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "REPLAYED_NONCE"


def test_replayed_sequence_rejected(security_env) -> None:
    env1 = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=5)
    env2 = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=5)

    security_env["ingress"].validate(env1, authenticated_peer_id="bank_A")
    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env2, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "REPLAYED_SEQUENCE"


def test_raw_account_egress_rejected(security_env) -> None:
    bad_payload = _make_m3_payload(security_env["tokenizer"])
    bad_payload["src_account"] = "00012345"
    env = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M3,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 1,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": bad_payload,
        },
        security_env["priv_a"],
    )
    with pytest.raises(EgressViolationError) as exc_info:
        security_env["egress"].inspect(env)
    assert exc_info.value.rule_violated == "FORBIDDEN_FIELD"

    # Also test unhashed acct| raw prefix inside token field
    raw_token_payload = _make_m3_payload(security_env["tokenizer"])
    raw_token_payload["src_token"] = "acct|1|00012345|2022-09-P1"
    env_raw_tok = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M3,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 2,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": raw_token_payload,
        },
        security_env["priv_a"],
    )
    with pytest.raises(EgressViolationError) as exc_info2:
        security_env["egress"].inspect(env_raw_tok)
    assert exc_info2.value.rule_violated == "RAW_TOKEN_INPUT_DETECTED"


def test_nested_unknown_field_rejected_at_both_gates(security_env) -> None:
    nested_payload = _make_m3_payload(security_env["tokenizer"])
    nested_payload["extra_meta"] = {"hidden": "value"}
    env = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M3,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 1,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": nested_payload,
        },
        security_env["priv_a"],
    )
    with pytest.raises(EgressViolationError) as exc1:
        security_env["egress"].inspect(env)
    assert exc1.value.rule_violated == "NESTED_OBJECT_FORBIDDEN"

    with pytest.raises(IngressValidationError) as exc2:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_A")
    assert exc2.value.rule_violated == "NESTED_OBJECT_FORBIDDEN"


def test_oversized_payload_rejected(security_env) -> None:
    small_egress = EgressFirewall(max_payload_bytes=128)
    small_ingress = IngressValidator(
        key_registry=security_env["registry"],
        replay_cache=security_env["replay_cache"],
        max_payload_bytes=128,
    )
    env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], seq=1)

    with pytest.raises(EgressViolationError) as exc1:
        small_egress.inspect(env)
    assert exc1.value.rule_violated == "PAYLOAD_TOO_LARGE"

    with pytest.raises(IngressValidationError) as exc2:
        small_ingress.validate(env, authenticated_peer_id="bank_A")
    assert exc2.value.rule_violated == "PAYLOAD_TOO_LARGE"


def test_m5_always_rejected(security_env) -> None:
    env = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M5,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 1,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": {"enabled": False},
        },
        security_env["priv_a"],
    )
    with pytest.raises(EgressViolationError) as exc1:
        security_env["egress"].inspect(env)
    assert exc1.value.rule_violated == "M5_DISABLED"

    with pytest.raises(IngressValidationError) as exc2:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_A")
    assert exc2.value.rule_violated == "M5_DISABLED"


def test_cross_bank_acl_read_and_spoof_rejected(security_env) -> None:
    bus: InProcessBus = security_env["bus"]
    # Server sends a hint only to bank_B
    hint_env = MessageEnvelope(
        protocol_version=PROTOCOL_VERSION,
        sender_bank_id="server",
        recipient_id="bank_B",
        channel=Channel.CHANNEL_B,
        message_type=MessageType.M6,
        timestamp=datetime.now(timezone.utc),
        nonce=secrets.token_hex(16),
        sequence_number=1,
        payload_hash=compute_payload_hash({"hint": "ok"}),
        payload={"hint": "ok"},
    )
    bus.send("hints.bank_B", hint_env)

    with pytest.raises(TransportACLError, match="not authorized to read"):
        bus.receive("hints.bank_B", consumer_id="bank_A")
    with pytest.raises(TransportACLError, match="not authorized to read"):
        bus.receive("ingress.updates", consumer_id="bank_A")

    # bank_A cannot write to hints.bank_B
    spoof_env = _signed_m3(security_env["priv_a"], security_env["tokenizer"], sender="bank_A", seq=1)
    with pytest.raises(TransportACLError, match="not authorized to write"):
        bus.send("hints.bank_B", spoof_env)


def test_quarantine_and_audit_contain_no_payload(security_env) -> None:
    secret_account = "SENSITIVE_ACCT_987654321"
    bad_payload = _make_m3_payload(security_env["tokenizer"])
    bad_payload["account_number"] = secret_account
    env = sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": "bank_A",
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M3,
            "timestamp": datetime.now(timezone.utc),
            "nonce": secrets.token_hex(16),
            "sequence_number": 1,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": bad_payload,
        },
        security_env["priv_a"],
    )
    with pytest.raises(IngressValidationError) as exc_info:
        security_env["ingress"].validate(env, authenticated_peer_id="bank_A")

    qrec = exc_info.value.quarantine_record
    q_json = qrec.model_dump_json()
    assert secret_account not in q_json
    assert bad_payload["src_token"] not in q_json
    assert qrec.rule_violated == "FORBIDDEN_FIELD"
    assert qrec.sender_bank_id == "bank_A"
    assert qrec.byte_count > 0
    assert len(qrec.envelope_hash) == 64

    audit_text = security_env["auditor"].log_path.read_text(encoding="utf-8")
    assert secret_account not in audit_text


def test_canonical_json_rejects_nan_and_infinity() -> None:
    with pytest.raises(CanonicalSerializationError, match="Non-finite float"):
        canonical_json_bytes({"x": float("nan")})
    with pytest.raises(CanonicalSerializationError, match="Non-finite float"):
        canonical_json_bytes({"x": math.inf})


def test_tokenizer_domain_separation_and_bank_id_normalization(security_env) -> None:
    tok: HmacTokenizer = security_env["tokenizer"]
    assert normalize_bank_id("007") == "7"
    assert normalize_bank_id("0000") == "0"
    assert normalize_bank_id(" 0 ") == "0"

    t_same_1 = tok.tokenize_account("007", "000123", "2022-09-P1")
    t_same_2 = tok.tokenize_account("7", "000123", "2022-09-P1")
    t_acct_diff_zeros = tok.tokenize_account("7", "123", "2022-09-P1")
    assert t_same_1 == t_same_2
    assert t_same_1 != t_acct_diff_zeros  # Account leading zeroes preserved!

    # Domain separation: acct vs entity never collide
    t_entity = tok.tokenize_entity("7|000123", "2022-09-P1") if False else tok.tokenize_entity("000123", "2022-09-P1")
    assert t_same_1 != t_entity
    assert len(t_same_1) == 64

    # Server registry refuses bank private/HMAC paths
    with pytest.raises(PermissionError):
        ServerPublicKeyRegistry(server_pubkeys_dir=security_env["keys_dir"] / "banks")

    # Sanity check bank HMAC secret loader returns bytes + metadata
    secret, ver, period = load_bank_hmac_secret("v1", base_path=security_env["keys_dir"])
    assert len(secret) == 32 and ver == "v1" and period == "2022-09-P1"
