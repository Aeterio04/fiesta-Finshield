"""Synthetic-tensor Day 1 unit tests for ML-2: GlobalMLP, FedAvg/FedProx, P0-P2, and RDP accounting."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from opacus.validators import ModuleValidator
import pytest
import torch
from torch import nn
from torch.utils.data import TensorDataset

from ml.federated.client_mlp import (
    FederatedClientMLP,
    compute_effective_sample_weight,
)
from ml.federated.fedavg import FedAvgAggregator, fedavg_aggregate_weights
from ml.models.global_mlp import (
    GlobalMLP,
    build_global_mlp_from_config,
    build_loss_fn,
    compute_shared_core_dim,
    compute_state_dict_sha256,
    get_clean_state_dict,
    validate_state_dict_compatible,
)
from ml.privacy.dp_training import train_client_dp
from ml.privacy.privacy_accounting import CumulativePrivacyAccountant
from ml.privacy.update_clipping import (
    add_gaussian_noise_p1,
    apply_channel_a_protection,
    clip_update_l2,
    compute_global_l2_norm,
)
from shared.interfaces.aggregator import AggregatorStrategy
from shared.schemas.messages import M2ProtectedModelUpdate, PrivacyMode, SampleWeightPolicy


def _make_synthetic_batch(n: int = 256, d: int = 55, pos_frac: float = 0.05, seed: int = 42):
    gen = torch.Generator().manual_seed(seed)
    X = torch.randn(n, d, generator=gen, dtype=torch.float32)
    n_pos = max(2, int(n * pos_frac))
    y = torch.zeros(n, dtype=torch.float32)
    y[:n_pos] = 1.0
    # Slight linear signal so loss & PR-AUC behave meaningfully.
    X[:n_pos, 0] += 2.0
    perm = torch.randperm(n, generator=gen)
    return X[perm], y[perm]


def test_global_mlp_architecture_and_opacus_compatibility() -> None:
    shared_dim = compute_shared_core_dim(Path("configs/feature_schema_v1.yaml"))
    assert shared_dim == 55

    torch.manual_seed(42)
    model = build_global_mlp_from_config(input_dim=shared_dim)
    assert isinstance(model, GlobalMLP)
    assert model.hidden_dims == (128, 64, 32)
    assert model.dropout == pytest.approx(0.2)
    assert model.normalization == "layernorm"

    # Zero BatchNorm layers; LayerNorm present.
    assert not any(isinstance(m, (nn.BatchNorm1d, nn.BatchNorm2d, nn.BatchNorm3d)) for m in model.modules())
    assert sum(1 for m in model.modules() if isinstance(m, nn.LayerNorm)) == 3

    # Opacus strict validator passes with zero fixes required.
    assert ModuleValidator.validate(model, strict=True) == []

    X, _ = _make_synthetic_batch(n=16, d=shared_dim)
    logits = model(X)
    probs = model.predict_proba(X)
    assert logits.shape == (16, 1)
    assert probs.shape == (16, 1)
    assert torch.all((probs >= 0.0) & (probs <= 1.0))


def test_state_dict_hash_and_validation_fail_closed() -> None:
    torch.manual_seed(42)
    m1 = GlobalMLP(input_dim=55)
    w1 = get_clean_state_dict(m1)
    torch.manual_seed(42)
    m2 = GlobalMLP(input_dim=55)
    w2 = get_clean_state_dict(m2)

    assert compute_state_dict_sha256(w1) == compute_state_dict_sha256(w2)

    # Perturb single float -> hash changes.
    w_mod = {k: v.clone() for k, v in w1.items()}
    first_key = sorted(w_mod.keys())[0]
    w_mod[first_key].view(-1)[0] += 1e-4
    assert compute_state_dict_sha256(w_mod) != compute_state_dict_sha256(w1)

    # NaN rejected.
    w_nan = {k: v.clone() for k, v in w1.items()}
    w_nan[first_key].view(-1)[0] = float("nan")
    with pytest.raises(ValueError, match="Non-finite"):
        validate_state_dict_compatible(w_nan, w1)

    # Shape mismatch rejected.
    w_bad_shape = {k: v.clone() for k, v in w1.items()}
    w_bad_shape[first_key] = torch.zeros(1)
    with pytest.raises(ValueError, match="Shape mismatch"):
        validate_state_dict_compatible(w_bad_shape, w1)


def test_sample_weight_policies() -> None:
    assert compute_effective_sample_weight(814_864, SampleWeightPolicy.EXACT) == 814_864.0
    assert compute_effective_sample_weight(814_864, SampleWeightPolicy.CAPPED, cap_value=250_000) == 250_000.0
    assert (
        compute_effective_sample_weight(
            123_456, SampleWeightPolicy.BUCKETED, cap_value=250_000, bucket_size=50_000
        )
        == 100_000.0
    )
    assert (
        compute_effective_sample_weight(
            814_864, SampleWeightPolicy.BUCKETED, cap_value=250_000, bucket_size=50_000
        )
        == 250_000.0
    )
    assert compute_effective_sample_weight(12_000, SampleWeightPolicy.SECURE_AGG) == 1.0


def test_client_mlp_delta_fedprox_and_m2_contract() -> None:
    torch.manual_seed(42)
    server_model = GlobalMLP(input_dim=55)
    global_w = get_clean_state_dict(server_model)
    X, y = _make_synthetic_batch(n=128, d=55, seed=7)

    c_avg = FederatedClientMLP("bank_A", input_dim=55, feature_schema_version="v1.0.0")
    c_avg.load_global_weights(global_w, model_version="v0.1.0", feature_schema_version="v1.0.0")
    delta_avg, meta_avg = c_avg.train_local(
        X, y, round_id="r1", job_id="j1", privacy_mode=PrivacyMode.P0, local_epochs=1, batch_size=64, fedprox_mu=0.0
    )

    c_prox = FederatedClientMLP("bank_A", input_dim=55, feature_schema_version="v1.0.0")
    c_prox.load_global_weights(global_w, model_version="v0.1.0", feature_schema_version="v1.0.0")
    delta_prox, _ = c_prox.train_local(
        X, y, round_id="r1", job_id="j1", privacy_mode=PrivacyMode.P0, local_epochs=1, batch_size=64, fedprox_mu=0.1
    )

    # FedProx produces strictly different updates from plain FedAvg.
    diff = max(float((delta_avg[k] - delta_prox[k]).abs().max().item()) for k in delta_avg)
    assert diff > 0.0

    # Outbound metadata maps cleanly to frozen M2ProtectedModelUpdate Pydantic schema.
    m2 = M2ProtectedModelUpdate(
        round_id=meta_avg["round_id"],
        job_id=meta_avg["job_id"],
        model_version=meta_avg["model_version"],
        feature_schema_version=meta_avg["feature_schema_version"],
        privacy_mode=PrivacyMode(meta_avg["privacy_mode"]),
        update_clip_norm=meta_avg["update_clip_norm"],
        effective_sample_weight=meta_avg["effective_sample_weight"],
        sample_weight_policy=SampleWeightPolicy(meta_avg["sample_weight_policy"]),
        delta_ref="inmem://bank_A/r1",
        is_masked_p3=meta_avg["is_masked_p3"],
        client_dp_epsilon=meta_avg["client_dp_epsilon"],
        record_dp_epsilon=meta_avg["record_dp_epsilon"],
    )
    assert m2.effective_sample_weight == 50_000.0  # Bucketed floor hides exact n=128.
    assert "X_train" not in meta_avg and "n_local" not in meta_avg

    # Evaluate local helper returns bounded aggregate dict only.
    metrics = c_avg.evaluate_local(global_w, X, y)
    assert metrics["sample_count"] == 128
    assert metrics["pr_auc"] is not None


def test_fedavg_aggregator_equivalence_and_rejections() -> None:
    agg = FedAvgAggregator()
    assert isinstance(agg, AggregatorStrategy)

    torch.manual_seed(42)
    global_w = get_clean_state_dict(GlobalMLP(input_dim=55))
    client_ids = ["bank_A", "bank_B", "bank_C", "bank_D"]
    sample_weights = {"bank_A": 100_000.0, "bank_B": 150_000.0, "bank_C": 50_000.0, "bank_D": 200_000.0}

    local_weights_list = []
    client_updates = []
    for idx, cid in enumerate(client_ids):
        gen = torch.Generator().manual_seed(100 + idx)
        delta = {k: torch.randn(v.shape, generator=gen) * 0.01 for k, v in global_w.items()}
        local_w = {k: global_w[k] + delta[k] for k in global_w}
        local_weights_list.append(local_w)
        client_updates.append(
            {
                "bank_id": cid,
                "delta": delta,
                "feature_schema_version": "v1.0.0",
                "model_version": "v0.1.0",
                "round_id": "r1",
                "privacy_mode": "P0",
                "sample_weight_policy": "bucketed",
                "is_masked_p3": False,
            }
        )

    cfg = {
        "min_clients_quorum": 4,
        "expected_feature_schema_version": "v1.0.0",
        "expected_model_version": "v0.1.0",
        "expected_round_id": "r1",
    }
    new_global_delta, meta = agg.aggregate(global_w, client_updates, sample_weights, cfg)
    new_global_full = fedavg_aggregate_weights(
        local_weights_list, [sample_weights[c] for c in client_ids]
    )

    max_diff = max(float((new_global_delta[k] - new_global_full[k]).abs().max().item()) for k in global_w)
    assert max_diff < 1e-6
    assert meta["num_participants"] == 4
    assert sum(meta["normalized_weights"].values()) == pytest.approx(1.0)
    assert meta["new_global_checksum_sha256"] == compute_state_dict_sha256(new_global_delta)

    # Below-quorum rejected.
    with pytest.raises(ValueError, match="quorum"):
        agg.aggregate(global_w, client_updates[:3], sample_weights, cfg)

    # Duplicate client rejected.
    dup = client_updates[:3] + [client_updates[0]]
    with pytest.raises(ValueError, match="Duplicate"):
        agg.aggregate(global_w, dup, sample_weights, cfg)

    # Schema mismatch rejected.
    bad_schema = [dict(u) for u in client_updates]
    bad_schema[1]["feature_schema_version"] = "v9.9.9"
    with pytest.raises(ValueError, match="schema mismatch"):
        agg.aggregate(global_w, bad_schema, sample_weights, cfg)

    # P3-masked update rejected in unmasked FedAvgAggregator.
    p3_bad = [dict(u) for u in client_updates]
    p3_bad[0]["is_masked_p3"] = True
    with pytest.raises(ValueError, match="P3-masked"):
        agg.aggregate(global_w, p3_bad, sample_weights, cfg)

    # NaN delta rejected.
    nan_bad = [dict(u) for u in client_updates]
    first_k = sorted(global_w.keys())[0]
    bad_d = {k: v.clone() for k, v in client_updates[0]["delta"].items()}
    bad_d[first_k].view(-1)[0] = float("nan")
    nan_bad[0]["delta"] = bad_d
    with pytest.raises(ValueError, match="Non-finite"):
        agg.aggregate(global_w, nan_bad, sample_weights, cfg)


def test_clipping_and_p0_p1_p3_protection() -> None:
    torch.manual_seed(0)
    big_delta = {"layer.weight": torch.ones(100, 100)}  # norm = 100.0
    clipped, clip_meta = clip_update_l2(big_delta, max_norm=1.0)
    assert clip_meta["was_clipped"] == 1.0
    assert compute_global_l2_norm(clipped) == pytest.approx(1.0, abs=1e-5)

    small_delta = {"layer.weight": torch.full((10,), 0.1)}  # norm ~ 0.316 < 1.0
    unchanged, s_meta = clip_update_l2(small_delta, max_norm=1.0)
    assert s_meta["clip_factor"] == 1.0
    assert torch.allclose(unchanged["layer.weight"], small_delta["layer.weight"])

    # P0 adds zero noise & never claims DP.
    p0_out, p0_meta = apply_channel_a_protection(small_delta, PrivacyMode.P0, clip_norm=1.0)
    assert p0_meta["formal_dp_guarantee"] is False
    assert p0_meta["noise_added"] is False
    assert torch.allclose(p0_out["layer.weight"], small_delta["layer.weight"])

    # P1 Gaussian noise empirical std matches sigma = noise_multiplier * clip_norm.
    zero_delta = {"w": torch.zeros(20_000)}
    gen1 = torch.Generator().manual_seed(123)
    noised1, n_meta = add_gaussian_noise_p1(zero_delta, clip_norm=1.0, noise_multiplier=1.2, generator=gen1)
    assert n_meta["sigma"] == pytest.approx(1.2)
    empirical_std = float(noised1["w"].std().item())
    assert 1.14 < empirical_std < 1.26

    # Reproducible with identical seed.
    gen2 = torch.Generator().manual_seed(123)
    noised2, _ = add_gaussian_noise_p1(zero_delta, clip_norm=1.0, noise_multiplier=1.2, generator=gen2)
    assert torch.equal(noised1["w"], noised2["w"])

    # P3 explicitly raises NotImplementedError on Day 1.
    with pytest.raises(NotImplementedError):
        apply_channel_a_protection(small_delta, PrivacyMode.P3, clip_norm=1.0)


def test_p2_opacus_dp_sgd_clean_keys_and_epsilon() -> None:
    torch.manual_seed(42)
    model = GlobalMLP(input_dim=55)
    ref_keys = set(get_clean_state_dict(model).keys())

    X, y = _make_synthetic_batch(n=256, d=55, pos_frac=0.05, seed=42)
    pos_cnt = int((y >= 0.5).sum().item())
    loss_fn = build_loss_fn(pos_count=pos_cnt, neg_count=len(y) - pos_cnt)

    trained_w, meta = train_client_dp(
        model=model,
        dataset=TensorDataset(X, y),
        epochs=2,
        batch_size=64,
        lr=1e-3,
        loss_fn=loss_fn,
        noise_multiplier=1.1,
        max_grad_norm=1.0,
        delta=1e-5,
        seed=42,
    )

    assert set(trained_w.keys()) == ref_keys
    assert not any(k.startswith("_module.") for k in trained_w.keys())
    assert np.isfinite(meta["mean_loss"])
    assert meta["epsilon_this_cycle"] > 0.0
    assert np.isfinite(meta["epsilon_this_cycle"])
    assert meta["privacy_unit"] == "transaction_record"
    assert meta["optimizer_steps"] > 0

    # End-to-end client_mlp P2 round produces clean delta & record_dp_epsilon.
    client = FederatedClientMLP("bank_B", input_dim=55)
    client.load_global_weights(get_clean_state_dict(GlobalMLP(input_dim=55)), "v0.1.0", "v1.0.0")
    p2_delta, p2_meta = client.train_local(
        X, y, round_id="r1", job_id="j1", privacy_mode=PrivacyMode.P2, local_epochs=1, batch_size=64
    )
    assert set(p2_delta.keys()) == ref_keys
    assert p2_meta["record_dp_epsilon"] > 0.0
    assert p2_meta["client_dp_epsilon"] is None
    assert compute_global_l2_norm(p2_delta) <= p2_meta["update_clip_norm"] + 1e-5


def test_cumulative_privacy_accountant_isolation_and_persistence(tmp_path: Path) -> None:
    acc = CumulativePrivacyAccountant(
        record_delta=1e-5,
        client_delta=0.05,
        max_record_epsilon=16.0,
        max_client_epsilon=32.0,
    )

    # P1 strictly forbids subsampling amplification in 4/4 sync protocol.
    with pytest.raises(ValueError, match="subsampling amplification is forbidden"):
        acc.record_p1_round(cycle_id=1, noise_multiplier=1.2, steps=1, sample_rate=0.5)

    # Record P2 Cycle 1 -> P1 must remain untouched (0.0).
    r1 = acc.record_p2_cycle(cycle_id=1, sample_rate=0.05, noise_multiplier=1.1, steps=20, clipping_norm=1.0)
    assert r1["epsilon"] > 0.0
    assert acc.get_client_level_summary()["epsilon"] == 0.0
    assert r1["privacy_unit"] == "transaction_record"
    assert r1["formal_dp_guarantee"] is True

    # Persist state and reload to compose Cycle 2.
    state_file = tmp_path / "accountant_state.json"
    acc.save_state(state_file)
    reloaded = CumulativePrivacyAccountant.load_state(state_file)

    r2_in_mem = acc.record_p2_cycle(cycle_id=2, sample_rate=0.05, noise_multiplier=1.1, steps=20, clipping_norm=1.0)
    r2_reloaded = reloaded.record_p2_cycle(
        cycle_id=2, sample_rate=0.05, noise_multiplier=1.1, steps=20, clipping_norm=1.0
    )
    assert r2_reloaded["epsilon"] == pytest.approx(r2_in_mem["epsilon"], abs=1e-9)
    assert r2_reloaded["epsilon"] > r1["epsilon"]
    assert r2_reloaded["cycles_recorded"] == [1, 2]
    assert r2_reloaded["total_steps_or_rounds"] == 40

    # Record P1 rounds -> P2 must remain untouched.
    p2_before = reloaded.get_record_level_summary()["epsilon"]
    c1 = reloaded.record_p1_round(cycle_id=1, noise_multiplier=1.2, steps=5, sample_rate=1.0, clipping_norm=1.0)
    assert c1["epsilon"] > 0.0
    assert c1["subsampling_amplification_applied"] is False
    assert c1["privacy_unit"] == "participating_client"
    assert reloaded.get_record_level_summary()["epsilon"] == pytest.approx(p2_before, abs=1e-12)

    # Full summary carries all required PRD §8.10 context fields.
    summary = reloaded.get_summary()
    for track_key in ("record_level_dp", "client_level_dp"):
        track = summary[track_key]
        for field in (
            "mode",
            "mechanism",
            "privacy_unit",
            "accountant",
            "epsilon",
            "delta",
            "sample_rate",
            "noise_multiplier",
            "clipping_norm",
            "total_steps_or_rounds",
            "composition_period",
            "formal_dp_guarantee",
            "budget_limit",
            "within_budget",
            "limitations_note",
        ):
            assert field in track

    # Verify budget exhaustion flag triggers cleanly.
    tight = CumulativePrivacyAccountant(max_record_epsilon=0.01)
    over = tight.record_p2_cycle(cycle_id=1, sample_rate=0.2, noise_multiplier=0.5, steps=10, clipping_norm=1.0)
    assert over["within_budget"] is False
