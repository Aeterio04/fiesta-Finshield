"""Release-readiness security & extensibility integration tests (PRD 8, 15, 18, 20).

Note on HMAC import isolation: core server runtime modules import zero tokenizer/HMAC
helpers. Two non-server helper scripts intentionally import HmacTokenizer for simulation/eval:
- backend/orchestrator/demo_trigger.py (in-process demo simulating banks + server with ephemeral bytes)
- backend/graph/eval_e6.py (offline E6 evaluator accepting a bank-side HmacTokenizer argument)

Note on TLS (NFR-SEC-01): NOT IMPLEMENTED in this prototype. Neither InProcessBus nor
RedpandaBus configures TLS 1.2/1.3 or mTLS certificates.
"""

from __future__ import annotations

import ast
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.adapter import DeclarativeBankAdapter
from backend.graph.graph_store import NetworkXGraphStore
from backend.graph.release_gate import ChannelBReleaseGate, ReleaseGateDeniedError
from backend.security.auditor import SecurityAuditor
from backend.security.egress_firewall import EgressFirewall, EgressViolationError
from backend.security.envelope_signer import sign_envelope
from backend.security.ingress_validator import IngressValidationError, IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from backend.transport.inprocess_bus import InProcessBus, TransportACLError
from shared import FEATURE_SCHEMA_VERSION, PROTOCOL_VERSION
from shared.schemas.envelopes import Channel, MessageEnvelope, MessageType
from shared.schemas.messages import M4FlagReport, RiskBand

REPO_ROOT = Path(__file__).resolve().parents[2]
BANK_IDS = ["bank_A", "bank_B", "bank_C", "bank_D"]


def _valid_m4_payload(tok: HmacTokenizer, acct: str = "ACCT_001", period: str = "2022-09-P1") -> dict:
    return M4FlagReport(
        token=tok.tokenize_account("1", acct, period),
        token_namespace="acct",
        risk_band=RiskBand.HIGH,
        typology_category="CYCLE",
        coarse_reporting_period=period,
        expiry_bucket="2022-09-08T00_to_06",
        key_version=tok.key_version,
        token_period_id=period,
    ).model_dump(mode="json")


def _sign_m4(
    priv: ed25519.Ed25519PrivateKey,
    bank_id: str,
    payload: dict,
    *,
    timestamp: datetime | None = None,
    nonce: str | None = None,
    seq: int = 1,
) -> MessageEnvelope:
    return sign_envelope(
        {
            "protocol_version": PROTOCOL_VERSION,
            "sender_bank_id": bank_id,
            "recipient_id": "server",
            "channel": Channel.CHANNEL_B,
            "message_type": MessageType.M4,
            "timestamp": timestamp or datetime.now(timezone.utc),
            "nonce": nonce or secrets.token_hex(16),
            "sequence_number": seq,
            "key_version": "v1",
            "token_period_id": "2022-09-P1",
            "payload": payload,
        },
        priv,
    )


def _make_security_stack(tmp_path: Path):
    priv_a = ed25519.Ed25519PrivateKey.generate()
    priv_b = ed25519.Ed25519PrivateKey.generate()
    key_reg = ServerPublicKeyRegistry()
    key_reg.register_key("bank_A", priv_a.public_key())
    key_reg.register_key("bank_B", priv_b.public_key())
    auditor = SecurityAuditor(log_path=tmp_path / "audit.log")
    egress = EgressFirewall(auditor=auditor)
    ingress = IngressValidator(key_registry=key_reg, replay_cache=ReplayCache(), auditor=auditor)
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")
    return priv_a, priv_b, key_reg, auditor, egress, ingress, tok


