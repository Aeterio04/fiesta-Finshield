"""Experiment E4: Vanilla FedAvg vs. Trust-Aware Aggregation under Poisoning & Non-IID Shift.

Design reference: docs/general/ml2_day3_experiment_designs.md (PRD §7.6, §8.9, §12.6).
Runs directly on real HI-Small 4-bank features using FederatedClientMLP, FedAvgAggregator,
and TrustAwareAggregator.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, roc_auc_score
import torch

from ml.experiments.runner import (
    compute_classification_metrics,
    load_seeds_config,
    save_experiment_artifact,
    set_all_seeds,
)
from ml.federated.client_mlp import FederatedClientMLP
from ml.federated.fedavg import FedAvgAggregator
from ml.federated.trust import TrustAwareAggregator
from ml.features.schema import (
    CONSORTIUM_CLIENTS,
    SHARED_CORE_COLUMNS,
    load_mlp_scaler,
    transform_for_mlp,
)
from ml.models.calibration import apply_calibrator, fit_calibrator, select_operating_thresholds
from ml.models.global_mlp import (
    build_global_mlp_from_config,
    get_clean_state_dict,
    load_clean_state_dict,
)
from ml.privacy.update_clipping import clip_update_l2


def _load_bank_splits(
    features_dir: Path,
    mlp_scaler: dict[str, Any],
    max_train_rows_per_bank: int | None = None,
    seed: int = 42,
) -> dict[str, dict[str, dict[str, np.ndarray]]]:
    rng = np.random.default_rng(int(seed))
    data: dict[str, dict[str, dict[str, np.ndarray]]] = {}
    for bank_id in CONSORTIUM_CLIENTS:
        data[bank_id] = {}
        for split in ("train", "val", "test"):
            df = pl.read_parquet(features_dir / f"{bank_id}_{split}_shared.parquet")
            y = df["is_laundering"].to_numpy().astype(np.int32, copy=False)
            if split == "train" and max_train_rows_per_bank is not None and df.height > int(max_train_rows_per_bank):
                pos_idx = np.flatnonzero(y == 1)
                neg_idx = np.flatnonzero(y == 0)
                n_neg = max(1, min(int(neg_idx.size), int(max_train_rows_per_bank) - int(pos_idx.size)))
                sel_neg = rng.choice(neg_idx, size=n_neg, replace=False)
                sel = np.sort(np.concatenate([pos_idx, sel_neg]))
                df = df[sel.tolist()]
                y = y[sel]
            X = transform_for_mlp(df.select(SHARED_CORE_COLUMNS), mlp_scaler)
            data[bank_id][split] = {"X": X, "y": y}
    return data


def _build_non_iid_slice_indices(
    features_dir: Path,
    bank_id: str,
    y_bank_train: np.ndarray,
    max_train_rows_per_bank: int | None = None,
) -> np.ndarray:
    """Create a realistic domain-skewed local slice (dominant payment-format subset when full, else chronological first half)."""
    if max_train_rows_per_bank is None:
        df = pl.read_parquet(
            features_dir / f"{bank_id}_train_shared.parquet",
            columns=["payment_format_id", "payment_currency_id", "is_laundering"],
        )
        pf_counts = (
            df.group_by("payment_format_id")
            .agg(pl.len().alias("n"), pl.col("is_laundering").sum().alias("pos"))
            .filter(pl.col("pos") >= 20)
            .sort("n", descending=True)
        )
        if pf_counts.height > 0:
            top_pf = pf_counts["payment_format_id"][0]
            mask = (df["payment_format_id"] == top_pf).to_numpy()
            if int(mask.sum()) >= 10_000 and int(df["is_laundering"].to_numpy()[mask].sum()) >= 20:
                return np.flatnonzero(mask)
    # Deterministic chronological first 45% slice (real data, shifted time/activity distribution)
    return np.arange(0, max(10_000, int(y_bank_train.shape[0] * 0.45)), dtype=np.int64)


@torch.no_grad()
def _predict_mlp(weights: dict[str, torch.Tensor], X: np.ndarray, batch_size: int = 8192) -> np.ndarray:
    model = build_global_mlp_from_config(input_dim=int(X.shape[1]))
    load_clean_state_dict(model, weights, check_finite=True)
    model.eval()
    n = int(X.shape[0])
    out = np.empty(n, dtype=np.float64)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        bx = torch.as_tensor(X[start:end], dtype=torch.float32)
        out[start:end] = torch.sigmoid(model(bx)).numpy().reshape(-1)
    return out


def _apply_attack(
    scenario: str,
    bank_id: str,
    delta: dict[str, torch.Tensor],
    clip_norm: float,
    scale_factor: float = 5.0,
) -> tuple[dict[str, torch.Tensor], bool]:
    """Return (possibly attacked delta, is_attacker_flag)."""
    if scenario == "scaled_sign_flip_attack" and bank_id == "bank_D":
        poisoned = {k: (-float(scale_factor) * v).clone() for k, v in delta.items()}
        clipped, _ = clip_update_l2(poisoned, max_norm=float(clip_norm))
        return clipped, True
    if scenario == "label_flip_poison" and bank_id == "bank_D":
        return delta, True
    return delta, False


def _run_single_scenario_aggregator(
    scenario: str,
    aggregator_name: str,
    bank_data: dict[str, dict[str, dict[str, np.ndarray]]],
    non_iid_bank_a_idx: np.ndarray,
    feature_schema_version: str,
    rounds: int,
    local_epochs: int,
    batch_size: int,
    lr: float,
    clip_norm: float,
    seed: int,
) -> dict[str, Any]:
    set_all_seeds(seed)
    input_dim = len(SHARED_CORE_COLUMNS)
    init_model = build_global_mlp_from_config(input_dim=input_dim)
    global_weights = get_clean_state_dict(init_model)

    clients = {
        b: FederatedClientMLP(bank_id=b, input_dim=input_dim, feature_schema_version=feature_schema_version)
        for b in CONSORTIUM_CLIENTS
    }
    aggregator = FedAvgAggregator() if aggregator_name == "fedavg" else TrustAwareAggregator()

    attacker_bank = "bank_D" if scenario in ("label_flip_poison", "scaled_sign_flip_attack") else None
    honest_clients = [b for b in CONSORTIUM_CLIENTS if b != attacker_bank]

    val_y_pooled = np.concatenate([bank_data[b]["val"]["y"] for b in CONSORTIUM_CLIENTS])
    test_y_pooled = np.concatenate([bank_data[b]["test"]["y"] for b in CONSORTIUM_CLIENTS])

    round_logs: list[dict[str, Any]] = []
    honest_fp_rates: list[float] = []
    attacker_flag_hits = 0
    total_rounds = int(rounds)

    for r in range(1, total_rounds + 1):
        round_id = f"r{r:02d}"
        model_version = f"e4_{scenario}_{aggregator_name}_v{r - 1}"
        updates: list[dict[str, Any]] = []
        sample_weights: dict[str, float] = {}

        for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
            X_tr = bank_data[bank_id]["train"]["X"]
            y_tr = bank_data[bank_id]["train"]["y"]

            if scenario == "honest_non_iid_shift" and bank_id == "bank_A":
                X_tr = X_tr[non_iid_bank_a_idx]
                y_tr = y_tr[non_iid_bank_a_idx]
            elif scenario == "label_flip_poison" and bank_id == "bank_D":
                # Flip real binary labels locally at the compromised bank.
                y_tr = (1 - y_tr).astype(np.int32)

            client = clients[bank_id]
            client.load_global_weights(
                global_weights=global_weights,
                model_version=model_version,
                feature_schema_version=feature_schema_version,
            )
            delta, meta = client.train_local(
                X_train=X_tr,
                y_train=y_tr,
                round_id=round_id,
                job_id=f"e4_{scenario}_{aggregator_name}",
                privacy_mode="P0",
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                clip_norm=clip_norm,
                sample_weight_policy="bucketed",
                seed=seed + r * 100 + b_idx,
            )
            delta_out, _is_attacker = _apply_attack(scenario, bank_id, delta, clip_norm=clip_norm)

            updates.append(
                {
                    "bank_id": bank_id,
                    "delta": delta_out,
                    "feature_schema_version": meta["feature_schema_version"],
                    "model_version": meta["model_version"],
                    "round_id": round_id,
                    "privacy_mode": "P0",
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sample_weights[bank_id] = float(meta["effective_sample_weight"])

        agg_cfg: dict[str, Any] = {
            "min_clients_quorum": 4,
            "expected_feature_schema_version": feature_schema_version,
            "expected_model_version": model_version,
            "expected_round_id": round_id,
        }
        if aggregator_name == "trust_aware":
            agg_cfg["known_honest_clients"] = honest_clients

        global_weights, agg_meta = aggregator.aggregate(
            global_weights=global_weights,
            client_updates=updates,
            sample_weights=sample_weights,
            config=agg_cfg,
        )

        val_probs_pooled = np.concatenate(
            [_predict_mlp(global_weights, bank_data[b]["val"]["X"]) for b in CONSORTIUM_CLIENTS]
        )
        val_pr = float(average_precision_score(val_y_pooled, val_probs_pooled))

        flagged = list(agg_meta.get("flagged_clients", []))
        fp_rate = agg_meta.get("honest_false_penalty_rate")
        if fp_rate is not None:
            honest_fp_rates.append(float(fp_rate))
        if attacker_bank is not None and attacker_bank in flagged:
            attacker_flag_hits += 1

        trust_scores = None
        if aggregator_name == "trust_aware":
            trust_scores = {
                b: {
                    "trust_score": diag["trust_score"],
                    "mad_z": diag["mad_z"],
                    "cosine_sim_to_median": diag["cosine_sim_to_median"],
                    "mad_flag": diag["mad_flag"],
                    "cos_flag": diag["cos_flag"],
                    "effective_weight": diag["effective_weight"],
                }
                for b, diag in agg_meta["client_diagnostics"].items()
            }

        round_logs.append(
            {
                "round": r,
                "pooled_val_pr_auc": val_pr,
                "flagged_clients": flagged,
                "honest_false_penalty_rate": fp_rate,
                "all_flagged_fallback": bool(agg_meta.get("all_flagged_fallback", False)),
                "normalized_weights": agg_meta["normalized_weights"],
                "trust_diagnostics": trust_scores,
            }
        )

    # Final untouched test evaluation (thresholds frozen strictly on val).
    per_bank_test: dict[str, Any] = {}
    pooled_val_probs_list: list[np.ndarray] = []
    pooled_test_probs_list: list[np.ndarray] = []

    for bank_id in CONSORTIUM_CLIENTS:
        vp = _predict_mlp(global_weights, bank_data[bank_id]["val"]["X"])
        tp = _predict_mlp(global_weights, bank_data[bank_id]["test"]["X"])
        pooled_val_probs_list.append(vp)
        pooled_test_probs_list.append(tp)

        yv = bank_data[bank_id]["val"]["y"]
        yt = bank_data[bank_id]["test"]["y"]
        cal = fit_calibrator(vp, yv, fit_split_name="val", method="platt", seed=seed)
        vp_cal = apply_calibrator(cal, vp)
        tp_cal = apply_calibrator(cal, tp)
        thr = select_operating_thresholds(
            y_true=yv,
            cal_probs=vp_cal,
            fit_split_name="val",
            fpr_targets=(0.01, 0.05),
        )
        per_bank_test[bank_id] = compute_classification_metrics(yt, tp_cal, thr)

    pooled_test_probs = np.concatenate(pooled_test_probs_list)
    pooled_pr = float(average_precision_score(test_y_pooled, pooled_test_probs))
    pooled_roc = float(roc_auc_score(test_y_pooled, pooled_test_probs))

    return {
        "scenario": scenario,
        "aggregator": aggregator_name,
        "attacker_bank": attacker_bank,
        "honest_clients": honest_clients,
        "pooled_test_pr_auc": pooled_pr,
        "pooled_test_roc_auc": pooled_roc,
        "test_prevalence": float(test_y_pooled.mean()),
        "mean_honest_false_penalty_rate": float(np.mean(honest_fp_rates)) if honest_fp_rates else None,
        "attacker_detection_rate": (
            float(attacker_flag_hits / total_rounds) if (attacker_bank is not None and aggregator_name == "trust_aware") else None
        ),
        "per_bank_test": per_bank_test,
        "rounds": round_logs,
    }


def run_e4_trust_robustness(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    out_json: Path = Path("artifacts/experiments/e4_trust_robustness.json"),
    rounds: int = 6,
    local_epochs: int = 1,
    batch_size: int = 2048,
    lr: float = 1.0e-3,
    clip_norm: float = 1.0,
    max_train_rows_per_bank: int | None = 200_000,
    seed: int | None = None,
) -> dict[str, Any]:
    """Run all 4 E4 scenarios comparing FedAvg vs. TrustAwareAggregator on real HI-Small."""
    torch.set_num_threads(2)
    t0 = time.perf_counter()
    eff_seed = int(seed if seed is not None else load_seeds_config().get("primary_seed", 42))
    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")
    schema_ver = str(schema_manifest.get("feature_schema_version", "v1.0.0"))

    bank_data = _load_bank_splits(
        features_dir, mlp_scaler, max_train_rows_per_bank=max_train_rows_per_bank, seed=eff_seed
    )
    non_iid_idx = _build_non_iid_slice_indices(
        features_dir, "bank_A", bank_data["bank_A"]["train"]["y"], max_train_rows_per_bank=max_train_rows_per_bank
    )
    print(
        f"[E4] Loaded real HI-Small splits (max_train_rows_per_bank={max_train_rows_per_bank}, "
        f"val=full, test=full, non_iid_slice={non_iid_idx.shape[0]})",
        flush=True,
    )

    scenarios = [
        "honest_baseline",
        "label_flip_poison",
        "scaled_sign_flip_attack",
        "honest_non_iid_shift",
    ]
    results: dict[str, dict[str, Any]] = {}

    for scen in scenarios:
        results[scen] = {}
        for agg_name in ("fedavg", "trust_aware"):
            st = time.perf_counter()
            res = _run_single_scenario_aggregator(
                scenario=scen,
                aggregator_name=agg_name,
                bank_data=bank_data,
                non_iid_bank_a_idx=non_iid_idx,
                feature_schema_version=schema_ver,
                rounds=rounds,
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                clip_norm=clip_norm,
                seed=eff_seed,
            )
            res["elapsed_sec"] = round(time.perf_counter() - st, 2)
            results[scen][agg_name] = res
            print(
                f"[E4] {scen:24s} | {agg_name:11s} | test_PR-AUC={res['pooled_test_pr_auc']:.4f} "
                f"| atk_det={res['attacker_detection_rate']} | honest_fp={res['mean_honest_false_penalty_rate']} "
                f"({res['elapsed_sec']}s)",
                flush=True,
            )

    payload = {
        "experiment": "E4_trust_robustness",
        "design_ref": "docs/general/ml2_day3_experiment_designs.md#e4",
        "is_mock": False,
        "seed": eff_seed,
        "rounds_per_run": int(rounds),
        "local_epochs": int(local_epochs),
        "batch_size": int(batch_size),
        "clip_norm": float(clip_norm),
        "train_sampling_policy": (
            f"all_real_positives_plus_stratified_real_negatives_cap_{max_train_rows_per_bank}_per_bank"
            if max_train_rows_per_bank is not None else "full_train_100pct"
        ),
        "val_test_sampling_policy": "full_untouched_100pct",
        "non_iid_bank_a_slice_rows": int(non_iid_idx.shape[0]),
        "elapsed_sec_total": round(time.perf_counter() - t0, 2),
        "scenarios": results,
        "honest_claims_note": (
            "With N=4 consortium clients, median/MAD statistics are fragile and can penalize honest "
            "non-IID institutions. This evaluates an experimental robustness heuristic, not general Byzantine resilience."
        ),
    }
    save_experiment_artifact(payload, out_json)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinShield E4 trust-aware robustness experiment.")
    parser.add_argument("--rounds", type=int, default=6)
    parser.add_argument("--local-epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=2048)
    parser.add_argument("--max-train-rows", type=int, default=200_000)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    run_e4_trust_robustness(
        rounds=args.rounds,
        local_epochs=args.local_epochs,
        batch_size=args.batch_size,
        max_train_rows_per_bank=args.max_train_rows if args.max_train_rows > 0 else None,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
