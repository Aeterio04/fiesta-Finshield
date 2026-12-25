"""Experiment E2: Local-Only MLP vs. Synchronous FedAvg Global MLP on real HI-Small features."""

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
    bootstrap_pr_auc_ci,
    compute_classification_metrics,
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
from ml.models.calibration import (
    apply_calibrator,
    fit_calibrator,
    save_calibration_bundle,
    select_operating_thresholds,
)
from ml.models.global_mlp import (
    ARCHITECTURE_ID,
    build_global_mlp_from_config,
    compute_state_dict_sha256,
    get_clean_state_dict,
    load_clean_state_dict,
)


def _load_bank_mlp_splits(
    bank_id: str,
    features_dir: Path,
    mlp_scaler: dict[str, Any],
) -> dict[str, dict[str, np.ndarray]]:
    out: dict[str, dict[str, np.ndarray]] = {}
    for split_name in ("train", "val", "test"):
        df = pl.read_parquet(features_dir / f"{bank_id}_{split_name}_shared.parquet")
        X = transform_for_mlp(df.select(SHARED_CORE_COLUMNS), mlp_scaler)
        y = df["is_laundering"].to_numpy().astype(np.int32, copy=False)
        rid = df["raw_row_id"].to_numpy()
        out[split_name] = {"X": X, "y": y, "raw_row_id": rid}
    return out


@torch.no_grad()
def _predict_global_mlp(weights: dict[str, torch.Tensor], X: np.ndarray, batch_size: int = 8192) -> np.ndarray:
    model = build_global_mlp_from_config(input_dim=int(X.shape[1]))
    load_clean_state_dict(model, weights, check_finite=True)
    model.eval()
    n = int(X.shape[0])
    probs = np.empty(n, dtype=np.float64)
    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        bx = torch.as_tensor(X[start:end], dtype=torch.float32)
        probs[start:end] = torch.sigmoid(model(bx)).numpy().reshape(-1)
    return probs


