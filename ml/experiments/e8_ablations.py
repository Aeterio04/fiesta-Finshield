"""Experiment E8: Feature & model fusion ablations + alert export (PRD §12.7, §13.5).

Compares four configurations on the untouched 9–10 Sep Test set (thresholds frozen on
7–8 Sep Val):
  1. `txn_only`: Local XGBoost on shared-core transaction/window features only
  2. `plus_local_graph`: Local XGBoost on shared-core + local graph features
  3. `plus_cross_bank_graph`: Dedicated Graph XGBoost (`s_graph`) combining local graph
     + approved cross-bank M6 hint features (when available)
  4. `full_fusion`: Per-bank LR stacking head combining
     `[s_local, s_global, s_graph, *CROSS_BANK_FEATURE_COLUMNS]`

Exports:
  - `artifacts/experiments/e8_ablations.json`
  - `artifacts/experiments/investigation_alerts.json` (token-only IDs, XGBoost-only SHAP)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from sklearn.metrics import average_precision_score

from ml.experiments.runner import (
    bootstrap_pr_auc_ci,
    compute_classification_metrics,
    load_seeds_config,
    save_experiment_artifact,
    set_all_seeds,
)
from ml.explain.shap_explainer import EXPLANATION_DISCLAIMER, EXPLANATION_SOURCE, explain_top_k_alerts
from ml.features.cross_bank_features import (
    CROSS_BANK_FEATURE_COLUMNS,
    empty_cross_bank_features,
    join_m6_hints_locally,
    load_m6_hints_json,
)
from ml.features.local_graph_features import LOCAL_GRAPH_COLUMNS
from ml.features.schema import CONSORTIUM_CLIENTS, SHARED_CORE_COLUMNS
from ml.models.calibration import load_calibration_bundle
from ml.models.fusion import (
    FUSION_INPUT_COLUMNS,
    GraphXGBoostModel,
    LocalFusionStacker,
    build_fusion_matrix,
    compute_ring_score,
)
from ml.models.local_xgboost import LocalXGBoostModel


def _load_bank_cross_bank_matrix(
    bank_id: str,
    split: str,
    raw_row_ids: pl.Series,
    m6_hints_dir: Path,
    local_token_map_path: Path | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Load bank-scoped M6 hints if present, else return neutral zero cross-bank features."""
    hint_path = m6_hints_dir / f"m6_hints_{bank_id}_{split}.json"
    fallback_path = m6_hints_dir / f"m6_hints_{bank_id}.json"
    target_path = hint_path if hint_path.exists() else fallback_path
    hints = load_m6_hints_json(target_path) if target_path.exists() else []

    if not hints:
        df = empty_cross_bank_features(raw_row_ids)
        return df.select(CROSS_BANK_FEATURE_COLUMNS).to_numpy().astype(np.float32), {
            "source": "none_neutral_zeros",
            "hints_loaded": 0,
        }

    split_tx_path = Path("artifacts/data") / f"{bank_id}_{split}.parquet"
    if not split_tx_path.exists():
        df = empty_cross_bank_features(raw_row_ids)
        return df.select(CROSS_BANK_FEATURE_COLUMNS).to_numpy().astype(np.float32), {
            "source": "missing_split_parquet_neutral_zeros",
            "hints_loaded": len(hints),
        }

    tx_df = pl.read_parquet(split_tx_path, columns=["raw_row_id", "src_entity_key", "dst_entity_key"])
    token_map: dict[str, str] = {}
    if local_token_map_path is not None and local_token_map_path.exists():
        token_map = json.loads(local_token_map_path.read_text(encoding="utf-8"))

    cb_df, meta = join_m6_hints_locally(
        local_tx_df=tx_df,
        hints=hints,
        local_token_map=token_map if token_map else None,
    )
    meta["source"] = str(target_path)
    return cb_df.select(CROSS_BANK_FEATURE_COLUMNS).to_numpy().astype(np.float32), meta


