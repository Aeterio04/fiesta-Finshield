"""Unit tests for DeclarativeBankAdapter, BankModelService, and FinShieldBankNode."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.adapter import DeclarativeBankAdapter
from backend.bank_runtime.client_node import FinShieldBankNode
from backend.bank_runtime.model_service import (
    BankModelService,
    ChecksumVerificationError,
    SchemaMismatchError,
)
from backend.security.egress_firewall import EgressFirewall
from backend.security.envelope_signer import canonical_json_bytes
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer
from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.messages import CorroborationBand, M6CrossBankHint


class _DummyScorer:
    def __init__(self, version: str, schema: str = FEATURE_SCHEMA_VERSION, bias: float = 0.2) -> None:
        self._version = version
        self._schema = schema
        self._bias = bias

    @property
    def model_version(self) -> str:
        return self._version

    @property
    def feature_schema_version(self) -> str:
        return self._schema

    def predict_proba(self, feature_rows):
        return [min(1.0, self._bias + 0.01 * sum(row)) for row in feature_rows]


def test_bank_adapter_positional_duplicate_account_and_string_ids() -> None:
    adapter = DeclarativeBankAdapter("configs/bank_adapters/hi_small_default.yaml")
    csv_text = (
        "Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering\n"
        "2022/09/01 00:05,007,00012345,000,00099999,1500.50,Euro,1600.00,US Dollar,Wire,1\n"
    )
    canonical = adapter.to_canonical(csv_text)
    assert len(canonical) == 1
    row = canonical[0]
    assert row["from_bank"] == "7"
    assert row["to_bank"] == "0"
    assert row["src_account"] == "00012345"
    assert row["dst_account"] == "00099999"
    assert row["amount_received"] == 1500.50 and row["receiving_currency"] == "Euro"
    assert row["amount_paid"] == 1600.00 and row["payment_currency"] == "US Dollar"
    assert row["is_laundering"] == 1
    assert adapter.validate_canonical(canonical)["valid"] is True


def test_bank_adapter_rejects_silent_usd_and_supports_heterogeneous_yaml(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text(yaml.safe_dump({"allow_silent_usd_conversion": True}), encoding="utf-8")
    with pytest.raises(ValueError, match="Silent USD conversion"):
        DeclarativeBankAdapter(bad_yaml)

    hetero_yaml = tmp_path / "hetero.yaml"
    hetero_yaml.write_text(
        yaml.safe_dump(
            {
                "allow_silent_usd_conversion": False,
                "column_mapping": {
                    "txn_time": "timestamp",
                    "sender_bank": "from_bank",
                    "sender_acct": "src_account",
                    "recv_bank": "to_bank",
                    "recv_acct": "dst_account",
                    "amt_in": "amount_received",
                    "cur_in": "receiving_currency",
                    "amt_out": "amount_paid",
                    "cur_out": "payment_currency",
                    "rail": "payment_format",
                    "target": "is_laundering",
                },
            }
        ),
        encoding="utf-8",
    )
    adapter = DeclarativeBankAdapter(hetero_yaml)
    rows = [
        {
            "txn_time": "2022-09-01T01:15:00Z",
            "sender_bank": "0042",
            "sender_acct": "00987",
            "recv_bank": "0088",
            "recv_acct": "00111",
            "amt_in": 250.0,
            "cur_in": "Yen",
            "amt_out": 250.0,
            "cur_out": "Yen",
            "rail": "ACH",
            "target": 0,
        }
    ]
    canon = adapter.to_canonical(rows)
    assert canon[0]["from_bank"] == "42"
    assert canon[0]["src_account"] == "00987"
    assert adapter.validate_canonical(canon)["valid"] is True


def test_model_service_refuses_schema_mismatch_and_verifies_checksum() -> None:
    svc = BankModelService(
        bank_id="bank_A",
        local_model=_DummyScorer("xgb-v1"),
        global_model=_DummyScorer("gmlp-v1"),
        expected_feature_names=["f1", "f2"],
        calibration_version="cal-v1",
        threshold_version="thr-v1",
    )
    res = svc.score([[1.0, 2.0]], feature_schema_version=FEATURE_SCHEMA_VERSION, feature_names=["f1", "f2"])
    assert res.local_model_version == "xgb-v1"
    assert res.global_model_version == "gmlp-v1"
    assert res.feature_schema_version == FEATURE_SCHEMA_VERSION

    with pytest.raises(SchemaMismatchError, match="Batch feature_schema_version"):
        svc.score([[1.0, 2.0]], feature_schema_version="v0.9.0")

    with pytest.raises(SchemaMismatchError, match="Feature column names"):
        svc.score([[1.0, 2.0]], feature_schema_version=FEATURE_SCHEMA_VERSION, feature_names=["f2", "f1"])

    with pytest.raises(SchemaMismatchError, match="feature count"):
        svc.score([[1.0]], feature_schema_version=FEATURE_SCHEMA_VERSION)

    weights = {"w": [0.1, 0.2]}
    good_sha = hashlib.sha256(canonical_json_bytes(weights)).hexdigest()
    with pytest.raises(ChecksumVerificationError, match="checksum mismatch"):
        svc.update_global_model(_DummyScorer("gmlp-v2"), expected_checksum_sha256="bad", weights_payload=weights)

    svc.update_global_model(_DummyScorer("gmlp-v2"), expected_checksum_sha256=good_sha, weights_payload=weights)
    assert svc.active_global_version == "gmlp-v2"


def test_client_node_rpc_emits_gate_compliant_envelopes_without_raw_data() -> None:
    priv = ed25519.Ed25519PrivateKey.generate()
    reg = ServerPublicKeyRegistry()
    reg.register_key("bank_A", priv.public_key())
    egress = EgressFirewall()
    ingress = IngressValidator(key_registry=reg, replay_cache=ReplayCache())
    tok = HmacTokenizer(hmac_key=secrets.token_bytes(32), key_version="v1")

    fake_src = "FAKE_RAW_SRC_999111"
    fake_dst = "FAKE_RAW_DST_888222"
    rows = [
        {
            "timestamp": datetime(2022, 9, 1, 2, 0, tzinfo=timezone.utc),
            "from_bank": "001",
            "src_account": fake_src,
            "to_bank": "002",
            "dst_account": fake_dst,
            "amount_paid": 15000.0,
            "payment_currency": "US Dollar",
            "amount_received": 15000.0,
            "receiving_currency": "US Dollar",
            "is_laundering": 1,
            "flagged": True,
        }
    ]
    node = FinShieldBankNode(
        bank_id="bank_A",
        signing_private_key=priv,
        tokenizer=tok,
        egress_firewall=egress,
        local_rows=rows,
        trainer_fn=lambda gw, cfg: ({"w": [0.01, -0.01]}, {"effective_sample_weight": 50000.0}),
        validator_fn=lambda gw, mv: {"pr_auc": 0.4, "recall": 0.6, "fpr": 0.01, "val_positives": 25.0},
    )

    m3_envs = node.report_edges("2022-09-P1")
    m4_envs = node.report_flags("2022-09-P1")
    assert len(m3_envs) == 1 and len(m4_envs) == 1
    for env in m3_envs + m4_envs:
        raw_dump = env.model_dump_json()
        assert fake_src not in raw_dump and fake_dst not in raw_dump
        ingress.validate(env, authenticated_peer_id="bank_A")

    # Apply M6 hint locally and confirm narrow data quality & validate outputs contain no raw IDs
    tok_src = tok.tokenize_account("1", fake_src, "2022-09-P1")
    node.apply_server_features(
        [
            M6CrossBankHint(
                token=tok_src,
                hint_version="v1",
                corroboration_band=CorroborationBand.TWO_BANKS,
                seen_at_n_banks_band="2_banks",
                component_size_bucket="2_to_4",
                in_known_ring=True,
                graph_detector_score_band="high",
                pattern_types=["CYCLE"],
                expiry_bucket="2022-09-08T00_to_06",
            )
        ]
    )
    dq = node.get_data_quality_summary("2022-09-P1")
    assert dq["row_count"] == 1 and dq["positive_count"] == 1
    assert fake_src not in str(dq)
    val_metrics = node.validate({"w": [0.1, 0.2]}, "v0.1.0")
    assert val_metrics["pr_auc"] == 0.4