def test_forged_signature_rejected_and_quarantined(tmp_path: Path) -> None:
    priv_a, _, _, _, _, ingress, tok = _make_security_stack(tmp_path)
    env = _sign_m4(priv_a, "bank_A", _valid_m4_payload(tok))
    bad_sig = "00" * (len(env.signature or "") // 2)
    forged = env.model_copy(update={"signature": bad_sig})

    with pytest.raises(IngressValidationError) as exc_info:
        ingress.validate(forged, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "INVALID_SIGNATURE"
    assert len(ingress.quarantine_records) == 1


def test_stale_timestamp_rejected(tmp_path: Path) -> None:
    priv_a, _, _, _, _, ingress, tok = _make_security_stack(tmp_path)
    now = datetime.now(timezone.utc)
    stale_env = _sign_m4(priv_a, "bank_A", _valid_m4_payload(tok), timestamp=now - timedelta(minutes=10))

    with pytest.raises(IngressValidationError) as exc_info:
        ingress.validate(stale_env, authenticated_peer_id="bank_A", now=now)
    assert exc_info.value.rule_violated == "STALE_TIMESTAMP"


def test_replayed_nonce_rejected(tmp_path: Path) -> None:
    priv_a, _, _, _, _, ingress, tok = _make_security_stack(tmp_path)
    fixed_nonce = secrets.token_hex(16)
    env1 = _sign_m4(priv_a, "bank_A", _valid_m4_payload(tok), nonce=fixed_nonce, seq=1)
    env2 = _sign_m4(priv_a, "bank_A", _valid_m4_payload(tok), nonce=fixed_nonce, seq=2)

    ingress.validate(env1, authenticated_peer_id="bank_A")
    with pytest.raises(IngressValidationError) as exc_info:
        ingress.validate(env2, authenticated_peer_id="bank_A")
    assert exc_info.value.rule_violated == "REPLAYED_NONCE"


def test_raw_field_egress_blocked_at_gate1(tmp_path: Path) -> None:
    priv_a, _, _, _, egress, _, tok = _make_security_stack(tmp_path)
    bad_payload = _valid_m4_payload(tok)
    bad_payload["src_account"] = "RAW_ACCT_999111"
    bad_payload["is_laundering"] = 1
    env = _sign_m4(priv_a, "bank_A", bad_payload)

    with pytest.raises(EgressViolationError) as exc_info:
        egress.inspect(env)
    assert exc_info.value.rule_violated == "FORBIDDEN_FIELD"


def test_m5_behaviour_sketch_rejected_at_both_gates(tmp_path: Path) -> None:
    priv_a, _, _, _, egress, ingress, tok = _make_security_stack(tmp_path)
    m5_env = sign_envelope(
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
            "payload": {"token": tok.tokenize_account("1", "A1", "2022-09-P1")},
        },
        priv_a,
    )

    with pytest.raises(EgressViolationError) as g1_exc:
        egress.inspect(m5_env)
    assert g1_exc.value.rule_violated == "M5_DISABLED"

    with pytest.raises(IngressValidationError) as g2_exc:
        ingress.validate(m5_env, authenticated_peer_id="bank_A")
    assert g2_exc.value.rule_violated == "M5_DISABLED"


def test_k_lt_2_hint_denied_and_k_ge_2_released(tmp_path: Path) -> None:
    _, _, _, _, _, _, tok = _make_security_stack(tmp_path)
    store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")
    gate = ChannelBReleaseGate(graph_store=store, k_threshold=2)

    token = tok.tokenize_account("2", "SHARED_ACCT_1", "2022-09-P1")
    flag = M4FlagReport(
        token=token,
        token_namespace="acct",
        risk_band=RiskBand.HIGH,
        typology_category="CYCLE",
        coarse_reporting_period="2022-09-P1",
        expiry_bucket="2022-09-10T00_to_06",
        key_version="v1",
        token_period_id="2022-09-P1",
    )
    store.ingest_flag("bank_A", flag)

    denied = gate.request_hints("bank_A", [token], current_bucket="2022-09-02T00_to_06")
    assert len(denied) == 1
    assert denied[0].released is False
    assert denied[0].reason_code == "INSUFFICIENT_CORROBORATION_K_LT_2"
    assert denied[0].hint is None

    store.ingest_flag("bank_B", flag)
    released = gate.request_hints("bank_A", [token], current_bucket="2022-09-02T00_to_06")
    assert released[0].released is True
    assert released[0].reason_code == "RELEASED_K_GE_2"
    assert released[0].hint is not None
    assert "bank_B" not in released[0].hint.model_dump_json()


def test_probing_and_rate_limit_enforced(tmp_path: Path) -> None:
    _, _, _, _, _, _, tok = _make_security_stack(tmp_path)
    store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")

    probe_gate = ChannelBReleaseGate(graph_store=store, probing_threshold=3, max_queries_per_window=20)
    for i in range(3):
        t = tok.tokenize_account("9", f"PROBE_{i}", "2022-09-P1")
        out = probe_gate.request_hints("bank_A", [t], current_bucket="2022-09-02T00_to_06")
        assert out[0].released is False
        assert out[0].reason_code == "TOKEN_NOT_IN_SUBMITTED_SCOPE"

    with pytest.raises(ReleaseGateDeniedError) as probe_exc:
        probe_gate.request_hints("bank_A", [tok.tokenize_account("9", "PROBE_X", "2022-09-P1")], "2022-09-02T00_to_06")
    assert probe_exc.value.reason_code == "PROBING_DETECTED_BLOCKED"

    rate_gate = ChannelBReleaseGate(graph_store=store, probing_threshold=10, max_queries_per_window=2)
    rate_gate.request_hints("bank_B", [tok.tokenize_account("9", "R1", "2022-09-P1")], "2022-09-02T00_to_06")
    rate_gate.request_hints("bank_B", [tok.tokenize_account("9", "R2", "2022-09-P1")], "2022-09-02T00_to_06")
    with pytest.raises(ReleaseGateDeniedError) as rate_exc:
        rate_gate.request_hints("bank_B", [tok.tokenize_account("9", "R3", "2022-09-P1")], "2022-09-02T00_to_06")
    assert rate_exc.value.reason_code == "RATE_LIMIT_EXCEEDED"


def test_quarantine_and_audit_hold_metadata_only(tmp_path: Path) -> None:
    priv_a, _, _, _, _, ingress, tok = _make_security_stack(tmp_path)
    canary = "RAW_CANARY_ACCT_777888"
    bad_payload = _valid_m4_payload(tok)
    bad_payload["account_number"] = canary
    env = _sign_m4(priv_a, "bank_A", bad_payload)

    with pytest.raises(IngressValidationError):
        ingress.validate(env, authenticated_peer_id="bank_A")

    assert len(ingress.quarantine_records) == 1
    q_rec = ingress.quarantine_records[0]
    q_json = q_rec.model_dump_json()
    assert canary not in q_json
    assert '"payload"' not in q_json
    assert q_rec.sender_bank_id == "bank_A"
    assert q_rec.byte_count > 0
    assert q_rec.envelope_hash

    audit_text = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert canary not in audit_text
    assert '"payload"' not in audit_text
    assert '"delta_ref"' not in audit_text


def test_bank_a_cannot_read_or_write_hints_bank_b(tmp_path: Path) -> None:
    priv_a, _, _, _, _, _, tok = _make_security_stack(tmp_path)
    bus = InProcessBus()
    bus.configure_default_consortium_acls(BANK_IDS)

    with pytest.raises(TransportACLError):
        bus.receive("hints.bank_B", consumer_id="bank_A")

    env = _sign_m4(priv_a, "bank_A", _valid_m4_payload(tok))
    with pytest.raises(TransportACLError):
        bus.send("hints.bank_B", env)


def test_server_runtime_filesystem_and_imports_contain_no_hmac_key() -> None:
    # Core server-side runtime modules must never import bank-only tokenizer or HMAC key loader.
    server_files = [
        REPO_ROOT / "backend/security/ingress_validator.py",
        REPO_ROOT / "backend/security/auditor.py",
        REPO_ROOT / "backend/security/replay_cache.py",
        REPO_ROOT / "backend/security/envelope_signer.py",
        REPO_ROOT / "backend/security/egress_firewall.py",
        REPO_ROOT / "backend/transport/inprocess_bus.py",
        REPO_ROOT / "backend/transport/redpanda_bus.py",
        REPO_ROOT / "backend/graph/graph_store.py",
        REPO_ROOT / "backend/graph/detectors.py",
        REPO_ROOT / "backend/graph/release_gate.py",
        REPO_ROOT / "backend/orchestrator/fl_coordinator.py",
        REPO_ROOT / "backend/orchestrator/pipeline.py",
        *sorted((REPO_ROOT / "backend/mlops").glob("*.py")),
    ]
    forbidden_imports = {"backend.security.tokenizer", "HmacTokenizer", "load_bank_hmac_secret"}

    offenders: list[str] = []
    for path in server_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = {alias.name for alias in node.names}
                if mod in forbidden_imports or (names & forbidden_imports):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
            elif isinstance(node, ast.Import):
                if any(alias.name in forbidden_imports for alias in node.names):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    assert offenders == [], f"Forbidden bank-side HMAC/tokenizer imports in server runtime: {offenders}"

    # No committed/present HMAC secrets or private keys in repository filesystem (excluding .venv/.git).
    leaked_key_files: list[str] = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        parts = set(path.parts)
        if ".venv" in parts or ".git" in parts:
            continue
        if path.name.startswith("hmac_") and path.suffix == ".json":
            leaked_key_files.append(str(path.relative_to(REPO_ROOT)))
        elif path.suffix in {".pem", ".key"}:
            leaked_key_files.append(str(path.relative_to(REPO_ROOT)))
    assert leaked_key_files == [], f"Key/secret files found in repository: {leaked_key_files}"


def test_heterogeneous_bank_schema_produces_identical_shared_feature_tensor(tmp_path: Path) -> None:
    """FR-EXT-04: Renamed + extra local-only columns produce identical 13 shared_core txn features."""
    from ml.features.currency import fit_currency_scaling_constants
    from ml.features.transaction_features import TRANSACTION_FEATURE_COLUMNS, compute_transaction_features

    std_adapter = DeclarativeBankAdapter("configs/bank_adapters/hi_small_default.yaml")
    hi_small_csv = (
        "Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering\n"
        "2022/09/01 00:05,007,00012345,000,00099999,1500.50,Euro,1600.00,US Dollar,Wire,1\n"
        "2022/09/01 06:30,000,00055555,007,00012345,250.00,US Dollar,250.00,US Dollar,ACH,0\n"
        "2022/09/02 12:15,012,00077777,012,00077777,5000.00,Yen,5000.00,Yen,Cheque,0\n"
    )
    std_canon = std_adapter.to_canonical(hi_small_csv)
    assert std_adapter.validate_canonical(std_canon)["valid"] is True

    hetero_yaml = tmp_path / "synthetic_bank_adapter.yaml"
    hetero_yaml.write_text(
        yaml.safe_dump(
            {
                "allow_silent_usd_conversion": False,
                "timestamp_formats": ["%Y-%m-%dT%H:%M:%SZ"],
                "column_mapping": {
                    "txn_ts": "timestamp",
                    "orig_bank_code": "from_bank",
                    "orig_acct_no": "src_account",
                    "benef_bank_code": "to_bank",
                    "benef_acct_no": "dst_account",
                    "recv_amt": "amount_received",
                    "recv_ccy": "receiving_currency",
                    "paid_amt": "amount_paid",
                    "paid_ccy": "payment_currency",
                    "channel_rail": "payment_format",
                    "sar_flag": "is_laundering",
                },
            }
        ),
        encoding="utf-8",
    )
    hetero_adapter = DeclarativeBankAdapter(hetero_yaml)
    hetero_rows = [
        {
            "txn_ts": "2022-09-01T00:05:00Z",
            "orig_bank_code": "0007",
            "orig_acct_no": "00012345",
            "benef_bank_code": "0000",
            "benef_acct_no": "00099999",
            "recv_amt": 1500.50,
            "recv_ccy": "Euro",
            "paid_amt": 1600.00,
            "paid_ccy": "US Dollar",
            "channel_rail": "Wire",
            "sar_flag": 1,
            # Extra bank-specific local-only columns that must be ignored by shared core
            "internal_branch_code": "BR-99",
            "crm_tier": "PLATINUM",
            "legacy_risk_score": 0.87,
        },
        {
            "txn_ts": "2022-09-01T06:30:00Z",
            "orig_bank_code": "0",
            "orig_acct_no": "00055555",
            "benef_bank_code": "7",
            "benef_acct_no": "00012345",
            "recv_amt": 250.00,
            "recv_ccy": "US Dollar",
            "paid_amt": 250.00,
            "paid_ccy": "US Dollar",
            "channel_rail": "ACH",
            "sar_flag": 0,
            "internal_branch_code": "BR-01",
            "crm_tier": "STANDARD",
            "legacy_risk_score": 0.04,
        },
        {
            "txn_ts": "2022-09-02T12:15:00Z",
            "orig_bank_code": "0012",
            "orig_acct_no": "00077777",
            "benef_bank_code": "12",
            "benef_acct_no": "00077777",
            "recv_amt": 5000.00,
            "recv_ccy": "Yen",
            "paid_amt": 5000.00,
            "paid_ccy": "Yen",
            "channel_rail": "Cheque",
            "sar_flag": 0,
            "internal_branch_code": "BR-42",
            "crm_tier": "VIP",
            "legacy_risk_score": 0.12,
        },
    ]
    hetero_canon = hetero_adapter.to_canonical(hetero_rows)
    assert hetero_adapter.validate_canonical(hetero_canon)["valid"] is True

    def _to_pl(canon_rows: list[dict]) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "timestamp_utc": [r["timestamp"] for r in canon_rows],
                "src_entity_key": [f"{r['from_bank']}:{r['src_account']}" for r in canon_rows],
                "dst_entity_key": [f"{r['to_bank']}:{r['dst_account']}" for r in canon_rows],
                "amount_paid": [r["amount_paid"] for r in canon_rows],
                "amount_received": [r["amount_received"] for r in canon_rows],
                "payment_currency": [r["payment_currency"] for r in canon_rows],
                "receiving_currency": [r["receiving_currency"] for r in canon_rows],
                "payment_format": [r["payment_format"] for r in canon_rows],
            }
        )

    df_std = _to_pl(std_canon)
    df_het = _to_pl(hetero_canon)
    constants = fit_currency_scaling_constants([df_std], output_path=None)

    feat_std = compute_transaction_features(df_std, constants)
    feat_het = compute_transaction_features(df_het, constants)

    assert list(feat_std.columns) == list(feat_het.columns) == TRANSACTION_FEATURE_COLUMNS
    np.testing.assert_allclose(
        feat_std.to_numpy().astype(np.float64),
        feat_het.to_numpy().astype(np.float64),
        rtol=1e-6,
        atol=1e-6,
    )
    assert FEATURE_SCHEMA_VERSION == "v1.0.0"