def _build_bank_ablation_and_alerts(
    bank_id: str,
    features_dir: Path,
    preds_dir: Path,
    models_dir: Path,
    m6_hints_dir: Path,
    global_preds_dir: Path | None = None,
    seed: int = 42,
    n_bootstrap: int = 200,
    top_k_alerts: int = 10,
) -> tuple[dict[str, Any], dict[str, dict[str, np.ndarray]], list[dict[str, Any]]]:
    """Run E8 ablations and generate top-K alert payloads for one bank."""
    g_preds_dir = global_preds_dir if global_preds_dir is not None else preds_dir
    tr_shared = pl.read_parquet(features_dir / f"{bank_id}_train_shared.parquet")
    va_shared = pl.read_parquet(features_dir / f"{bank_id}_val_shared.parquet")
    te_shared = pl.read_parquet(features_dir / f"{bank_id}_test_shared.parquet")

    tr_lg = pl.read_parquet(features_dir / f"{bank_id}_train_local_graph.parquet")
    va_lg = pl.read_parquet(features_dir / f"{bank_id}_val_local_graph.parquet")
    te_lg = pl.read_parquet(features_dir / f"{bank_id}_test_local_graph.parquet")

    va_e1 = pl.read_parquet(preds_dir / f"{bank_id}_val_e1_preds.parquet")
    te_e1 = pl.read_parquet(preds_dir / f"{bank_id}_test_e1_preds.parquet")

    va_global = pl.read_parquet(g_preds_dir / f"{bank_id}_val_global_preds.parquet")
    te_global = pl.read_parquet(g_preds_dir / f"{bank_id}_test_global_preds.parquet")

    y_tr = tr_shared["is_laundering"].to_numpy().astype(np.int32)
    y_va = va_shared["is_laundering"].to_numpy().astype(np.int32)
    y_te = te_shared["is_laundering"].to_numpy().astype(np.int32)
    te_row_ids = te_shared["raw_row_id"].to_numpy()

    # Cross-bank features (local-only M6 join; neutral zeros if BE-1 hints not yet generated).
    token_map_path = models_dir / f"token_map_{bank_id}.json"
    cb_tr, cb_tr_meta = _load_bank_cross_bank_matrix(bank_id, "train", tr_shared["raw_row_id"], m6_hints_dir, token_map_path)
    cb_va, cb_va_meta = _load_bank_cross_bank_matrix(bank_id, "val", va_shared["raw_row_id"], m6_hints_dir, token_map_path)
    cb_te, cb_te_meta = _load_bank_cross_bank_matrix(bank_id, "test", te_shared["raw_row_id"], m6_hints_dir, token_map_path)

    # 1. `txn_only` vs `plus_local_graph` from E1 predictions; choose `s_local` strictly on `val` PR-AUC.
    s_txn_va = va_e1["s_local_xgb_shared_cal"].to_numpy().astype(np.float64)
    s_txn_te = te_e1["s_local_xgb_shared_cal"].to_numpy().astype(np.float64)
    s_lg_va = va_e1["s_local_xgb_cal"].to_numpy().astype(np.float64)
    s_lg_te = te_e1["s_local_xgb_cal"].to_numpy().astype(np.float64)

    val_pr_txn = float(average_precision_score(y_va, s_txn_va))
    val_pr_lg = float(average_precision_score(y_va, s_lg_va))
    if val_pr_txn > val_pr_lg:
        selected_s_local_source = "local_xgb_shared_txn_only"
        s_local_va, s_local_te = s_txn_va, s_txn_te
    else:
        selected_s_local_source = "local_xgb_plus_local_graph"
        s_local_va, s_local_te = s_lg_va, s_lg_te

    # 2. `s_global` from E2 Global MLP predictions.
    s_global_va = va_global["s_global_cal"].to_numpy().astype(np.float64)
    s_global_te = te_global["s_global_cal"].to_numpy().astype(np.float64)

    # 3. `s_graph` from dedicated Graph XGBoost over [local_graph, cross_bank_m6].
    graph_feature_names = list(LOCAL_GRAPH_COLUMNS) + list(CROSS_BANK_FEATURE_COLUMNS)
    X_graph_tr = np.hstack([tr_lg.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32), cb_tr])
    X_graph_va = np.hstack([va_lg.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32), cb_va])
    X_graph_te = np.hstack([te_lg.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32), cb_te])

    graph_xgb = GraphXGBoostModel(bank_id=bank_id, feature_names=graph_feature_names, seed=seed)
    graph_meta = graph_xgb.fit(X_graph_tr, y_tr, X_val=X_graph_va, y_val=y_va, val_split_name="val")
    graph_xgb.save(models_dir / f"graph_xgb_{bank_id}.json")

    s_graph_va = graph_xgb.predict_proba(X_graph_va)
    s_graph_te = graph_xgb.predict_proba(X_graph_te)

    # 4. Full Fusion via per-bank Logistic Regression stacker (val-only OOF C-selection + threshold freeze).
    X_fusion_va = build_fusion_matrix(s_local_va, s_global_va, s_graph_va, cb_va)
    X_fusion_te = build_fusion_matrix(s_local_te, s_global_te, s_graph_te, cb_te)

    best_stacker: LocalFusionStacker | None = None
    best_stacker_meta: dict[str, Any] = {}
    c_search_results: list[dict[str, float]] = []
    for c_cand in (0.01, 0.1, 1.0, 10.0):
        cand = LocalFusionStacker(bank_id=bank_id, feature_names=FUSION_INPUT_COLUMNS, c_reg=c_cand, seed=seed)
        c_meta = cand.fit(X_fusion_va, y_va, fit_split_name="val")
        c_search_results.append(
            {
                "c_reg": float(c_cand),
                "val_oof_pr_auc": float(c_meta["val_oof_pr_auc"]),
                "val_oof_brier_score": float(c_meta["val_oof_brier_score"]),
            }
        )
        if best_stacker is None:
            best_stacker, best_stacker_meta = cand, c_meta
        else:
            better_pr = c_meta["val_oof_pr_auc"] > best_stacker_meta["val_oof_pr_auc"] + 1e-6
            tied_better_brier = (
                abs(c_meta["val_oof_pr_auc"] - best_stacker_meta["val_oof_pr_auc"]) <= 1e-6
                and c_meta["val_oof_brier_score"] < best_stacker_meta["val_oof_brier_score"]
            )
            if better_pr or tied_better_brier:
                best_stacker, best_stacker_meta = cand, c_meta

    assert best_stacker is not None
    stacker = best_stacker
    stacker_meta = {
        **best_stacker_meta,
        "selected_s_local_source": selected_s_local_source,
        "val_pr_auc_txn_only": val_pr_txn,
        "val_pr_auc_plus_local_graph": val_pr_lg,
        "c_reg_grid_search_val_oof": c_search_results,
    }
    stacker.metadata = stacker_meta
    stacker.save(models_dir / f"fusion_lr_{bank_id}.json")

    s_fused_te = stacker.predict_proba(X_fusion_te)

    # Load validation-frozen thresholds from E1 calibration bundle when available.
    cal_path = models_dir / f"calibration_{bank_id}.json"
    cal_bundle = load_calibration_bundle(cal_path) if cal_path.exists() else {}
    local_xgb_thresholds = cal_bundle.get("local_xgboost", {}).get("thresholds")
    local_xgb_shared_thresholds = cal_bundle.get("local_xgboost_shared_only", {}).get("thresholds")

    # Compute ring score on test set.
    ring_scores_te = compute_ring_score(
        fused_score=s_fused_te,
        s_graph=s_graph_te,
        seen_at_n_banks=cb_te[:, CROSS_BANK_FEATURE_COLUMNS.index("seen_at_n_banks")],
        component_size=cb_te[:, CROSS_BANK_FEATURE_COLUMNS.index("component_size")],
        in_known_ring=cb_te[:, CROSS_BANK_FEATURE_COLUMNS.index("in_known_ring")],
    )

    bank_report = {
        "bank_id": bank_id,
        "test_rows": int(y_te.shape[0]),
        "test_positives": int((y_te == 1).sum()),
        "test_prevalence": float((y_te == 1).mean()),
        "cross_bank_hint_coverage": {"train": cb_tr_meta, "val": cb_va_meta, "test": cb_te_meta},
        "graph_xgboost_metadata": graph_meta,
        "fusion_lr_metadata": stacker_meta,
        "ablations": {
            "txn_only": {
                **compute_classification_metrics(y_te, s_txn_te, local_xgb_shared_thresholds),
                "pr_auc_bootstrap_ci": bootstrap_pr_auc_ci(y_te, s_txn_te, n_bootstrap=n_bootstrap, seed=seed),
            },
            "plus_local_graph": {
                **compute_classification_metrics(y_te, s_lg_te, local_xgb_thresholds),
                "pr_auc_bootstrap_ci": bootstrap_pr_auc_ci(y_te, s_lg_te, n_bootstrap=n_bootstrap, seed=seed),
            },
            "plus_cross_bank_graph": {
                **compute_classification_metrics(y_te, s_graph_te),
                "pr_auc_bootstrap_ci": bootstrap_pr_auc_ci(y_te, s_graph_te, n_bootstrap=n_bootstrap, seed=seed),
            },
            "full_fusion": {
                **compute_classification_metrics(y_te, s_fused_te, stacker.thresholds),
                "pr_auc_bootstrap_ci": bootstrap_pr_auc_ci(y_te, s_fused_te, n_bootstrap=n_bootstrap, seed=seed),
            },
        },
    }

    pooled_arrays = {
        "txn_only": {"y": y_te, "p": s_txn_te},
        "plus_local_graph": {"y": y_te, "p": s_lg_te},
        "plus_cross_bank_graph": {"y": y_te, "p": s_graph_te},
        "full_fusion": {"y": y_te, "p": s_fused_te},
    }

    # Build top-K investigation alerts with XGBoost-only SHAP (zero raw account/entity IDs).
    alerts: list[dict[str, Any]] = []
    xgb_path = models_dir / f"local_xgb_{bank_id}.json"
    top_idx = np.argsort(-s_fused_te)[: min(top_k_alerts, int(y_te.shape[0]))]
    shap_map: dict[int, list[dict[str, Any]]] = {}
    if xgb_path.exists() and top_idx.size > 0:
        local_xgb = LocalXGBoostModel.load(xgb_path)
        X_te_full = np.hstack(
            [
                te_shared.select(SHARED_CORE_COLUMNS).to_numpy().astype(np.float32),
                te_lg.select(LOCAL_GRAPH_COLUMNS).to_numpy().astype(np.float32),
            ]
        )
        shap_res = explain_top_k_alerts(
            xgb_classifier=local_xgb.model,
            X_full=X_te_full[top_idx],
            feature_names=local_xgb.feature_names,
            row_ids=te_row_ids[top_idx],
            scores=s_lg_te[top_idx],
            top_k_alerts=int(top_idx.size),
            top_k_features=5,
        )
        for row in shap_res["rows"]:
            shap_map[int(row["raw_row_id"])] = [
                {"feature": r["feature_name"], "shap_value": r["shap_value"]}
                for r in row["top_reasons"]
            ]

    for idx in top_idx:
        rid = int(te_row_ids[idx])
        alerts.append(
            {
                "alert_id": f"alert-{bank_id}-{rid}",
                "bank_id": bank_id,
                "token": f"tok_row_{bank_id}_{rid}",
                "fused_risk_score": float(s_fused_te[idx]),
                "local_xgboost_score": float(s_local_te[idx]),
                "global_mlp_score": float(s_global_te[idx]),
                "graph_feature_score": float(s_graph_te[idx]),
                "ring_score": float(ring_scores_te[idx]),
                "time_bucket": "2022-09-09_to_10_test_window",
                "top_5_shap_reasons": shap_map.get(rid, []),
                "explanation_source": EXPLANATION_SOURCE,
                "shap_scope_note": EXPLANATION_DISCLAIMER,
                "neighbourhood_tokens": [],
                "versions": {
                    "global_mlp": "global_mlp_e2_fedavg",
                    "local_xgboost": f"local_xgb_{bank_id}",
                    "graph_xgboost": f"graph_xgb_{bank_id}",
                    "fusion_head": f"fusion_lr_{bank_id}",
                    "feature_schema": "v1.0.0",
                },
            }
        )

    return bank_report, pooled_arrays, alerts


