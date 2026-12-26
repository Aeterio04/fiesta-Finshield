"""Experiment E5: Membership Inference Attack (P0 vs P2 Opacus DP + Overfit Stress Test).

Design reference: docs/general/ml2_day3_experiment_designs.md#e5 (PRD §8.10, §12.5).
Runs against real HI-Small models, real Opacus DP-SGD training via FederatedClientMLP,
and CumulativePrivacyAccountant.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score
import torch

from ml.experiments.runner import (
    load_seeds_config,
    save_experiment_artifact,
    set_all_seeds,
)
from ml.federated.client_mlp import FederatedClientMLP
from ml.federated.fedavg import FedAvgAggregator
from ml.features.schema import (
    CONSORTIUM_CLIENTS,
    SHARED_CORE_COLUMNS,
    load_mlp_scaler,
    transform_for_mlp,
)
from ml.models.global_mlp import (
    build_global_mlp_from_config,
    get_clean_state_dict,
    load_clean_state_dict,
)
from ml.privacy.membership_inference import (
    evaluate_membership_inference,
    train_overfit_stress_model,
)
from ml.privacy.privacy_accounting import CumulativePrivacyAccountant


@torch.no_grad()
def _predict_probs(
    weights: dict[str, torch.Tensor],
    X: np.ndarray,
    batch_size: int = 8192,
    dropout: float | None = None,
) -> np.ndarray:
    if dropout is None:
        model = build_global_mlp_from_config(input_dim=int(X.shape[1]))
    else:
        from ml.models.global_mlp import GlobalMLP
        model = GlobalMLP(input_dim=int(X.shape[1]), dropout=float(dropout))
    load_clean_state_dict(model, weights, check_finite=True)
    model.eval()
    n = int(X.shape[0])
    out = np.empty(n, dtype=np.float64)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        bx = torch.as_tensor(X[start:end], dtype=torch.float32)
        out[start:end] = torch.sigmoid(model(bx)).numpy().reshape(-1)
    return out


def _load_clean_checkpoint_weights(ckpt_path: Path) -> dict[str, torch.Tensor]:
    raw = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
    if isinstance(raw, dict) and "state_dict" in raw:
        sd = raw["state_dict"]
    else:
        sd = raw
    return {k: v.detach().to(device="cpu", dtype=torch.float32) for k, v in sd.items()}


def _sample_balanced_slice(
    X: np.ndarray,
    y: np.ndarray,
    n_pos: int,
    n_neg: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pos_idx = np.flatnonzero(y == 1)
    neg_idx = np.flatnonzero(y == 0)
    take_pos = min(int(n_pos), int(pos_idx.size))
    take_neg = min(int(n_neg), int(neg_idx.size))
    sel_pos = rng.choice(pos_idx, size=take_pos, replace=False)
    sel_neg = rng.choice(neg_idx, size=take_neg, replace=False)
    idx = np.concatenate([sel_pos, sel_neg])
    rng.shuffle(idx)
    return X[idx], y[idx], idx


def _train_real_p2_dp_model(
    bank_train: dict[str, dict[str, np.ndarray]],
    bank_val: dict[str, dict[str, np.ndarray]],
    feature_schema_version: str,
    max_rows_per_bank: int,
    rounds: int,
    local_epochs: int,
    batch_size: int,
    noise_multiplier: float,
    max_grad_norm: float,
    delta: float,
    lr: float,
    seed: int,
) -> tuple[dict[str, torch.Tensor], dict[str, Any], dict[str, list[np.ndarray]]]:
    """Train a real 4-bank P2 Opacus DP-SGD GlobalMLP and track cumulative RDP."""
    rng = np.random.default_rng(seed)
    input_dim = len(SHARED_CORE_COLUMNS)
    init_model = build_global_mlp_from_config(input_dim=input_dim)
    global_weights = get_clean_state_dict(init_model)
    aggregator = FedAvgAggregator()
    accountants = {b: CumulativePrivacyAccountant(record_delta=delta) for b in CONSORTIUM_CLIENTS}

    dp_slices: dict[str, list[np.ndarray]] = {"member_idx": []}
    bank_sub: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for b in CONSORTIUM_CLIENTS:
        X_full = bank_train[b]["X"]
        y_full = bank_train[b]["y"]
        pos_idx = np.flatnonzero(y_full == 1)
        neg_idx = np.flatnonzero(y_full == 0)
        n_neg_keep = max(1, min(int(neg_idx.size), int(max_rows_per_bank) - int(pos_idx.size)))
        sel_neg = rng.choice(neg_idx, size=n_neg_keep, replace=False)
        sel = np.concatenate([pos_idx, sel_neg])
        rng.shuffle(sel)
        bank_sub[b] = (X_full[sel], y_full[sel], sel)

    clients = {
        b: FederatedClientMLP(bank_id=b, input_dim=input_dim, feature_schema_version=feature_schema_version)
        for b in CONSORTIUM_CLIENTS
    }

    round_metrics: list[dict[str, Any]] = []
    val_y_pooled = np.concatenate([bank_val[b]["y"] for b in CONSORTIUM_CLIENTS])

    for r in range(1, int(rounds) + 1):
        round_id = f"p2_r{r:02d}"
        model_version = f"e5_p2_v{r - 1}"
        updates: list[dict[str, Any]] = []
        sample_weights: dict[str, float] = {}

        for b_idx, b in enumerate(CONSORTIUM_CLIENTS):
            Xb, yb, _ = bank_sub[b]
            client = clients[b]
            client.load_global_weights(
                global_weights=global_weights,
                model_version=model_version,
                feature_schema_version=feature_schema_version,
            )
            delta_w, meta = client.train_local(
                X_train=Xb,
                y_train=yb,
                round_id=round_id,
                job_id="e5_p2_dp_sgd",
                privacy_mode="P2",
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                clip_norm=max_grad_norm,
                noise_multiplier=noise_multiplier,
                delta=delta,
                sample_weight_policy="bucketed",
                seed=seed + r * 100 + b_idx,
            )
            dp_info = meta["accountant_step_metadata"]
            accountants[b].record_p2_cycle(
                cycle_id=1,
                round_id=round_id,
                sample_rate=float(dp_info["sample_rate"]),
                noise_multiplier=float(dp_info["noise_multiplier"]),
                steps=int(dp_info["optimizer_steps"]),
                clipping_norm=float(dp_info["max_grad_norm"]),
                delta=float(delta),
                dataset_size=int(Xb.shape[0]),
                epochs=int(local_epochs),
                composition_period=f"e5_p2_rounds_1_to_{rounds}",
            )
            updates.append(
                {
                    "bank_id": b,
                    "delta": delta_w,
                    "feature_schema_version": meta["feature_schema_version"],
                    "model_version": meta["model_version"],
                    "round_id": round_id,
                    "privacy_mode": "P2",
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sample_weights[b] = float(meta["effective_sample_weight"])

        global_weights, _ = aggregator.aggregate(
            global_weights=global_weights,
            client_updates=updates,
            sample_weights=sample_weights,
            config={
                "min_clients_quorum": 4,
                "expected_feature_schema_version": feature_schema_version,
                "expected_model_version": model_version,
                "expected_round_id": round_id,
            },
        )
        vp = np.concatenate([_predict_probs(global_weights, bank_val[b]["X"]) for b in CONSORTIUM_CLIENTS])
        val_pr = float(average_precision_score(val_y_pooled, vp))
        eps_vals = {b: accountants[b].get_record_level_summary()["epsilon"] for b in CONSORTIUM_CLIENTS}
        round_metrics.append({"round": r, "pooled_val_pr_auc": val_pr, "per_bank_record_epsilon": eps_vals})
        print(f"[E5-P2] Round {r}/{rounds} | val_PR-AUC={val_pr:.4f} | max_eps={max(eps_vals.values()):.3f}")

    # Emit full PRD §8.10 record-level DP context (worst-case max epsilon across 4 banks).
    worst_bank = max(
        CONSORTIUM_CLIENTS,
        key=lambda b: float(accountants[b].get_record_level_summary()["epsilon"] or 0.0),
    )
    privacy_summary = {
        "mechanism": "Opacus DP-SGD (P2)",
        "privacy_unit": "transaction_record",
        "accountant": "rdp",
        "noise_multiplier": float(noise_multiplier),
        "max_grad_norm": float(max_grad_norm),
        "delta": float(delta),
        "rounds": int(rounds),
        "local_epochs": int(local_epochs),
        "batch_size": int(batch_size),
        "rows_per_bank": int(max_rows_per_bank),
        "worst_case_bank": worst_bank,
        "record_level_summary": accountants[worst_bank].get_record_level_summary(),
        "per_bank_record_epsilon": {
            b: accountants[b].get_record_level_summary()["epsilon"] for b in CONSORTIUM_CLIENTS
        },
        "rounds_history": round_metrics,
        "note": "Record-level transaction DP protects individual rows, NOT automatically account/entity level.",
    }
    member_pack = {
        "X_list": [bank_sub[b][0] for b in CONSORTIUM_CLIENTS],
        "y_list": [bank_sub[b][1] for b in CONSORTIUM_CLIENTS],
    }
    return global_weights, privacy_summary, member_pack


def run_e5_membership_inference(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    models_dir: Path = Path("artifacts/models"),
    out_json: Path = Path("artifacts/experiments/e5_membership_inference.json"),
    n_neg_per_side: int = 5000,
    p2_max_rows_per_bank: int = 150_000,
    p2_rounds: int = 6,
    p2_noise_multiplier: float = 0.75,
    p2_lr: float = 3.0e-3,
    p2_batch_size: int = 2048,
    seed: int | None = None,
) -> dict[str, Any]:
    """Run full E5 MIA comparison (P0 Local, P0 Global, P2 Opacus DP, Overfit Stress Test)."""
    torch.set_num_threads(2)
    t0 = time.perf_counter()
    eff_seed = int(seed if seed is not None else load_seeds_config().get("primary_seed", 42))
    set_all_seeds(eff_seed)
    rng = np.random.default_rng(eff_seed)

    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")
    schema_ver = str(schema_manifest.get("feature_schema_version", "v1.0.0"))

    bank_train: dict[str, dict[str, np.ndarray]] = {}
    bank_val: dict[str, dict[str, np.ndarray]] = {}
    bank_test: dict[str, dict[str, np.ndarray]] = {}

    for b in CONSORTIUM_CLIENTS:
        tr = pl.read_parquet(features_dir / f"{b}_train_shared.parquet")
        va = pl.read_parquet(features_dir / f"{b}_val_shared.parquet")
        te = pl.read_parquet(features_dir / f"{b}_test_shared.parquet")
        bank_train[b] = {"X": transform_for_mlp(tr.select(SHARED_CORE_COLUMNS), mlp_scaler), "y": tr["is_laundering"].to_numpy().astype(np.int32)}
        bank_val[b] = {"X": transform_for_mlp(va.select(SHARED_CORE_COLUMNS), mlp_scaler), "y": va["is_laundering"].to_numpy().astype(np.int32)}
        bank_test[b] = {"X": transform_for_mlp(te.select(SHARED_CORE_COLUMNS), mlp_scaler), "y": te["is_laundering"].to_numpy().astype(np.int32)}

    X_tr_all = np.vstack([bank_train[b]["X"] for b in CONSORTIUM_CLIENTS])
    y_tr_all = np.concatenate([bank_train[b]["y"] for b in CONSORTIUM_CLIENTS])
    X_va_all = np.vstack([bank_val[b]["X"] for b in CONSORTIUM_CLIENTS])
    y_va_all = np.concatenate([bank_val[b]["y"] for b in CONSORTIUM_CLIENTS])
    X_te_all = np.vstack([bank_test[b]["X"] for b in CONSORTIUM_CLIENTS])
    y_te_all = np.concatenate([bank_test[b]["y"] for b in CONSORTIUM_CLIENTS])

    # Match positive count identically across member/non-member evaluation sets.
    n_pos_eval = min(int((y_tr_all == 1).sum()), int((y_te_all == 1).sum()))
    X_mem_p0, y_mem_p0, _ = _sample_balanced_slice(X_tr_all, y_tr_all, n_pos_eval, n_neg_per_side, rng)
    X_nonmem, y_nonmem, _ = _sample_balanced_slice(X_te_all, y_te_all, n_pos_eval, n_neg_per_side, rng)
    n_pos_val = min(int((y_tr_all == 1).sum()), int((y_va_all == 1).sum()))
    X_nonmem_val, y_nonmem_val, _ = _sample_balanced_slice(X_va_all, y_va_all, n_pos_val, n_neg_per_side, rng)

    results: dict[str, Any] = {}

    # 1. Local-only MLP baseline (bank_A, P0)
    local_ckpt = models_dir / "local_mlp_bank_A.pt"
    if local_ckpt.exists():
        w_local = _load_clean_checkpoint_weights(local_ckpt)
        n_pos_a = min(int((bank_train["bank_A"]["y"] == 1).sum()), int((bank_test["bank_A"]["y"] == 1).sum()))
        Xa_m, ya_m, _ = _sample_balanced_slice(bank_train["bank_A"]["X"], bank_train["bank_A"]["y"], n_pos_a, n_neg_per_side, rng)
        Xa_nm, ya_nm, _ = _sample_balanced_slice(bank_test["bank_A"]["X"], bank_test["bank_A"]["y"], n_pos_a, n_neg_per_side, rng)
        results["local_mlp_bank_A_p0"] = evaluate_membership_inference(
            _predict_probs(w_local, Xa_m), ya_m, _predict_probs(w_local, Xa_nm), ya_nm, seed=eff_seed
        )
        print(
            f"[E5] local_mlp_bank_A_p0  | loss_AUC={results['local_mlp_bank_A_p0']['loss_attack_auc']:.4f} "
            f"| lr_AUC={results['local_mlp_bank_A_p0']['lr_attack_auc']:.4f}"
        )

    # 2. Global MLP FedAvg (P0, non-DP)
    global_ckpt = models_dir / "global_mlp_e2_fedavg.pt"
    if global_ckpt.exists():
        w_global = _load_clean_checkpoint_weights(global_ckpt)
        p0_mia = evaluate_membership_inference(
            _predict_probs(w_global, X_mem_p0), y_mem_p0, _predict_probs(w_global, X_nonmem), y_nonmem, seed=eff_seed
        )
        p0_mia["train_vs_val_low_drift"] = evaluate_membership_inference(
            _predict_probs(w_global, X_mem_p0), y_mem_p0, _predict_probs(w_global, X_nonmem_val), y_nonmem_val, seed=eff_seed
        )
        results["global_mlp_e2_p0"] = p0_mia
        print(
            f"[E5] global_mlp_e2_p0     | loss_AUC={p0_mia['loss_attack_auc']:.4f} "
            f"| lr_AUC={p0_mia['lr_attack_auc']:.4f} "
            f"| vs_val_lr_AUC={p0_mia['train_vs_val_low_drift']['lr_attack_auc']:.4f}",
            flush=True,
        )

    # 3. Fresh real 4-bank P2 Opacus DP-SGD Global MLP (tuned to useful eps ~4-8 within budget=16)
    w_p2, p2_privacy, p2_member_pack = _train_real_p2_dp_model(
        bank_train=bank_train,
        bank_val=bank_val,
        feature_schema_version=schema_ver,
        max_rows_per_bank=p2_max_rows_per_bank,
        rounds=p2_rounds,
        local_epochs=1,
        batch_size=p2_batch_size,
        noise_multiplier=p2_noise_multiplier,
        max_grad_norm=1.0,
        delta=1.0e-5,
        lr=p2_lr,
        seed=eff_seed,
    )
    X_mem_p2_pool = np.vstack(p2_member_pack["X_list"])
    y_mem_p2_pool = np.concatenate(p2_member_pack["y_list"])
    X_mem_p2, y_mem_p2, _ = _sample_balanced_slice(X_mem_p2_pool, y_mem_p2_pool, n_pos_eval, n_neg_per_side, rng)
    p2_mia = evaluate_membership_inference(
        _predict_probs(w_p2, X_mem_p2), y_mem_p2, _predict_probs(w_p2, X_nonmem), y_nonmem, seed=eff_seed
    )
    p2_mia["train_vs_val_low_drift"] = evaluate_membership_inference(
        _predict_probs(w_p2, X_mem_p2), y_mem_p2, _predict_probs(w_p2, X_nonmem_val), y_nonmem_val, seed=eff_seed
    )
    p2_mia["privacy_context"] = p2_privacy
    results["global_mlp_p2_dp_sgd"] = p2_mia
    print(
        f"[E5] global_mlp_p2_dp_sgd | loss_AUC={p2_mia['loss_attack_auc']:.4f} "
        f"| lr_AUC={p2_mia['lr_attack_auc']:.4f} "
        f"| vs_val_lr_AUC={p2_mia['train_vs_val_low_drift']['lr_attack_auc']:.4f} "
        f"| eps={p2_privacy['record_level_summary']['epsilon']:.3f}",
        flush=True,
    )

    # 4. Controlled Overfit Stress Test (positive control proving MIA detects real leakage)
    X_ov_mem, y_ov_mem, _ = _sample_balanced_slice(
        bank_train["bank_A"]["X"], bank_train["bank_A"]["y"], n_pos=100, n_neg=1900, rng=rng
    )
    X_ov_nm, y_ov_nm, _ = _sample_balanced_slice(
        bank_test["bank_A"]["X"], bank_test["bank_A"]["y"], n_pos=100, n_neg=1900, rng=rng
    )
    w_ov, ov_mem_probs = train_overfit_stress_model(X_ov_mem, y_ov_mem, epochs=120, lr=5.0e-3, batch_size=64, seed=eff_seed)
    ov_nm_probs = _predict_probs(w_ov, X_ov_nm, dropout=0.0)
    ov_mia = evaluate_membership_inference(ov_mem_probs, y_ov_mem, ov_nm_probs, y_ov_nm, seed=eff_seed)
    results["overfit_stress_test"] = ov_mia
    print(
        f"[E5] overfit_stress_test  | loss_AUC={ov_mia['loss_attack_auc']:.4f} "
        f"| lr_AUC={ov_mia['lr_attack_auc']:.4f} "
        f"| pos_loss_AUC={ov_mia['positive_only']['loss_attack_auc']}"
    )

    pos_ov_auc = ov_mia["positive_only"]["loss_attack_auc"]
    stress_detected = bool(
        ov_mia["lr_attack_auc"] >= 0.65 or (pos_ov_auc is not None and pos_ov_auc >= 0.85)
    )
    payload = {
        "experiment": "E5_membership_inference",
        "design_ref": "docs/general/ml2_day3_experiment_designs.md#e5",
        "is_mock": False,
        "seed": eff_seed,
        "elapsed_sec_total": round(time.perf_counter() - t0, 2),
        "evaluation_models": results,
        "stress_test_detected_leakage": stress_detected,
        "honest_claims_note": (
            "An attack AUC near 0.50 shows weak discriminative power for these black-box attacks only; "
            "it does not prove zero information leakage. Record-level P2 DP protects single rows, not entities."
        ),
    }
    save_experiment_artifact(payload, out_json)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinShield E5 MIA + P2 DP + Overfit stress test.")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--p2-rows", type=int, default=150_000)
    parser.add_argument("--p2-rounds", type=int, default=6)
    parser.add_argument("--p2-noise", type=float, default=0.75)
    parser.add_argument("--p2-lr", type=float, default=3.0e-3)
    parser.add_argument("--p2-batch-size", type=int, default=2048)
    args = parser.parse_args()
    run_e5_membership_inference(
        p2_max_rows_per_bank=args.p2_rows,
        p2_rounds=args.p2_rounds,
        p2_noise_multiplier=args.p2_noise,
        p2_lr=args.p2_lr,
        p2_batch_size=args.p2_batch_size,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
