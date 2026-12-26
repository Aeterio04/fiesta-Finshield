"""Unit tests for CandidateEvaluator."""

from __future__ import annotations

import secrets

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.bank_runtime.client_node import FinShieldBankNode
from backend.mlops.candidate_evaluation import CandidateEvaluator
from backend.security.egress_firewall import EgressFirewall
from backend.security.tokenizer import HmacTokenizer


def _make_bank(bank_id: str, val_fn):
    priv = ed25519.Ed25519PrivateKey.generate()
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")
    return FinShieldBankNode(
        bank_id=bank_id,
        signing_private_key=priv,
        tokenizer=tok,
        egress_firewall=EgressFirewall(),
        validator_fn=val_fn,
    )


def test_candidate_evaluator_collects_approved_metrics_and_checks_support() -> None:
    clients = [
        _make_bank("bank_A", lambda gw, mv: {"pr_auc": 0.40, "recall": 0.65, "fpr": 0.02, "brier_score": 0.01, "val_positives": 40}),
        _make_bank("bank_B", lambda gw, mv: {"pr_auc": 0.30, "recall": 0.55, "fpr": 0.02, "brier_score": 0.01, "val_positives": 10}),
        _make_bank("bank_C", lambda gw, mv: {"pr_auc": 0.35, "recall": 0.60, "fpr": 0.02, "brier_score": 0.01, "val_positives": 30}),
        _make_bank("bank_D", lambda gw, mv: {"pr_auc": 0.36, "recall": 0.61, "fpr": 0.02, "brier_score": 0.01, "val_positives": 20}),
    ]
    evaluator = CandidateEvaluator(min_val_positives_per_bank=20)
    report = evaluator.evaluate_candidate(clients, {"w": [0.1]}, "v0.1.0")
    assert report.sufficient_positive_support is False
    assert report.low_support_banks == {"bank_B": 10.0}
    assert report.total_val_positives == 100.0
    assert "pr_auc" in report.global_metrics

    with pytest.raises(ValueError, match="missing banks"):
        evaluator.evaluate_candidate(clients[:3], {"w": [0.1]}, "v0.1.0")
