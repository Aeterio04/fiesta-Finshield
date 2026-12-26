"""Real-service tests for ML-2 Day 3: E4, E5 MIA, Token Linkage & E7 (no dummy data)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest
import torch

from ml.experiments.e4_trust_robustness import _apply_attack
from ml.experiments.e7_heldout_typology import _build_incremental_channel_b_hints
from ml.federated.client_mlp import FederatedClientMLP
from ml.federated.trust import TrustAwareAggregator
from ml.features.schema import CONSORTIUM_CLIENTS, SHARED_CORE_COLUMNS, load_mlp_scaler, transform_for_mlp
from ml.models.global_mlp import build_global_mlp_from_config, get_clean_state_dict, load_clean_state_dict
from ml.privacy.membership_inference import (
    evaluate_membership_inference,
    train_overfit_stress_model,
)
from ml.privacy.token_linkage import evaluate_token_linkage_risk

DATA_DIR = Path("artifacts/data")
FEAT_DIR = Path("artifacts/data/features")
HAS_REAL_DATA = (DATA_DIR / "bank_A_train.parquet").exists() and (FEAT_DIR / "bank_A_train_shared.parquet").exists()


@pytest.mark.skipif(not HAS_REAL_DATA, reason="Requires local HI-Small artifacts under artifacts/data/.")
def test_e4_trust_aggregator_catches_scaled_sign_flip_on_real_hi_small_slice() -> None:
    scaler = load_mlp_scaler(DATA_DIR / "mlp_feature_scaler.json")
    input_dim = len(SHARED_CORE_COLUMNS)
    global_weights = get_clean_state_dict(build_global_mlp_from_config(input_dim=input_dim))
    rng = np.random.default_rng(42)

    updates = []
    sample_weights = {}
    for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
        df = pl.read_parquet(FEAT_DIR / f"{bank_id}_train_shared.parquet")
        y_all = df["is_laundering"].to_numpy().astype(np.int32)
        pos_idx = np.flatnonzero(y_all == 1)[:150]
        neg_idx = rng.choice(np.flatnonzero(y_all == 0), size=2000, replace=False)
        sel = np.concatenate([pos_idx, neg_idx])
        X_sub = transform_for_mlp(df.select(SHARED_CORE_COLUMNS)[sel.tolist()], scaler)
        y_sub = y_all[sel]

        client = FederatedClientMLP(bank_id=bank_id, input_dim=input_dim, feature_schema_version="v1.0.0")
        client.load_global_weights(global_weights, "v0", "v1.0.0")
        delta, meta = client.train_local(
            X_sub, y_sub, round_id="r01", job_id="test_e4", privacy_mode="P0",
            local_epochs=1, batch_size=256, lr=1e-3, clip_norm=1.0, seed=42 + b_idx,
        )
        delta_out, _ = _apply_attack("scaled_sign_flip_attack", bank_id, delta, clip_norm=1.0, scale_factor=5.0)
        updates.append(
            {
                "bank_id": bank_id,
                "delta": delta_out,
                "feature_schema_version": "v1.0.0",
                "model_version": "v0",
                "round_id": "r01",
                "privacy_mode": "P0",
                "sample_weight_policy": meta["sample_weight_policy"],
                "is_masked_p3": False,
            }
        )
        sample_weights[bank_id] = float(meta["effective_sample_weight"])

    trust = TrustAwareAggregator()
    _new_w, agg_meta = trust.aggregate(
        global_weights, updates, sample_weights,
        {
            "min_clients_quorum": 4,
            "expected_feature_schema_version": "v1.0.0",
            "expected_model_version": "v0",
            "expected_round_id": "r01",
            "known_honest_clients": ["bank_A", "bank_B", "bank_C"],
        },
    )
    diag = agg_meta["client_diagnostics"]
    # The sign-flipped update must have negative/low cosine similarity relative to honest median.
    assert diag["bank_D"]["cosine_sim_to_median"] < 0.0
    assert diag["bank_D"]["cos_flag"] is True
    assert agg_meta["honest_false_penalty_rate"] is not None


@pytest.mark.skipif(not HAS_REAL_DATA, reason="Requires local HI-Small artifacts under artifacts/data/.")
def test_mia_catches_real_overfit_global_mlp_and_zero_false_alarm_on_matched() -> None:
    scaler = load_mlp_scaler(DATA_DIR / "mlp_feature_scaler.json")
    tr = pl.read_parquet(FEAT_DIR / "bank_A_train_shared.parquet")
    te = pl.read_parquet(FEAT_DIR / "bank_A_test_shared.parquet")
    rng = np.random.default_rng(42)

    def pick(df: pl.DataFrame, n_pos: int, n_neg: int) -> tuple[np.ndarray, np.ndarray]:
        y = df["is_laundering"].to_numpy().astype(np.int32)
        p_i = np.flatnonzero(y == 1)[:n_pos]
        n_i = rng.choice(np.flatnonzero(y == 0), size=n_neg, replace=False)
        sel = np.concatenate([p_i, n_i])
        return transform_for_mlp(df.select(SHARED_CORE_COLUMNS)[sel.tolist()], scaler), y[sel]

    X_m, y_m = pick(tr, 80, 1200)
    X_nm, y_nm = pick(te, 80, 1200)

    from ml.models.global_mlp import GlobalMLP
    w_ov, mem_probs = train_overfit_stress_model(X_m, y_m, epochs=120, lr=5e-3, batch_size=64, seed=42)
    m = GlobalMLP(input_dim=X_m.shape[1], dropout=0.0)
    load_clean_state_dict(m, w_ov, check_finite=True)
    m.eval()
    with torch.no_grad():
        nm_probs = torch.sigmoid(m(torch.as_tensor(X_nm, dtype=torch.float32))).numpy().reshape(-1)

    res = evaluate_membership_inference(mem_probs, y_m, nm_probs, y_nm, seed=42)
    assert res["lr_attack_auc"] > 0.65
    assert res["loss_gap_nonmem_minus_mem"] > 0.20
    assert res["positive_only"]["loss_attack_auc"] is not None
    assert res["positive_only"]["loss_attack_auc"] > 0.85

    # Control: identical distributions produce attack AUC near chance (0.50).
    same_res = evaluate_membership_inference(nm_probs[:600], y_nm[:600], nm_probs[600:], y_nm[600:], seed=42)
    assert 0.40 <= same_res["loss_attack_auc"] <= 0.60


@pytest.mark.skipif(not HAS_REAL_DATA, reason="Requires local HI-Small artifacts under artifacts/data/.")
def test_token_linkage_risk_real_hi_small_m5_leaks_more_and_no_raw_ids(tmp_path: Path) -> None:
    out = tmp_path / "linkage.json"
    res = evaluate_token_linkage_risk(
        data_dir=DATA_DIR,
        out_json=out,
        max_accounts_per_period=5000,
        eval_sample_size=300,
        seed=42,
    )
    assert res["raw_ids_emitted"] is False
    assert res["m5_baseline_status"] == "disabled"
    coarse = res["channel_b_coarse_baseline"]
    m5 = res["m5_style_behaviour_fingerprint"]
    assert m5["top1_accuracy"] > coarse["top1_accuracy"]
    assert m5["singleton_uniqueness_rate"] >= coarse["singleton_uniqueness_rate"]
    # Verify no raw composite key marker leaked into serialized JSON text.
    raw_text = out.read_text(encoding="utf-8")
    assert "src_entity_key" not in raw_text


def test_e7_channel_b_release_gate_blocks_single_bank_tokens(tmp_path: Path) -> None:
    # Build minimal temp parquets with the exact HI-Small schema (no labels/patterns!).
    for split in ("train", "val", "test"):
        for bank_id in CONSORTIUM_CLIENTS:
            if bank_id == "bank_A" and split == "train":
                df = pl.DataFrame(
                    {
                        "src_entity_key": ["k_shared", "k_solo_A"],
                        "dst_entity_key": ["k_dest_B", "k_solo_A2"],
                        "dst_client": ["bank_B", "bank_A"],
                    }
                )
            elif bank_id == "bank_B" and split == "train":
                df = pl.DataFrame(
                    {
                        "src_entity_key": ["k_dest_B"],
                        "dst_entity_key": ["k_shared"],
                        "dst_client": ["bank_A"],
                    }
                )
            else:
                df = pl.DataFrame(
                    {"src_entity_key": [], "dst_entity_key": [], "dst_client": []},
                    schema={"src_entity_key": pl.String, "dst_entity_key": pl.String, "dst_client": pl.String},
                )
            df.write_parquet(tmp_path / f"{bank_id}_{split}.parquet")

    tmaps, hints_by_split, meta = _build_incremental_channel_b_hints(tmp_path, b"0" * 32)
    released_tokens = {h.token for h in hints_by_split["train"]}
    assert tmaps["bank_A"]["k_shared"] in released_tokens
    assert tmaps["bank_A"]["k_dest_B"] in released_tokens
    # Single-bank tokens MUST be suppressed by the k >= 2 release gate.
    assert tmaps["bank_A"]["k_solo_A"] not in released_tokens
    assert tmaps["bank_A"]["k_solo_A2"] not in released_tokens
    assert meta["train"]["uses_labels"] is False
    assert meta["train"]["uses_pattern_sidecar"] is False
