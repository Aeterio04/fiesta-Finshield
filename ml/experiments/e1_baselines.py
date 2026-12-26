"""Experiment E1: Per-bank Local XGBoost + Local-Only MLP baselines (PRD §6, Sprint Plan Day 2)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
from typing import Any

import numpy as np
import polars as pl

from ml.explain.shap_explainer import explain_top_k_alerts
from ml.experiments.runner import (
    bootstrap_pr_auc_ci,
    compute_classification_metrics,
    load_seeds_config,
    save_experiment_artifact,
    set_all_seeds,
)
from ml.features.local_graph_features import LOCAL_GRAPH_COLUMNS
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
from ml.models.local_mlp import LocalOnlyMLPModel
from ml.models.local_xgboost import LocalXGBoostModel


def _load_bank_split_matrices(
    bank_id: str,
    split_name: str,
    data_dir: Path,
    features_dir: Path,
    mlp_scaler: dict[str, Any],
) -> dict[str, Any]:
    raw_df = pl.read_parquet(data_dir / f"{bank_id}_{split_name}.parquet").select(
        ["raw_row_id", "timestamp_utc", "is_laundering"]
    )
    shared_df = pl.read_parquet(features_dir / f"{bank_id}_{split_name}_shared.parquet")
    lg_df = pl.read_parquet(features_dir / f"{bank_id}_{split_name}_local_graph.parquet")

    # Verify exact row alignment before feature extraction.
    if not raw_df["raw_row_id"].equals(shared_df["raw_row_id"]) or not raw_df["raw_row_id"].equals(
        lg_df["raw_row_id"]
    ):
        raise AssertionError(f"raw_row_id alignment mismatch for {bank_id}_{split_name}.")

    X_shared_df = shared_df.select(SHARED_CORE_COLUMNS)
    X_shared_np = X_shared_df.to_numpy().astype(np.float32, copy=False)
    X_lg_np = lg_df.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32, copy=False)
    X_xgb_full = np.hstack([X_shared_np, X_lg_np])
    X_mlp = transform_for_mlp(X_shared_df, mlp_scaler)
    y = raw_df["is_laundering"].to_numpy().astype(np.int32, copy=False)

    return {
        "raw_row_id": raw_df["raw_row_id"].to_numpy(),
        "timestamps": raw_df["timestamp_utc"],
        "y": y,
        "X_shared": X_shared_np,
        "X_xgb_full": X_xgb_full,
        "X_mlp": X_mlp,
    }


def run_e1_baselines(
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    models_dir: Path = Path("artifacts/models"),
    out_json: Path = Path("artifacts/experiments/e1_baselines.json"),
    preds_dir: Path | None = None,
    seed: int | None = None,
    n_bootstrap: int = 200,
    mlp_max_epochs: int = 12,
) -> dict[str, Any]:
    """Run E1 Local XGBoost + Local-Only MLP across Banks A-D; evaluate untouched test once."""
    t_start = time.perf_counter()
    seeds_cfg = load_seeds_config()
    eff_seed = int(seed if seed is not None else seeds_cfg.get("primary_seed", 42))
    set_all_seeds(eff_seed)

    schema_manifest = json.loads((data_dir / "feature_schema_manifest.json").read_text(encoding="utf-8"))
    mlp_scaler = load_mlp_scaler(data_dir / "mlp_feature_scaler.json")

    preds_dir = preds_dir if preds_dir is not None else (data_dir / "predictions")
    preds_dir.mkdir(parents=True, exist_ok=True)
    models_dir.mkdir(parents=True, exist_ok=True)

    xgb_full_cols = list(SHARED_CORE_COLUMNS) + list(LOCAL_GRAPH_COLUMNS)
    xgb_shared_cols = list(SHARED_CORE_COLUMNS)

    bank_results: dict[str, Any] = {}
    all_val_y, all_test_y = [], []
    all_val_xgb_cal, all_test_xgb_cal = [], []
    all_val_mlp_cal, all_test_mlp_cal = [], []

    for bank_id in CONSORTIUM_CLIENTS:
        tb = time.perf_counter()
        print(f"[E1] Loading features for {bank_id}...")
        tr = _load_bank_split_matrices(bank_id, "train", data_dir, features_dir, mlp_scaler)
        va = _load_bank_split_matrices(bank_id, "val", data_dir, features_dir, mlp_scaler)
        te = _load_bank_split_matrices(bank_id, "test", data_dir, features_dir, mlp_scaler)

        # 1a. Local XGBoost (shared_core + local_graph = 61 features)
        xgb_full = LocalXGBoostModel(
            bank_id=bank_id,
            feature_names=xgb_full_cols,
            seed=eff_seed,
            feature_set_name="shared_core_plus_local_graph",
        )
        xgb_full_meta = xgb_full.fit(tr["X_xgb_full"], tr["y"], train_timestamps=tr["timestamps"])
        xgb_full.save(models_dir / f"local_xgb_{bank_id}.json")

        # 1b. Local XGBoost (shared_core only = 55 features, for clean E8 ablation baseline)
        xgb_shared = LocalXGBoostModel(
            bank_id=bank_id,
            feature_names=xgb_shared_cols,
            seed=eff_seed,
            feature_set_name="shared_core_only",
        )
        xgb_shared_meta = xgb_shared.fit(tr["X_shared"], tr["y"], train_timestamps=tr["timestamps"])
        xgb_shared.save(models_dir / f"local_xgb_shared_{bank_id}.json")

        # 2. Local-Only MLP (shared_core = 55 scaled features; never federated)
        local_mlp = LocalOnlyMLPModel(
            bank_id=bank_id,
            input_dim=len(SHARED_CORE_COLUMNS),
            feature_names=xgb_shared_cols,
            seed=eff_seed,
            max_epochs=mlp_max_epochs,
        )
        mlp_meta = local_mlp.fit(tr["X_mlp"], tr["y"], train_timestamps=tr["timestamps"])
        local_mlp.save(models_dir / f"local_mlp_{bank_id}.pt")

        # Raw scores on Val & Test
        val_xgb_raw = xgb_full.predict_proba(va["X_xgb_full"])
        test_xgb_raw = xgb_full.predict_proba(te["X_xgb_full"])

        val_xgb_sh_raw = xgb_shared.predict_proba(va["X_shared"])
        test_xgb_sh_raw = xgb_shared.predict_proba(te["X_shared"])

        val_mlp_raw = local_mlp.predict_proba(va["X_mlp"])
        test_mlp_raw = local_mlp.predict_proba(te["X_mlp"])

        # Val-only calibration & threshold selection (NEVER touches Test)
        cal_xgb = fit_calibrator(val_xgb_raw, va["y"], fit_split_name="val", method="auto", seed=eff_seed)
        val_xgb_cal = apply_calibrator(cal_xgb, val_xgb_raw)
        test_xgb_cal = apply_calibrator(cal_xgb, test_xgb_raw)
        thr_xgb = select_operating_thresholds(va["y"], val_xgb_cal, fit_split_name="val")

        cal_xgb_sh = fit_calibrator(val_xgb_sh_raw, va["y"], fit_split_name="val", method="auto", seed=eff_seed)
        val_xgb_sh_cal = apply_calibrator(cal_xgb_sh, val_xgb_sh_raw)
        test_xgb_sh_cal = apply_calibrator(cal_xgb_sh, test_xgb_sh_raw)
        thr_xgb_sh = select_operating_thresholds(va["y"], val_xgb_sh_cal, fit_split_name="val")

        cal_mlp = fit_calibrator(val_mlp_raw, va["y"], fit_split_name="val", method="auto", seed=eff_seed)
        val_mlp_cal = apply_calibrator(cal_mlp, val_mlp_raw)
        test_mlp_cal = apply_calibrator(cal_mlp, test_mlp_raw)
        thr_mlp = select_operating_thresholds(va["y"], val_mlp_cal, fit_split_name="val")

        save_calibration_bundle(
            {
                "bank_id": bank_id,
                "local_xgboost": {"calibrator": cal_xgb, "thresholds": thr_xgb},
                "local_xgboost_shared_only": {"calibrator": cal_xgb_sh, "thresholds": thr_xgb_sh},
                "local_only_mlp": {"calibrator": cal_mlp, "thresholds": thr_mlp},
            },
            models_dir / f"calibration_{bank_id}.json",
        )

        # Save Val & Test predictions for Day 3 fusion.py and E8 ablations.
        pl.DataFrame(
            {
                "raw_row_id": va["raw_row_id"],
                "is_laundering": va["y"],
                "s_local_xgb_raw": val_xgb_raw,
                "s_local_xgb_cal": val_xgb_cal,
                "s_local_xgb_shared_cal": val_xgb_sh_cal,
                "s_local_mlp_raw": val_mlp_raw,
                "s_local_mlp_cal": val_mlp_cal,
            }
        ).write_parquet(preds_dir / f"{bank_id}_val_e1_preds.parquet")

        pl.DataFrame(
            {
                "raw_row_id": te["raw_row_id"],
                "is_laundering": te["y"],
                "s_local_xgb_raw": test_xgb_raw,
                "s_local_xgb_cal": test_xgb_cal,
                "s_local_xgb_shared_cal": test_xgb_sh_cal,
                "s_local_mlp_raw": test_mlp_raw,
                "s_local_mlp_cal": test_mlp_cal,
            }
        ).write_parquet(preds_dir / f"{bank_id}_test_e1_preds.parquet")

        # Top-5 SHAP explanations on top-25 test alerts (strictly tagged local_xgboost_only, zero PII).
        shap_sample = explain_top_k_alerts(
            xgb_classifier=xgb_full.model,
            X_full=te["X_xgb_full"],
            feature_names=xgb_full_cols,
            row_ids=te["raw_row_id"],
            scores=test_xgb_cal,
            top_k_alerts=25,
            top_k_features=5,
        )

        bank_res = {
            "bank_id": bank_id,
            "elapsed_sec": round(time.perf_counter() - tb, 3),
            "local_xgboost": {
                "model_role": "local_xgboost",
                "feature_set": "shared_core_plus_local_graph",
                "num_features": len(xgb_full_cols),
                "train_meta": xgb_full_meta,
                "calibrator_method": cal_xgb["method"],
                "val_metrics": compute_classification_metrics(va["y"], val_xgb_cal, thr_xgb),
                "test_metrics": compute_classification_metrics(te["y"], test_xgb_cal, thr_xgb),
                "test_pr_auc_ci": bootstrap_pr_auc_ci(te["y"], test_xgb_cal, n_bootstrap=n_bootstrap, seed=eff_seed),
            },
            "local_xgboost_shared_only": {
                "model_role": "local_xgboost_shared_only",
                "feature_set": "shared_core",
                "num_features": len(xgb_shared_cols),
                "train_meta": xgb_shared_meta,
                "calibrator_method": cal_xgb_sh["method"],
                "val_metrics": compute_classification_metrics(va["y"], val_xgb_sh_cal, thr_xgb_sh),
                "test_metrics": compute_classification_metrics(te["y"], test_xgb_sh_cal, thr_xgb_sh),
            },
            "local_only_mlp": {
                "model_role": "local_only_mlp_baseline",
                "contributes_to_fedavg": False,
                "feature_set": "shared_core_scaled",
                "num_features": len(xgb_shared_cols),
                "train_meta": mlp_meta,
                "calibrator_method": cal_mlp["method"],
                "val_metrics": compute_classification_metrics(va["y"], val_mlp_cal, thr_mlp),
                "test_metrics": compute_classification_metrics(te["y"], test_mlp_cal, thr_mlp),
                "test_pr_auc_ci": bootstrap_pr_auc_ci(te["y"], test_mlp_cal, n_bootstrap=n_bootstrap, seed=eff_seed),
            },
            "sample_shap_alerts": shap_sample,
        }
        bank_results[bank_id] = bank_res

        all_val_y.append(va["y"])
        all_test_y.append(te["y"])
        all_val_xgb_cal.append(val_xgb_cal)
        all_test_xgb_cal.append(test_xgb_cal)
        all_val_mlp_cal.append(val_mlp_cal)
        all_test_mlp_cal.append(test_mlp_cal)

        print(
            f"[E1] {bank_id} done ({bank_res['elapsed_sec']}s) | "
            f"Test PR-AUC: XGB(61)={bank_res['local_xgboost']['test_metrics']['pr_auc']:.4f}, "
            f"XGB(55)={bank_res['local_xgboost_shared_only']['test_metrics']['pr_auc']:.4f}, "
            f"LocalMLP(55)={bank_res['local_only_mlp']['test_metrics']['pr_auc']:.4f} "
            f"(prev={bank_res['local_xgboost']['test_metrics']['prevalence']:.5f})"
        )

    y_val_cat = np.concatenate(all_val_y)
    y_test_cat = np.concatenate(all_test_y)
    macro_summary = {
        "pooled_test_local_xgboost": compute_classification_metrics(
            y_test_cat, np.concatenate(all_test_xgb_cal)
        ),
        "pooled_test_local_only_mlp": compute_classification_metrics(
            y_test_cat, np.concatenate(all_test_mlp_cal)
        ),
        "mean_per_bank_test_pr_auc": {
            "local_xgboost": float(
                np.mean([bank_results[c]["local_xgboost"]["test_metrics"]["pr_auc"] for c in CONSORTIUM_CLIENTS])
            ),
            "local_xgboost_shared_only": float(
                np.mean(
                    [bank_results[c]["local_xgboost_shared_only"]["test_metrics"]["pr_auc"] for c in CONSORTIUM_CLIENTS]
                )
            ),
            "local_only_mlp": float(
                np.mean([bank_results[c]["local_only_mlp"]["test_metrics"]["pr_auc"] for c in CONSORTIUM_CLIENTS])
            ),
        },
    }

    payload: dict[str, Any] = {
        "experiment_id": "E1_local_baselines",
        "schema_version": "1.0.0",
        "synthetic_data": True,
        "seed": eff_seed,
        "single_seed_day2": True,
        "prevalence_included": True,
        "feature_schema_sha256": schema_manifest["schema_sha256"],
        "currency_constants_sha256": schema_manifest["currency_constants_sha256"],
        "mlp_scaler_sha256": schema_manifest["mlp_scaler_sha256"],
        "honest_disclosures": {
            "synthetic_data": "IBM AML-Data HI-Small is synthetic; results do not establish real-world AML accuracy.",
            "shap_scope": "Sample SHAP explanations reflect local XGBoost ONLY, not MLP or graph models.",
            "local_mlp_role": "Local-only MLP does NOT contribute weights to FedAvg; it is the baseline for E2.",
        },
        "macro_summary": macro_summary,
        "banks": bank_results,
        "total_elapsed_sec": round(time.perf_counter() - t_start, 3),
    }
    save_experiment_artifact(payload, out_json)
    print(f"[E1] Saved -> {out_json} (total={payload['total_elapsed_sec']}s)")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Experiment E1 (Local XGBoost + Local-only MLP baselines).")
    parser.add_argument("--data-dir", type=Path, default=Path("artifacts/data"))
    parser.add_argument("--features-dir", type=Path, default=Path("artifacts/data/features"))
    parser.add_argument("--models-dir", type=Path, default=Path("artifacts/models"))
    parser.add_argument("--out-json", type=Path, default=Path("artifacts/experiments/e1_baselines.json"))
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--n-bootstrap", type=int, default=200)
    parser.add_argument("--mlp-max-epochs", type=int, default=12)
    args = parser.parse_args()
    run_e1_baselines(
        data_dir=args.data_dir,
        features_dir=args.features_dir,
        models_dir=args.models_dir,
        out_json=args.out_json,
        seed=args.seed,
        n_bootstrap=args.n_bootstrap,
        mlp_max_epochs=args.mlp_max_epochs,
    )


if __name__ == "__main__":
    main()
