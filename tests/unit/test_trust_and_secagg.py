"""Unit tests for TrustAwareAggregator (median/MAD + cosine) and P3 SecAggSimAggregator."""

from __future__ import annotations

import pytest
import torch

from ml.federated.fedavg import FedAvgAggregator
from ml.federated.secagg_sim import (
    SecAggSimAggregator,
    mask_client_delta,
    verify_masked_sum_invariant,
)
from ml.federated.trust import TrustAwareAggregator
from ml.models.global_mlp import GlobalMLP, get_clean_state_dict
from shared.interfaces.aggregator import AggregatorStrategy


def _make_base_updates(global_w: dict[str, torch.Tensor]):
    clients = ["bank_A", "bank_B", "bank_C", "bank_D"]
    sample_weights = {"bank_A": 100_000.0, "bank_B": 150_000.0, "bank_C": 50_000.0, "bank_D": 200_000.0}
    updates = []
    # Small perturbations around a shared honest direction.
    torch.manual_seed(42)
    base_dir = {k: torch.randn_like(v) * 0.01 for k, v in global_w.items()}
    for i, cid in enumerate(clients):
        gen = torch.Generator().manual_seed(200 + i)
        noise = {k: torch.randn(v.shape, generator=gen) * 0.0005 for k, v in global_w.items()}
        delta = {k: base_dir[k] + noise[k] for k in global_w}
        updates.append(
            {
                "bank_id": cid,
                "delta": delta,
                "feature_schema_version": "v1.0.0",
                "model_version": "v0.1.0",
                "round_id": "r1",
                "privacy_mode": "P0",
                "is_masked_p3": False,
            }
        )
    return clients, sample_weights, updates


def test_trust_aware_matches_fedavg_when_all_honest() -> None:
    torch.manual_seed(7)
    global_w = get_clean_state_dict(GlobalMLP(input_dim=55))
    _, sample_weights, updates = _make_base_updates(global_w)

    trust_agg = TrustAwareAggregator()
    fedavg = FedAvgAggregator()
    assert isinstance(trust_agg, AggregatorStrategy)

    cfg = {
        "min_clients_quorum": 4,
        "expected_feature_schema_version": "v1.0.0",
        "expected_model_version": "v0.1.0",
        "expected_round_id": "r1",
        "known_honest_clients": ["bank_A", "bank_B", "bank_C", "bank_D"],
    }
    w_trust, m_trust = trust_agg.aggregate(global_w, updates, sample_weights, cfg)
    w_fedavg, _ = fedavg.aggregate(global_w, updates, sample_weights, cfg)

    assert m_trust["flagged_clients"] == []
    assert m_trust["honest_false_penalty_rate"] == 0.0
    max_diff = max(float((w_trust[k] - w_fedavg[k]).abs().max().item()) for k in global_w)
    assert max_diff < 1e-6


def test_trust_dual_trigger_vs_single_signal_and_poisoning() -> None:
    torch.manual_seed(7)
    global_w = get_clean_state_dict(GlobalMLP(input_dim=55))
    _, sample_weights, updates = _make_base_updates(global_w)
    trust_agg = TrustAwareAggregator()

    # 1. Single-signal-only deviation: large norm, EXACT same direction (cos ~ 1.0) -> NOT flagged under dual_trigger!
    scaled_only = [dict(u) for u in updates]
    scaled_only[3]["delta"] = {k: v * 10.0 for k, v in updates[3]["delta"].items()}
    _, m_single = trust_agg.aggregate(
        global_w,
        scaled_only,
        sample_weights,
        {"dual_trigger_required": True, "mad_z_threshold": 2.5, "cosine_similarity_threshold": 0.3},
    )
    assert m_single["client_diagnostics"]["bank_D"]["mad_flag"] is True
    assert m_single["client_diagnostics"]["bank_D"]["cos_flag"] is False
    assert "bank_D" not in m_single["flagged_clients"]

    # 2. Poisoned client: sign-flipped AND scaled -> triggers BOTH signals and gets weight 0.0!
    poisoned = [dict(u) for u in updates]
    poisoned[3]["delta"] = {k: v * -15.0 for k, v in updates[3]["delta"].items()}
    _, m_poison = trust_agg.aggregate(
        global_w,
        poisoned,
        sample_weights,
        {
            "dual_trigger_required": True,
            "mad_z_threshold": 2.5,
            "cosine_similarity_threshold": 0.3,
            "flagged_trust_score": 0.0,
            "known_honest_clients": ["bank_A", "bank_B", "bank_C"],
        },
    )
    assert "bank_D" in m_poison["flagged_clients"]
    assert m_poison["normalized_weights"]["bank_D"] == 0.0
    assert m_poison["honest_false_penalty_rate"] == 0.0


def test_trust_rejects_p3_masked_updates() -> None:
    torch.manual_seed(7)
    global_w = get_clean_state_dict(GlobalMLP(input_dim=55))
    _, sample_weights, updates = _make_base_updates(global_w)
    updates[0]["is_masked_p3"] = True

    with pytest.raises(ValueError, match="P3-masked"):
        TrustAwareAggregator().aggregate(global_w, updates, sample_weights, {})


def test_secagg_sim_sum_invariance_and_dropout_abort() -> None:
    torch.manual_seed(7)
    global_w = get_clean_state_dict(GlobalMLP(input_dim=55))
    clients, sample_weights, updates = _make_base_updates(global_w)

    secagg = SecAggSimAggregator()
    assert isinstance(secagg, AggregatorStrategy)

    total_sw = sum(sample_weights.values())
    norm_w = {c: sample_weights[c] / total_sw for c in clients}

    masked_updates = [
        mask_client_delta(
            bank_id=u["bank_id"],
            delta=u["delta"],
            normalized_weight=norm_w[u["bank_id"]],
            round_clients=clients,
            round_seed=999,
            mask_scale=5.0,
            extra_metadata={
                "feature_schema_version": "v1.0.0",
                "model_version": "v0.1.0",
                "round_id": "r1",
            },
        )
        for u in updates
    ]

    cfg = {
        "expected_clients": clients,
        "expected_feature_schema_version": "v1.0.0",
        "expected_model_version": "v0.1.0",
        "expected_round_id": "r1",
    }
    w_secagg, m_secagg = secagg.aggregate(global_w, masked_updates, sample_weights, cfg)
    w_fedavg, _ = FedAvgAggregator().aggregate(global_w, updates, sample_weights, cfg)

    # Masked global == unmasked FedAvg global within strict tolerance!
    unmasked_sum = {k: w_fedavg[k] - global_w[k] for k in global_w}
    masked_sum = {k: w_secagg[k] - global_w[k] for k in global_w}
    ok, max_diff = verify_masked_sum_invariant(unmasked_sum, masked_sum, atol=1e-5, rtol=1e-4)
    assert ok is True
    assert max_diff < 1e-5
    assert m_secagg["trust_scoring_disabled"] is True
    assert m_secagg["server_view"] == "aggregate_only_simulation"
    assert m_secagg["dropout_recovery_implemented"] is False

    # Individual masked update must differ hugely from unmasked delta (privacy mask active).
    k0 = sorted(global_w.keys())[0]
    raw_scaled = updates[0]["delta"][k0].to(torch.float64) * norm_w["bank_A"]
    assert float((masked_updates[0]["delta"][k0] - raw_scaled).abs().max().item()) > 1.0

    # Dropout (3 of 4 clients) must abort cleanly with ValueError.
    with pytest.raises(ValueError, match="dropout"):
        secagg.aggregate(global_w, masked_updates[:3], sample_weights, cfg)
