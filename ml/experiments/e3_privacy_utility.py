"""Experiment E3: Privacy-Utility curves comparing P0 vs. P1 vs. P2 (Opacus DP-SGD) on HI-Small."""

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

from ml.experiments.e2_federated_uplift import _predict_global_mlp
from ml.experiments.runner import (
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
from ml.models.calibration import apply_calibrator, fit_calibrator, select_operating_thresholds
from ml.models.global_mlp import build_global_mlp_from_config, get_clean_state_dict
from ml.privacy.privacy_accounting import CumulativePrivacyAccountant


def _stratified_train_subsample(
    X: np.ndarray,
    y: np.ndarray,
    neg_sample_ratio: float,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Keep 100% of positives and reproducibly subsample negatives ONLY inside train."""
    if neg_sample_ratio >= 1.0:
        return X, y, {
            "subsampled": False,
            "neg_sample_ratio": 1.0,
            "kept_rows": int(y.shape[0]),
            "kept_positives": int((y == 1).sum()),
            "original_rows": int(y.shape[0]),
        }
    pos_idx = np.flatnonzero(y == 1)
    neg_idx = np.flatnonzero(y == 0)
    n_neg_keep = max(pos_idx.size, int(round(neg_idx.size * float(neg_sample_ratio))))
    rng = np.random.default_rng(int(seed))
    kept_neg = rng.choice(neg_idx, size=min(n_neg_keep, neg_idx.size), replace=False)
    idx = np.concatenate([pos_idx, kept_neg])
    rng.shuffle(idx)
    return X[idx], y[idx], {
        "subsampled": True,
        "neg_sample_ratio": float(neg_sample_ratio),
        "kept_rows": int(idx.size),
        "kept_positives": int(pos_idx.size),
        "original_rows": int(y.shape[0]),
    }


def _run_privacy_point(
    label: str,
    privacy_mode: str,
    noise_multiplier: float,
    clip_norm: float,
    delta: float,
    rounds: int,
    local_epochs: int,
    batch_size: int,
    lr: float,
    bank_data: dict[str, dict[str, dict[str, np.ndarray]]],
    schema_version: str,
    models_dir: Path,
    seed: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    set_all_seeds(seed)
    input_dim = len(SHARED_CORE_COLUMNS)
    global_weights = get_clean_state_dict(build_global_mlp_from_config(input_dim=input_dim))
    aggregator = FedAvgAggregator()
    accountant = CumulativePrivacyAccountant(
        record_delta=delta if privacy_mode == "P2" else 1.0e-5,
        client_delta=delta if privacy_mode == "P1" else 0.05,
    )

    clients = {
        b: FederatedClientMLP(bank_id=b, input_dim=input_dim, feature_schema_version=schema_version)
        for b in CONSORTIUM_CLIENTS
    }

    round_curves: list[dict[str, Any]] = []
    val_y_pooled = np.concatenate([bank_data[b]["val"]["y"] for b in CONSORTIUM_CLIENTS])

    for r in range(1, int(rounds) + 1):
        round_id = f"r{r:02d}"
        model_version = f"e3_{label}_v0.{r - 1}"
        updates: list[dict[str, Any]] = []
        sample_weights: dict[str, float] = {}
        # Track the max privacy spent across participating banks (worst-case record DP client).
        max_dp_meta: dict[str, Any] | None = None

        for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
            c = clients[bank_id]
            c.load_global_weights(global_weights, model_version, schema_version)
            tx = bank_data[bank_id]["train_e3"]["X"]
            ty = bank_data[bank_id]["train_e3"]["y"]
            d_vec, meta = c.train_local(
                X_train=tx,
                y_train=ty,
                round_id=round_id,
                job_id=f"e3_{label}",
                privacy_mode=privacy_mode,
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                clip_norm=clip_norm,
                noise_multiplier=noise_multiplier,
                delta=delta,
                sample_weight_policy="bucketed",
                seed=seed + r * 100 + b_idx,
            )
            updates.append(
                {
                    "bank_id": bank_id,
                    "delta": d_vec,
                    "feature_schema_version": schema_version,
                    "model_version": model_version,
                    "round_id": round_id,
                    "privacy_mode": privacy_mode,
                    "sample_weight_policy": meta["sample_weight_policy"],
                    "is_masked_p3": False,
                }
            )
            sample_weights[bank_id] = float(meta["effective_sample_weight"])
            if privacy_mode == "P2":
                step_m = meta["accountant_step_metadata"]
                if max_dp_meta is None or step_m.get("epsilon_this_cycle", 0.0) > max_dp_meta.get(
                    "epsilon_this_cycle", 0.0
                ):
                    max_dp_meta = step_m

        if privacy_mode == "P1":
            accountant.record_p1_round(
                cycle_id=1,
                noise_multiplier=noise_multiplier,
                steps=1,
                sample_rate=1.0,  # Strictly enforced: 4/4 sync -> zero subsampling amplification
                clipping_norm=clip_norm,
                delta=delta,
                round_id=round_id,
            )
        elif privacy_mode == "P2" and max_dp_meta is not None:
            accountant.record_p2_cycle(
                cycle_id=1,
                sample_rate=float(max_dp_meta["sample_rate"]),
                noise_multiplier=float(max_dp_meta["noise_multiplier"]),
                steps=max(int(max_dp_meta["optimizer_steps"]), 1),
                clipping_norm=float(max_dp_meta["max_grad_norm"]),
                delta=float(max_dp_meta["delta"]),
                round_id=round_id,
                dataset_size=int(max_dp_meta["dataset_size"]),
                epochs=int(max_dp_meta["epochs"]),
            )

        global_weights, _ = aggregator.aggregate(
            global_weights=global_weights,
            client_updates=updates,
            sample_weights=sample_weights,
            config={
                "min_clients_quorum": 4,
                "expected_feature_schema_version": schema_version,
                "expected_model_version": model_version,
                "expected_round_id": round_id,
            },
        )
        vp = np.concatenate([_predict_global_mlp(global_weights, bank_data[b]["val"]["X"]) for b in CONSORTIUM_CLIENTS])
        round_curves.append(
            {"round": r, "pooled_val_pr_auc": float(average_precision_score(val_y_pooled, vp))}
        )

    # Persist accountant state for auditability.
    acc_path = models_dir / f"privacy_accountant_e3_{label}.json"
    accountant.save_state(acc_path)

    # Val-only calibration + single Test evaluation on natural prevalence!
    per_bank_test: dict[str, Any] = {}
    all_ty, all_tp = [], []
    for bank_id in CONSORTIUM_CLIENTS:
        val_raw = _predict_global_mlp(global_weights, bank_data[bank_id]["val"]["X"])
        test_raw = _predict_global_mlp(global_weights, bank_data[bank_id]["test"]["X"])
        val_y = bank_data[bank_id]["val"]["y"]
        test_y = bank_data[bank_id]["test"]["y"]

        cal = fit_calibrator(val_raw, val_y, fit_split_name="val", method="auto", seed=seed)
        val_cal = apply_calibrator(cal, val_raw)
        test_cal = apply_calibrator(cal, test_raw)
        thrs = select_operating_thresholds(val_y, val_cal, fit_split_name="val")
        per_bank_test[bank_id] = compute_classification_metrics(test_y, test_cal, thrs)
        all_ty.append(test_y)
        all_tp.append(test_cal)

    pooled_test = compute_classification_metrics(np.concatenate(all_ty), np.concatenate(all_tp))
    mean_bank_pr = float(np.mean([per_bank_test[b]["pr_auc"] for b in CONSORTIUM_CLIENTS]))
    elapsed = round(time.perf_counter() - t0, 3)

    summary = accountant.get_summary()
    eps_display = (
        summary["record_level_dp"]["epsilon"]
        if privacy_mode == "P2"
        else summary["client_level_dp"]["epsilon"]
        if privacy_mode == "P1"
        else None
    )
    print(
        f"[E3] {label} ({elapsed}s) | mode={privacy_mode}, nm={noise_multiplier}, eps={eps_display} | "
        f"pooled_test_PR-AUC={pooled_test['pr_auc']:.4f}, mean_bank_PR-AUC={mean_bank_pr:.4f}"
    )

    return {
        "label": label,
        "privacy_mode": privacy_mode,
        "noise_multiplier": float(noise_multiplier),
        "clip_norm": float(clip_norm),
        "delta": float(delta) if privacy_mode != "P0" else None,
        "rounds": int(rounds),
        "local_epochs": int(local_epochs),
        "elapsed_sec": elapsed,
        "round_curves": round_curves,
        "pooled_test_metrics": pooled_test,
        "mean_per_bank_test_pr_auc": mean_bank_pr,
        "per_bank_test_metrics": per_bank_test,
        "privacy_accounting": summary,
        "accountant_state_path": str(acc_path),
    }


def run_e3_privacy_utility(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    models_dir: Path = Path("artifacts/models"),
    out_json: Path = Path("artifacts/experiments/e3_privacy_utility.json"),
    rounds: int = 4,
    local_epochs: int = 1,
    batch_size: int = 1024,
    lr: float = 1.0e-3,
    clip_norm: float = 1.0,
    neg_sample_ratio: float = 0.25,
    p2_noise_multipliers: tuple[float, ...] = (2.0, 1.1, 0.7),
    seed: int | None = None,
) -> dict[str, Any]:
    """Run E3 comparing P0, P1, and P2 (3 noise multipliers) with full RDP accounting."""
    t_start = time.perf_counter()
    seeds_cfg = load_seeds_config()
    eff_seed = int(seed if seed is not None else seeds_cfg.get("primary_seed", 42))
    set_all_seeds(eff_seed)

    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    schema_version = str(schema_manifest.get("feature_schema_version", "v1.0.0"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")
    models_dir.mkdir(parents=True, exist_ok=True)

    bank_data: dict[str, dict[str, dict[str, np.ndarray]]] = {}
    subsample_report: dict[str, Any] = {}
    for b_idx, bank_id in enumerate(CONSORTIUM_CLIENTS):
        b_splits: dict[str, dict[str, np.ndarray]] = {}
        for split_name in ("train", "val", "test"):
            df = pl.read_parquet(features_dir / f"{bank_id}_{split_name}_shared.parquet")
            b_splits[split_name] = {
                "X": transform_for_mlp(df.select(SHARED_CORE_COLUMNS), mlp_scaler),
                "y": df["is_laundering"].to_numpy().astype(np.int32, copy=False),
            }
        tx_sub, ty_sub, sub_meta = _stratified_train_subsample(
            b_splits["train"]["X"],
            b_splits["train"]["y"],
            neg_sample_ratio=neg_sample_ratio,
            seed=eff_seed + b_idx,
        )
        b_splits["train_e3"] = {"X": tx_sub, "y": ty_sub}
        subsample_report[bank_id] = sub_meta
        bank_data[bank_id] = b_splits

    curve_points: list[dict[str, Any]] = []

    # 1. P0 baseline (no DP)
    curve_points.append(
        _run_privacy_point(
            label="P0_baseline",
            privacy_mode="P0",
            noise_multiplier=0.0,
            clip_norm=clip_norm,
            delta=0.0,
            rounds=rounds,
            local_epochs=local_epochs,
            batch_size=batch_size,
            lr=lr,
            bank_data=bank_data,
            schema_version=schema_version,
            models_dir=models_dir,
            seed=eff_seed,
        )
    )

    # 2. P1 client-level DP (4/4 sync -> sample_rate=1.0, delta=0.05)
    curve_points.append(
        _run_privacy_point(
            label="P1_client_nm1.2",
            privacy_mode="P1",
            noise_multiplier=1.2,
            clip_norm=clip_norm,
            delta=0.05,
            rounds=rounds,
            local_epochs=local_epochs,
            batch_size=batch_size,
            lr=lr,
            bank_data=bank_data,
            schema_version=schema_version,
            models_dir=models_dir,
            seed=eff_seed,
        )
    )

    # 3. P2 record-level DP-SGD (Opacus sweep across noise multipliers)
    for nm in p2_noise_multipliers:
        curve_points.append(
            _run_privacy_point(
                label=f"P2_record_nm{nm:.1f}",
                privacy_mode="P2",
                noise_multiplier=float(nm),
                clip_norm=clip_norm,
                delta=1.0e-5,
                rounds=rounds,
                local_epochs=local_epochs,
                batch_size=batch_size,
                lr=lr,
                bank_data=bank_data,
                schema_version=schema_version,
                models_dir=models_dir,
                seed=eff_seed,
            )
        )

    payload: dict[str, Any] = {
        "experiment_id": "E3_privacy_utility",
        "schema_version": "1.0.0",
        "synthetic_data": True,
        "seed": eff_seed,
        "single_seed_day2": True,
        "prevalence_included": True,
        "feature_schema_sha256": schema_manifest["schema_sha256"],
        "mlp_scaler_sha256": schema_manifest["mlp_scaler_sha256"],
        "protocol": {
            "rounds": int(rounds),
            "local_epochs": int(local_epochs),
            "batch_size": int(batch_size),
            "lr": float(lr),
            "clip_norm": float(clip_norm),
            "train_neg_sample_ratio": float(neg_sample_ratio),
            "val_and_test_natural_prevalence_preserved": True,
            "train_subsampling_per_bank": subsample_report,
        },
        "privacy_utility_curve": curve_points,
        "honest_disclosures": {
            "runtime_compromise": (
                f"To keep CPU Opacus DP-SGD practical, E3 runs {rounds} rounds x {local_epochs} local epoch "
                f"with train-only negative subsampling ratio={neg_sample_ratio} (100% of positives kept). "
                "Validation and test splits remain completely unmodified at natural prevalence."
            ),
            "p0_note": "P0 has NO formal DP guarantee; never describe P0 as privacy-preserving.",
            "p1_note": "P1 client-level DP with 4 synchronous clients yields weak epsilon guarantees (no subsampling amplification).",
            "p2_note": "P2 record-level transaction DP protects individual transaction rows, NOT account-level or entity-level DP.",
        },
        "total_elapsed_sec": round(time.perf_counter() - t_start, 3),
    }
    save_experiment_artifact(payload, out_json)
    print(f"[E3] Saved -> {out_json} (total={payload['total_elapsed_sec']}s)")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Experiment E3 (P0 vs P1 vs P2 privacy-utility curves).")
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/data"))
    parser.add_argument("--features-dir", type=Path, default=Path("artifacts/data/features"))
    parser.add_argument("--models-dir", type=Path, default=Path("artifacts/models"))
    parser.add_argument("--out-json", type=Path, default=Path("artifacts/experiments/e3_privacy_utility.json"))
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--local-epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=1024)
    parser.add_argument("--neg-sample-ratio", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    run_e3_privacy_utility(
        data_dir=args.data_dir,
        features_dir=args.features_dir,
        models_dir=args.models_dir,
        out_json=args.out_json,
        rounds=args.rounds,
        local_epochs=args.local_epochs,
        batch_size=args.batch_size,
        neg_sample_ratio=args.neg_sample_ratio,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
