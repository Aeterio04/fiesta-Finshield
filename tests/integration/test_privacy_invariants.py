"""Integration privacy invariants & PRD §8.16 / §16 honest-claims audit (ML-2 Day 4).

Tests run against real HI-Small artifacts and production ML/privacy services:
  1. P3 pairwise-mask sum invariance on real 4-bank GlobalMLP deltas.
  2. P3 hard incompatibility with per-client TrustAwareAggregator & clean dropout abort.
  3. Cumulative RDP privacy accountant monotonicity, track isolation & persistence across 3 outer cycles.
  4. Real HI-Small MIA overfit stress test detects positive-row memorization.
  5. Automated honest-claims & zero-PII audit across all artifacts/experiments/*.json.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
import torch
import yaml

from ml.federated.client_mlp import FederatedClientMLP
from ml.federated.fedavg import FedAvgAggregator
from ml.federated.secagg_sim import (
    SecAggSimAggregator,
    generate_pairwise_masks,
    mask_client_delta,
    verify_masked_sum_invariant,
)
from ml.federated.trust import TrustAwareAggregator
from ml.features.schema import CONSORTIUM_CLIENTS, SHARED_CORE_COLUMNS, load_mlp_scaler, transform_for_mlp
from ml.models.global_mlp import GlobalMLP, build_global_mlp_from_config, get_clean_state_dict, load_clean_state_dict
from ml.privacy.membership_inference import evaluate_membership_inference, train_overfit_stress_model
from ml.privacy.privacy_accounting import CumulativePrivacyAccountant

DATA_DIR = Path("artifacts/data")
FEAT_DIR = Path("artifacts/data/features")
EXP_DIR = Path("artifacts/experiments")
MOCK_DIR = Path("artifacts/mock")

HAS_REAL_DATA = (FEAT_DIR / "bank_A_train_shared.parquet").exists() and (DATA_DIR / "mlp_feature_scaler.json").exists()


def _collect_real_4bank_deltas(max_rows: int = 1200, seed: int = 42) -> tuple[dict[str, torch.Tensor], list[dict[str, Any]], dict[str, float]]:
    scaler = load_mlp_scaler(DATA_DIR / "mlp_feature_scaler.json")
    input_dim = len(SHARED_CORE_COLUMNS)
    global_weights = get_clean_state_dict(build_global_mlp_from_config(input_dim=input_dim))
    rng = np.random.default_rng(seed)

    updates: list[dict[str, Any]] = []
    sample_weights: dict[str, float] = {}
    for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
        df = pl.read_parquet(FEAT_DIR / f"{bank_id}_train_shared.parquet")
        y_all = df["is_laundering"].to_numpy().astype(np.int32)
        pos_idx = np.flatnonzero(y_all == 1)[:120]
        neg_idx = rng.choice(np.flatnonzero(y_all == 0), size=max_rows - pos_idx.size, replace=False)
        sel = np.concatenate([pos_idx, neg_idx])
        X_sub = transform_for_mlp(df.select(SHARED_CORE_COLUMNS)[sel.tolist()], scaler)
        y_sub = y_all[sel]

        client = FederatedClientMLP(bank_id=bank_id, input_dim=input_dim, feature_schema_version="v1.0.0")
        client.load_global_weights(global_weights, "v0", "v1.0.0")
        delta, meta = client.train_local(
            X_sub, y_sub, round_id="r01", job_id="p3_int_test", privacy_mode="P0",
            local_epochs=1, batch_size=256, lr=1e-3, clip_norm=1.0, seed=seed + b_idx,
        )
        updates.append(
            {
                "bank_id": bank_id,
                "delta": delta,
                "feature_schema_version": "v1.0.0",
                "model_version": "v0",
                "round_id": "r01",
                "privacy_mode": "P0",
                "sample_weight_policy": meta["sample_weight_policy"],
                "is_masked_p3": False,
            }
        )
        sample_weights[bank_id] = float(meta["effective_sample_weight"])
    return global_weights, updates, sample_weights


@pytest.mark.skipif(not HAS_REAL_DATA, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_p3_masked_sum_invariance_trust_rejection_and_dropout_abort_real_deltas() -> None:
    """P3 pairwise-mask sum == unmasked FedAvg on real HI-Small deltas; rejects trust scoring & dropouts."""
    global_weights, unmasked_updates, sample_weights = _collect_real_4bank_deltas()
    plain_deltas = {u["bank_id"]: u["delta"] for u in unmasked_updates}

    # Verify exact pairwise-mask cancellation on real 4-bank deltas via mask_client_delta.
    uniform_sw = {b: 1.0 for b in CONSORTIUM_CLIENTS}
    p3_updates = [
        mask_client_delta(
            bank_id=u["bank_id"],
            delta=u["delta"],
            normalized_weight=0.25,
            round_clients=list(CONSORTIUM_CLIENTS),
            round_seed=42,
            extra_metadata={
                "feature_schema_version": "v1.0.0",
                "model_version": "v0",
                "round_id": "r01",
                "sample_weight_policy": "secure_agg",
            },
        )
        for u in unmasked_updates
    ]
    unmasked_sum = {
        k: sum(0.25 * plain_deltas[b][k].to(dtype=torch.float64) for b in CONSORTIUM_CLIENTS)
        for k in global_weights
    }
    masked_sum = {
        k: sum(u["delta"][k].to(dtype=torch.float64) for u in p3_updates)
        for k in global_weights
    }
    inv_ok, max_diff = verify_masked_sum_invariant(unmasked_sum, masked_sum, atol=1.0e-5, rtol=1.0e-4)
    assert inv_ok is True, f"P3 masked sum invariance violated: max_abs_diff={max_diff}"

    # Verify SecAggSimAggregator matches uniform FedAvg within tolerance.
    fedavg_w, _ = FedAvgAggregator().aggregate(
        global_weights, unmasked_updates, uniform_sw,
        {"min_clients_quorum": 4, "expected_feature_schema_version": "v1.0.0", "expected_model_version": "v0", "expected_round_id": "r01"},
    )
    secagg = SecAggSimAggregator()
    p3_w, p3_meta = secagg.aggregate(
        global_weights, p3_updates, uniform_sw,
        {
            "expected_clients": list(CONSORTIUM_CLIENTS),
            "expected_feature_schema_version": "v1.0.0",
            "expected_model_version": "v0",
            "expected_round_id": "r01",
        },
    )
    for k in global_weights:
        assert torch.allclose(p3_w[k], fedavg_w[k], atol=1.0e-5, rtol=1.0e-4), f"P3 mismatch on layer {k}"
    assert p3_meta.get("trust_scoring_compatible", False) is False
    assert "simulation" in json.dumps(p3_meta).lower()

    # TrustAwareAggregator MUST hard-reject P3-masked updates.
    with pytest.raises(ValueError, match="P3"):
        TrustAwareAggregator().aggregate(
            global_weights, p3_updates, uniform_sw,
            {"min_clients_quorum": 4, "expected_feature_schema_version": "v1.0.0", "expected_model_version": "v0", "expected_round_id": "r01"},
        )

    # Client dropout MUST abort cleanly with zero partial aggregation.
    with pytest.raises(ValueError):
        secagg.aggregate(
            global_weights, p3_updates[:3], uniform_sw,
            {
                "expected_clients": list(CONSORTIUM_CLIENTS),
                "expected_feature_schema_version": "v1.0.0",
                "expected_model_version": "v0",
                "expected_round_id": "r01",
            },
        )


def test_cumulative_rdp_accountant_3_outer_cycles_isolation_and_persistence(tmp_path: Path) -> None:
    """Cumulative RDP stays monotonic across all 3 outer cycles & keeps P1/P2 strictly separate."""
    sched = yaml.safe_load(Path("configs/mlops_schedule.yaml").read_text(encoding="utf-8"))
    cycles = sched["outer_cadence"]["cycles"]
    assert len(cycles) == 3

    acct = CumulativePrivacyAccountant(record_delta=1.0e-5, client_delta=0.05)
    prev_rec_eps = 0.0
    prev_cli_eps = 0.0
    state_path = tmp_path / "acct_state.json"

    for cyc in cycles:
        cid = int(cyc["cycle_id"])
        rec_ev = acct.record_p2_cycle(
            cycle_id=cid,
            sample_rate=0.01,
            noise_multiplier=1.1,
            steps=40,
            clipping_norm=1.0,
            dataset_size=40_000,
            epochs=1,
            composition_period=f"cycles_1_to_{cid}",
        )
        cli_ev = acct.record_p1_round(
            cycle_id=cid,
            round_id=f"c{cid}_r01",
            noise_multiplier=1.2,
            clipping_norm=1.0,
            steps=2,
            sample_rate=1.0,
            composition_period=f"cycles_1_to_{cid}",
        )
        rec_sum = acct.get_record_level_summary()
        cli_sum = acct.get_client_level_summary()
        assert rec_sum["epsilon"] > prev_rec_eps
        assert cli_sum["epsilon"] > prev_cli_eps
        assert rec_sum["privacy_unit"] == "transaction_record"
        assert cli_sum["privacy_unit"] == "participating_client"
        for field in ("mechanism", "privacy_unit", "accountant", "epsilon", "delta", "sample_rate", "composition_period"):
            assert field in rec_sum and rec_sum[field] is not None
            assert field in cli_sum and cli_sum[field] is not None
        prev_rec_eps = float(rec_sum["epsilon"])
        prev_cli_eps = float(cli_sum["epsilon"])
        assert cid in rec_sum["cycles_recorded"] and cid in cli_sum["cycles_recorded"]

        # Persist and reload between every outer cycle to prove stateful continuity.
        acct.save_state(state_path)
        acct = CumulativePrivacyAccountant.load_state(state_path)

    final_rec = acct.get_record_level_summary()
    final_cli = acct.get_client_level_summary()
    assert final_rec["cycles_recorded"] == [1, 2, 3]
    assert final_cli["cycles_recorded"] == [1, 2, 3]


@pytest.mark.skipif(not HAS_REAL_DATA, reason="Requires real HI-Small artifacts under artifacts/data/.")
def test_mia_overfit_stress_test_catches_real_memorization() -> None:
    """Positive control: controlled overfit GlobalMLP triggers unmistakable positive-row MIA AUC."""
    scaler = load_mlp_scaler(DATA_DIR / "mlp_feature_scaler.json")
    tr = pl.read_parquet(FEAT_DIR / "bank_A_train_shared.parquet")
    te = pl.read_parquet(FEAT_DIR / "bank_A_test_shared.parquet")
    rng = np.random.default_rng(42)

    def pick(df: pl.DataFrame, n_pos: int, n_neg: int) -> tuple[np.ndarray, np.ndarray]:
        y = df["is_laundering"].to_numpy().astype(np.int32)
        sel = np.concatenate([np.flatnonzero(y == 1)[:n_pos], rng.choice(np.flatnonzero(y == 0), size=n_neg, replace=False)])
        return transform_for_mlp(df.select(SHARED_CORE_COLUMNS)[sel.tolist()], scaler), y[sel]

    Xm, ym = pick(tr, 80, 1200)
    Xnm, ynm = pick(te, 80, 1200)
    w_ov, mem_probs = train_overfit_stress_model(Xm, ym, epochs=120, lr=5.0e-3, batch_size=64, seed=42)
    m = GlobalMLP(input_dim=Xm.shape[1], dropout=0.0)
    load_clean_state_dict(m, w_ov, check_finite=True)
    m.eval()
    with torch.no_grad():
        nm_probs = torch.sigmoid(m(torch.as_tensor(Xnm, dtype=torch.float32))).numpy().reshape(-1)
    res = evaluate_membership_inference(mem_probs, ym, nm_probs, ynm, seed=42)
    assert res["positive_only"]["loss_attack_auc"] > 0.85
    assert res["loss_gap_nonmem_minus_mem"] > 0.20


def _assert_no_bare_epsilon(obj: Any, path: str = "$") -> None:
    """Recursively verify any dict reporting epsilon includes PRD §8.10 privacy context."""
    if isinstance(obj, dict):
        # Allow nested per-bank epsilon maps or scalar epsilon curve points only when accompanied by context.
        if "epsilon" in obj and isinstance(obj["epsilon"], (int, float)):
            # Require at least privacy_unit + delta + accountant on same object (or mode P0 where epsilon is None).
            required = {"privacy_unit", "delta", "accountant"}
            missing = required - set(obj.keys())
            assert not missing, f"Bare epsilon at {path} missing PRD §8.10 context fields: {sorted(missing)}"
        for k, v in obj.items():
            _assert_no_bare_epsilon(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _assert_no_bare_epsilon(item, f"{path}[{i}]")


def test_honest_claims_and_zero_pii_audit_across_all_experiment_artifacts() -> None:
    """PRD §8.16 & §16 automated audit across all generated experiment JSONs."""
    forbidden_pii_tokens = ("src_account", "dst_account", "Entity ID", "Entity Name", "src_entity_key", "dst_entity_key")
    exp_files = sorted(EXP_DIR.glob("*.json")) if EXP_DIR.exists() else []
    assert len(exp_files) > 0, "No experiment artifacts found under artifacts/experiments/."

    for jf in exp_files:
        text = jf.read_text(encoding="utf-8")
        for bad in forbidden_pii_tokens:
            assert bad not in text, f"Forbidden PII/key token '{bad}' found in {jf}"
        data = json.loads(text)
        # Skip mock/non-DP metadata containers; enforce no bare epsilon on all experiment artifacts.
        if jf.name in {"e3_privacy_utility.json", "e5_membership_inference.json"}:
            _assert_no_bare_epsilon(data, str(jf.name))

        if jf.name == "token_linkage_risk.json":
            assert data["raw_ids_emitted"] is False
            assert data["m5_baseline_status"] == "disabled"
        elif jf.name == "e4_trust_robustness.json":
            assert "not general byzantine resilience" in data["honest_claims_note"].lower()
        elif jf.name == "e5_membership_inference.json":
            assert "does not prove zero information leakage" in data["honest_claims_note"].lower()
        elif jf.name.startswith("e7_heldout_typology"):
            comp = data["comparison_summary"]
            for ch in ("local_only_control", "mlp_only_channel_a", "graph_only_channel_b", "combined_fusion"):
                assert ch in comp, f"Missing isolated channel '{ch}' in {jf.name}"