def run_e8_ablations(
    features_dir: Path = Path("artifacts/data/features"),
    preds_dir: Path = Path("artifacts/data/predictions"),
    models_dir: Path = Path("artifacts/models"),
    m6_hints_dir: Path = Path("artifacts/data/m6_hints"),
    out_ablation_path: Path = Path("artifacts/experiments/e8_ablations.json"),
    out_alerts_path: Path = Path("artifacts/experiments/investigation_alerts.json"),
    global_preds_dir: Path | None = None,
    seed: int | None = None,
    n_bootstrap: int = 200,
) -> dict[str, Any]:
    """Run E8 ablations across all 4 banks and export E8 + investigation alert artifacts."""
    if seed is None:
        seed = int(load_seeds_config().get("primary_seed", 42))
    set_all_seeds(seed)

    per_bank: dict[str, Any] = {}
    pooled_collect: dict[str, dict[str, list[np.ndarray]]] = {
        k: {"y": [], "p": []}
        for k in ("txn_only", "plus_local_graph", "plus_cross_bank_graph", "full_fusion")
    }
    all_alerts: list[dict[str, Any]] = []

    for bank_id in CONSORTIUM_CLIENTS:
        bank_rep, bank_pooled, bank_alerts = _build_bank_ablation_and_alerts(
            bank_id=bank_id,
            features_dir=features_dir,
            preds_dir=preds_dir,
            models_dir=models_dir,
            m6_hints_dir=m6_hints_dir,
            global_preds_dir=global_preds_dir,
            seed=seed,
            n_bootstrap=n_bootstrap,
        )
        per_bank[bank_id] = bank_rep
        for name, pair in bank_pooled.items():
            pooled_collect[name]["y"].append(pair["y"])
            pooled_collect[name]["p"].append(pair["p"])
        all_alerts.extend(bank_alerts)

    pooled_metrics: dict[str, Any] = {}
    for name, lists in pooled_collect.items():
        y_all = np.concatenate(lists["y"])
        p_all = np.concatenate(lists["p"])
        pooled_metrics[name] = {
            **compute_classification_metrics(y_all, p_all),
            "pr_auc_bootstrap_ci": bootstrap_pr_auc_ci(y_all, p_all, n_bootstrap=n_bootstrap, seed=seed),
        }

    all_alerts.sort(key=lambda a: a["fused_risk_score"], reverse=True)

    ablation_payload = {
        "experiment": "E8_ablations",
        "is_mock": False,
        "seed": seed,
        "fusion_architecture": {
            "s_local": "local_xgboost_calibrated",
            "s_global": "global_mlp_calibrated",
            "s_graph": "graph_xgboost_calibrated",
            "approved_cross_bank_features": list(CROSS_BANK_FEATURE_COLUMNS),
            "stacker": "logistic_regression_val_only",
        },
        "evaluation_split": "test_2022-09-09_to_2022-09-10",
        "calibration_and_stacker_fit_split": "val_2022-09-07_to_2022-09-08",
        "pooled": pooled_metrics,
        "per_bank": per_bank,
        "honest_claims_note": (
            "If Channel B M6 hints are not yet present in artifacts/data/m6_hints/, "
            "cross-bank hint features default to neutral zeros and cross-bank uplift "
            "reflects local graph features only until BE-1 hints are joined."
        ),
    }
    save_experiment_artifact(ablation_payload, out_ablation_path)

    alerts_payload = {
        "is_mock": False,
        "explanation_source": EXPLANATION_SOURCE,
        "shap_scope_note": EXPLANATION_DISCLAIMER,
        "alerts": all_alerts[:50],
    }
    save_experiment_artifact(alerts_payload, out_alerts_path)
    return ablation_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FinShield E8 feature & fusion ablations.")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--n-bootstrap", type=int, default=200)
    args = parser.parse_args()
    res = run_e8_ablations(seed=args.seed, n_bootstrap=args.n_bootstrap)
    print(json.dumps({"pooled": res["pooled"]}, indent=2))


if __name__ == "__main__":
    main()