def run_e2_federated_uplift(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    models_dir: Path = Path("artifacts/models"),
    e1_json: Path = Path("artifacts/experiments/e1_baselines.json"),
    out_json: Path = Path("artifacts/experiments/e2_federated_uplift.json"),
    max_rounds: int = 10,
    local_epochs: int = 2,
    batch_size: int = 1024,
    lr: float = 1.0e-3,
    clip_norm: float = 1.0,
    patience: int = 3,
    min_delta: float = 0.002,
    seed: int | None = None,
    n_bootstrap: int = 200,
) -> dict[str, Any]:
    """Train shared GlobalMLP via FedAvg (P0 clean uplift comparison) and compare vs E1 LocalOnlyMLP."""
    t_start = time.perf_counter()
    seeds_cfg = load_seeds_config()
    eff_seed = int(seed if seed is not None else seeds_cfg.get("primary_seed", 42))
    set_all_seeds(eff_seed)

    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")
    e1_data = json.loads(e1_json.read_text(encoding="utf-8")) if e1_json.exists() else {}

    input_dim = len(SHARED_CORE_COLUMNS)
    bank_data: dict[str, dict[str, dict[str, np.ndarray]]] = {}
    clients: dict[str, FederatedClientMLP] = {}
    for bank_id in CONSORTIUM_CLIENTS:
        bank_data[bank_id] = _load_bank_mlp_splits(bank_id, features_dir, mlp_scaler)
        clients[bank_id] = FederatedClientMLP(
            bank_id=bank_id,
            input_dim=input_dim,
            feature_schema_version=str(schema_manifest.get("feature_schema_version", "v1.0.0")),
        )

    init_model = build_global_mlp_from_config(input_dim=input_dim)
    global_weights = get_clean_state_dict(init_model)
    best_weights = {k: v.clone() for k, v in global_weights.items()}
    best_round = 0
    best_val_pr_auc = -1.0
    no_improve_rounds = 0

    aggregator = FedAvgAggregator()
    job_id = f"e2_fedavg_seed{eff_seed}"
    round_history: list[dict[str, Any]] = []

    val_y_pooled = np.concatenate([bank_data[b]["val"]["y"] for b in CONSORTIUM_CLIENTS])

    for round_idx in range(1, int(max_rounds) + 1):
        tr0 = time.perf_counter()
        round_id = f"r{round_idx:02d}"
        model_version = f"e2_v0.{round_idx - 1}"

        updates: list[dict[str, Any]] = []
        sample_weights: dict[str, float] = {}
        client_losses: dict[str, float] = {}

        for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
            client = clients[bank_id]
            client.load_global_weights(
                global_weights=global_weights,
                model_version=model_version,
                feature_schema_version=str(schema_manifest.get("feature_schema_version", "v1.0.0")),
            )
            delta, meta = client.train_local(
                X_train=bank_data[bank_id]["train"]["X"],
                y_train=bank_data[bank_id]["train"]["y"],
                round_id=round_id,
                job_id=job_id,
                privacy_mode="P0",
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                clip_norm=clip_norm,
                sample_weight_policy="bucketed",
                seed=eff_seed + round_idx * 100 + b_idx,
            )
            updates.append(
                {
                    "bank_id": bank_id,
                    "delta": delta,
                    "feature_schema_version": meta["feature_schema_version"],
                    "model_version": meta["model_version"],
                    "round_id": round_id,
                    "privacy_mode": "P0",
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sample_weights[bank_id] = float(meta["effective_sample_weight"])
            client_losses[bank_id] = float(meta["mean_train_loss"])

        global_weights, agg_meta = aggregator.aggregate(
            global_weights=global_weights,
            client_updates=updates,
            sample_weights=sample_weights,
            config={
                "min_clients_quorum": 4,
                "expected_feature_schema_version": str(schema_manifest.get("feature_schema_version", "v1.0.0")),
                "expected_model_version": model_version,
                "expected_round_id": round_id,
            },
        )

        # Evaluate on formal validation (7-8 Sep) ONLY; test stays untouched.
        per_bank_val_pr: dict[str, float] = {}
        pooled_val_probs_list: list[np.ndarray] = []
        for bank_id in CONSORTIUM_CLIENTS:
            vp = _predict_global_mlp(global_weights, bank_data[bank_id]["val"]["X"])
            pooled_val_probs_list.append(vp)
            per_bank_val_pr[bank_id] = float(average_precision_score(bank_data[bank_id]["val"]["y"], vp))
        pooled_val_probs = np.concatenate(pooled_val_probs_list)
        pooled_val_pr = float(average_precision_score(val_y_pooled, pooled_val_probs))
        mean_val_pr = float(np.mean(list(per_bank_val_pr.values())))

        round_rec = {
            "round": round_idx,
            "round_id": round_id,
            "elapsed_sec": round(time.perf_counter() - tr0, 3),
            "pooled_val_pr_auc": pooled_val_pr,
            "mean_per_bank_val_pr_auc": mean_val_pr,
            "per_bank_val_pr_auc": per_bank_val_pr,
            "client_mean_train_loss": client_losses,
            "normalized_weights": agg_meta["normalized_weights"],
            "agg_delta_l2_norm": agg_meta["agg_delta_l2_norm"],
            "global_checksum_sha256": agg_meta["new_global_checksum_sha256"],
        }
        round_history.append(round_rec)
        print(
            f"[E2] Round {round_idx:02d}/{max_rounds} ({round_rec['elapsed_sec']}s) | "
            f"pooled_val_PR-AUC={pooled_val_pr:.4f}, mean_bank_val_PR-AUC={mean_val_pr:.4f}"
        )

        if pooled_val_pr > best_val_pr_auc + float(min_delta):
            best_val_pr_auc = pooled_val_pr
            best_round = round_idx
            best_weights = {k: v.clone() for k, v in global_weights.items()}
            no_improve_rounds = 0
        else:
            if pooled_val_pr > best_val_pr_auc:
                best_val_pr_auc = pooled_val_pr
                best_round = round_idx
                best_weights = {k: v.clone() for k, v in global_weights.items()}
            no_improve_rounds += 1
            if no_improve_rounds >= int(patience):
                print(f"[E2] Early stopping at round {round_idx} (best_round={best_round}).")
                break

    # Persist best GlobalMLP checkpoint.
    models_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = models_dir / "global_mlp_e2_fedavg.pt"
    best_sha256 = compute_state_dict_sha256(best_weights)
    torch.save(
        {
            "state_dict": best_weights,
            "architecture_id": ARCHITECTURE_ID,
            "input_dim": input_dim,
            "feature_schema_sha256": schema_manifest["schema_sha256"],
            "best_round": best_round,
            "best_val_pr_auc": best_val_pr_auc,
            "state_dict_sha256": best_sha256,
            "privacy_mode": "P0",
            "seed": eff_seed,
        },
        ckpt_path,
    )

    # Val-only calibration, single Test evaluation, and export s_global predictions for Day 3 fusion.py.
    preds_dir = data_dir / "predictions"
    preds_dir.mkdir(parents=True, exist_ok=True)

    bank_results: dict[str, Any] = {}
    all_test_y, all_test_cal = [], []
    all_val_y, all_val_cal = [], []

    for bank_id in CONSORTIUM_CLIENTS:
        val_raw = _predict_global_mlp(best_weights, bank_data[bank_id]["val"]["X"])
        test_raw = _predict_global_mlp(best_weights, bank_data[bank_id]["test"]["X"])
        val_y = bank_data[bank_id]["val"]["y"]
        test_y = bank_data[bank_id]["test"]["y"]

        cal = fit_calibrator(val_raw, val_y, fit_split_name="val", method="auto", seed=eff_seed)
        val_cal = apply_calibrator(cal, val_raw)
        test_cal = apply_calibrator(cal, test_raw)
        thrs = select_operating_thresholds(val_y, val_cal, fit_split_name="val")

        save_calibration_bundle(
            {
                "bank_id": bank_id,
                "model_role": "global_mlp_e2_fedavg",
                "calibrator": cal,
                "thresholds": thrs,
            },
            models_dir / f"global_mlp_e2_calibration_{bank_id}.json",
        )

        pl.DataFrame(
            {
                "raw_row_id": bank_data[bank_id]["val"]["raw_row_id"],
                "is_laundering": val_y,
                "s_global_raw": val_raw,
                "s_global_cal": val_cal,
            }
        ).write_parquet(preds_dir / f"{bank_id}_val_global_preds.parquet")

        pl.DataFrame(
            {
                "raw_row_id": bank_data[bank_id]["test"]["raw_row_id"],
                "is_laundering": test_y,
                "s_global_raw": test_raw,
                "s_global_cal": test_cal,
            }
        ).write_parquet(preds_dir / f"{bank_id}_test_global_preds.parquet")

        val_metrics = compute_classification_metrics(val_y, val_cal, thrs)
        test_metrics = compute_classification_metrics(test_y, test_cal, thrs)
        local_pr = (
            e1_data.get("banks", {})
            .get(bank_id, {})
            .get("local_only_mlp", {})
            .get("test_metrics", {})
            .get("pr_auc")
        )
        uplift_delta = (float(test_metrics["pr_auc"]) - float(local_pr)) if local_pr is not None else None

        bank_results[bank_id] = {
            "bank_id": bank_id,
            "calibrator_method": cal["method"],
            "val_metrics": val_metrics,
            "test_metrics": test_metrics,
            "test_pr_auc_ci": bootstrap_pr_auc_ci(test_y, test_cal, n_bootstrap=n_bootstrap, seed=eff_seed),
            "local_only_mlp_test_pr_auc": local_pr,
            "fedavg_minus_local_mlp_pr_auc": uplift_delta,
            "showed_positive_uplift": bool(uplift_delta is not None and uplift_delta > 0.0),
        }
        all_val_y.append(val_y)
        all_val_cal.append(val_cal)
        all_test_y.append(test_y)
        all_test_cal.append(test_cal)

    pooled_test = compute_classification_metrics(np.concatenate(all_test_y), np.concatenate(all_test_cal))
    mean_bank_test_pr = float(np.mean([bank_results[b]["test_metrics"]["pr_auc"] for b in CONSORTIUM_CLIENTS]))
    local_mean_pr = (
        e1_data.get("macro_summary", {}).get("mean_per_bank_test_pr_auc", {}).get("local_only_mlp")
    )
    local_pooled_pr = (
        e1_data.get("macro_summary", {}).get("pooled_test_local_only_mlp", {}).get("pr_auc")
    )

    payload: dict[str, Any] = {
        "experiment_id": "E2_federated_uplift",
        "schema_version": "1.0.0",
        "synthetic_data": True,
        "seed": eff_seed,
        "single_seed_day2": True,
        "privacy_mode": "P0",
        "sample_weight_policy": "bucketed",
        "feature_schema_sha256": schema_manifest["schema_sha256"],
        "mlp_scaler_sha256": schema_manifest["mlp_scaler_sha256"],
        "checkpoint_path": str(ckpt_path),
        "checkpoint_sha256": best_sha256,
        "training_config": {
            "max_rounds": max_rounds,
            "rounds_run": len(round_history),
            "best_round": best_round,
            "local_epochs": local_epochs,
            "batch_size": batch_size,
            "lr": lr,
            "clip_norm": clip_norm,
            "patience": patience,
            "min_delta": min_delta,
        },
        "round_history": round_history,
        "macro_summary": {
            "pooled_test_global_mlp": pooled_test,
            "mean_per_bank_test_pr_auc_global_mlp": mean_bank_test_pr,
            "mean_per_bank_test_pr_auc_local_only_mlp": local_mean_pr,
            "mean_per_bank_uplift_delta": (
                float(mean_bank_test_pr - local_mean_pr) if local_mean_pr is not None else None
            ),
            "pooled_test_local_only_mlp_pr_auc": local_pooled_pr,
            "pooled_uplift_delta": (
                float(pooled_test["pr_auc"] - local_pooled_pr) if local_pooled_pr is not None else None
            ),
        },
        "banks": bank_results,
        "honest_disclosures": {
            "privacy_mode": "E2 uses P0 (no DP noise, no formal DP guarantee) to isolate collaborative uplift.",
            "synthetic_data": "HI-Small is synthetic; results do not establish real-world banking uplift.",
            "uplift_reporting": "Per-bank deltas report both positive gains and regressions verbatim.",
        },
        "total_elapsed_sec": round(time.perf_counter() - t_start, 3),
    }
    save_experiment_artifact(payload, out_json)
    print(
        f"[E2] Done ({payload['total_elapsed_sec']}s) | best_round={best_round} | "
        f"mean_bank_test_PR-AUC={mean_bank_test_pr:.4f} (local={local_mean_pr}) | "
        f"pooled_test_PR-AUC={pooled_test['pr_auc']:.4f} (local={local_pooled_pr})"
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Experiment E2 (Local-only MLP vs FedAvg Global MLP).")
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/data"))
    parser.add_argument("--features-dir", type=Path, default=Path("artifacts/data/features"))
    parser.add_argument("--models-dir", type=Path, default=Path("artifacts/models"))
    parser.add_argument("--e1-json", type=Path, default=Path("artifacts/experiments/e1_baselines.json"))
    parser.add_argument("--out-json", type=Path, default=Path("artifacts/experiments/e2_federated_uplift.json"))
    parser.add_argument("--max-rounds", type=int, default=10)
    parser.add_argument("--local-epochs", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=1024)
    parser.add_argument("--lr", type=float, default=1.0e-3)
    parser.add_argument("--clip-norm", type=float, default=1.0)
    parser.add_argument("--patience", type=int, default=3)
    parser.add_argument("--min-delta", type=float, default=0.002)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--n-bootstrap", type=int, default=200)
    args = parser.parse_args()
    run_e2_federated_uplift(
        data_dir=args.data_dir,
        features_dir=args.features_dir,
        models_dir=args.models_dir,
        e1_json=args.e1_json,
        out_json=args.out_json,
        max_rounds=args.max_rounds,
        local_epochs=args.local_epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        clip_norm=args.clip_norm,
        patience=args.patience,
        min_delta=args.min_delta,
        seed=args.seed,
        n_bootstrap=args.n_bootstrap,
    )


if __name__ == "__main__":
    main()
