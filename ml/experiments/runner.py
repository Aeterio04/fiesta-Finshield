"""Shared experiment runner utilities: seed locking, prevalence-aware metrics & bootstrap CIs."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import random
import subprocess
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score
import torch
import yaml

from ml.models.calibration import compute_calibration_metrics


def load_seeds_config(seeds_config_path: Path = Path("configs/seeds.yaml")) -> dict[str, Any]:
    """Load frozen global random seeds from configs/seeds.yaml."""
    if not seeds_config_path.exists():
        return {"primary_seed": 42, "all_seeds": [42, 1337, 2025]}
    return yaml.safe_load(seeds_config_path.read_text(encoding="utf-8")) or {}


def set_all_seeds(seed: int) -> None:
    """Lock Python, NumPy, and PyTorch random seeds."""
    random.seed(int(seed))
    np.random.seed(int(seed))
    torch.manual_seed(int(seed))


def get_git_commit_short() -> str:
    """Best-effort short git commit hash for experiment lineage."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        return res.stdout.strip()
    except Exception:
        return "unknown"


def evaluate_at_thresholds(
    y_true: np.ndarray,
    probs: np.ndarray,
    thresholds_bundle: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """Evaluate recall, precision, FPR, and alert rate at validation-fixed thresholds."""
    if not thresholds_bundle:
        return {}

    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.asarray(probs, dtype=np.float64).reshape(-1)
    n_pos = max(int((y == 1).sum()), 1)
    n_neg = max(int((y == 0).sum()), 1)
    n_tot = max(int(y.shape[0]), 1)

    results: dict[str, dict[str, float]] = {}
    for key, info in thresholds_bundle.items():
        thr = float(info["threshold"])
        preds = (p >= thr).astype(np.int32)
        tp = int(((preds == 1) & (y == 1)).sum())
        fp = int(((preds == 1) & (y == 0)).sum())
        results[key] = {
            "threshold": thr,
            "target_fpr": float(info.get("target_fpr", 0.0)),
            "recall": float(tp / n_pos),
            "precision": float(tp / max(tp + fp, 1)),
            "fpr": float(fp / n_neg),
            "alert_rate": float((tp + fp) / n_tot),
            "predicted_alerts": int(tp + fp),
            "true_positives_caught": tp,
        }
    return results


def compute_classification_metrics(
    y_true: np.ndarray,
    probs: np.ndarray,
    thresholds_bundle: dict[str, dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Compute prevalence-aware binary AML metrics (NFR-ML-01)."""
    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.clip(np.asarray(probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    n = int(y.shape[0])
    pos = int((y == 1).sum())
    prev = float(pos / n) if n > 0 else 0.0

    has_both = 0 < pos < n
    pr_auc = float(average_precision_score(y, p)) if has_both else None
    roc_auc = float(roc_auc_score(y, p)) if has_both else None
    cal_metrics = compute_calibration_metrics(y, p) if n > 0 else {"brier_score": 0.0, "ece": 0.0}

    return {
        "sample_count": n,
        "positive_count": pos,
        "prevalence": prev,
        "pr_auc": pr_auc,
        "roc_auc": roc_auc,
        "brier_score": cal_metrics["brier_score"],
        "ece": cal_metrics["ece"],
        "threshold_metrics": evaluate_at_thresholds(y, p, thresholds_bundle),
    }


def bootstrap_pr_auc_ci(
    y_true: np.ndarray,
    probs: np.ndarray,
    n_bootstrap: int = 200,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict[str, Any]:
    """Stratified bootstrap confidence interval for PR-AUC (preserving class prevalence)."""
    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.asarray(probs, dtype=np.float64).reshape(-1)
    pos_idx = np.flatnonzero(y == 1)
    neg_idx = np.flatnonzero(y == 0)
    if pos_idx.size == 0 or neg_idx.size == 0:
        return {"mean": None, "ci_low": None, "ci_high": None, "n_bootstrap": 0}

    rng = np.random.default_rng(int(seed))
    scores: list[float] = []
    for _ in range(int(n_bootstrap)):
        s_pos = rng.choice(pos_idx, size=pos_idx.size, replace=True)
        s_neg = rng.choice(neg_idx, size=neg_idx.size, replace=True)
        idx = np.concatenate([s_pos, s_neg])
        scores.append(float(average_precision_score(y[idx], p[idx])))

    arr = np.asarray(scores, dtype=np.float64)
    lo = float(np.percentile(arr, 100.0 * (alpha / 2.0)))
    hi = float(np.percentile(arr, 100.0 * (1.0 - alpha / 2.0)))
    return {
        "mean": float(arr.mean()),
        "std": float(arr.std()),
        "ci_low": lo,
        "ci_high": hi,
        "alpha": float(alpha),
        "n_bootstrap": int(n_bootstrap),
    }


def save_experiment_artifact(payload: dict[str, Any], out_path: Path) -> None:
    """Attach lineage metadata and persist experiment JSON artifact (zero raw PII)."""
    enriched = {
        **payload,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": get_git_commit_short(),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(enriched, indent=2), encoding="utf-8")


def summarize_multiseed_metrics(values: list[float]) -> dict[str, float]:
    """Aggregate a scalar metric across locked seeds (mean, sample std, min, max)."""
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        raise ValueError("Cannot summarize empty seed metric list.")
    std = float(arr.std(ddof=1)) if arr.size > 1 else 0.0
    return {
        "n_seeds": int(arr.size),
        "mean": float(arr.mean()),
        "std": std,
        "min": float(arr.min()),
        "max": float(arr.max()),
        "values": [float(v) for v in arr],
    }


def run_ml1_multiseed_verification(
    seeds: list[int] | None = None,
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    base_models_dir: Path = Path("artifacts/models"),
    base_experiments_dir: Path = Path("artifacts/experiments"),
    out_summary_json: Path = Path("artifacts/experiments/ml1_multiseed_summary.json"),
    n_bootstrap: int = 200,
    mlp_max_epochs: int = 12,
    reuse_primary_seed_42: bool = True,
) -> dict[str, Any]:
    """Run multi-seed verification ([42, 1337, 2025]) for E1 and E8 without clobbering seed=42."""
    from ml.experiments.e1_baselines import run_e1_baselines
    from ml.experiments.e8_ablations import run_e8_ablations

    if seeds is None:
        seeds = [int(s) for s in load_seeds_config().get("all_seeds", [42, 1337, 2025])]

    e1_runs: dict[str, dict[str, Any]] = {}
    e8_runs: dict[str, dict[str, Any]] = {}
    global_preds_dir = data_dir / "predictions"
    multiseed_root = base_experiments_dir / "multiseed"
    multiseed_root.mkdir(parents=True, exist_ok=True)

    for s in seeds:
        s_key = f"seed_{s}"
        if reuse_primary_seed_42 and s == 42 and (base_experiments_dir / "e1_baselines.json").exists() and (base_experiments_dir / "e8_ablations.json").exists():
            print(f"[MultiSeed] Reusing existing frozen seed=42 E1/E8 artifacts.", flush=True)
            e1_res = json.loads((base_experiments_dir / "e1_baselines.json").read_text(encoding="utf-8"))
            e8_res = json.loads((base_experiments_dir / "e8_ablations.json").read_text(encoding="utf-8"))
        else:
            s_dir = multiseed_root / s_key
            s_models = s_dir / "models"
            s_preds = s_dir / "predictions"
            s_e1_json = s_dir / "e1_baselines.json"
            s_e8_json = s_dir / "e8_ablations.json"
            s_alerts_json = s_dir / "investigation_alerts.json"

            print(f"[MultiSeed] Running E1 for seed={s} -> {s_dir}", flush=True)
            e1_res = run_e1_baselines(
                data_dir=data_dir,
                features_dir=features_dir,
                models_dir=s_models,
                out_json=s_e1_json,
                preds_dir=s_preds,
                seed=s,
                n_bootstrap=n_bootstrap,
                mlp_max_epochs=mlp_max_epochs,
            )
            print(f"[MultiSeed] Running E8 for seed={s} -> {s_dir}", flush=True)
            e8_res = run_e8_ablations(
                features_dir=features_dir,
                preds_dir=s_preds,
                models_dir=s_models,
                out_ablation_path=s_e8_json,
                out_alerts_path=s_alerts_json,
                global_preds_dir=global_preds_dir,
                seed=s,
                n_bootstrap=n_bootstrap,
            )
        e1_runs[s_key] = e1_res
        e8_runs[s_key] = e8_res

    banks = ["bank_A", "bank_B", "bank_C", "bank_D"]
    e1_summary: dict[str, Any] = {
        "pooled_test_pr_auc": {
            "local_xgboost": summarize_multiseed_metrics(
                [e1_runs[f"seed_{s}"]["macro_summary"]["pooled_test_local_xgboost"]["pr_auc"] for s in seeds]
            ),
            "local_only_mlp": summarize_multiseed_metrics(
                [e1_runs[f"seed_{s}"]["macro_summary"]["pooled_test_local_only_mlp"]["pr_auc"] for s in seeds]
            ),
        },
        "mean_per_bank_test_pr_auc": {
            m: summarize_multiseed_metrics(
                [e1_runs[f"seed_{s}"]["macro_summary"]["mean_per_bank_test_pr_auc"][m] for s in seeds]
            )
            for m in ("local_xgboost", "local_xgboost_shared_only", "local_only_mlp")
        },
        "per_bank": {
            b: {
                m: {
                    "pr_auc": summarize_multiseed_metrics(
                        [e1_runs[f"seed_{s}"]["banks"][b][m]["test_metrics"]["pr_auc"] for s in seeds]
                    ),
                    "recall_at_1pct_fpr": summarize_multiseed_metrics(
                        [
                            e1_runs[f"seed_{s}"]["banks"][b][m]["test_metrics"]["threshold_metrics"]["fpr_0.010"]["recall"]
                            for s in seeds
                        ]
                    ),
                    "recall_at_5pct_fpr": summarize_multiseed_metrics(
                        [
                            e1_runs[f"seed_{s}"]["banks"][b][m]["test_metrics"]["threshold_metrics"]["fpr_0.050"]["recall"]
                            for s in seeds
                        ]
                    ),
                }
                for m in ("local_xgboost", "local_xgboost_shared_only", "local_only_mlp")
            }
            for b in banks
        },
    }

    e8_summary: dict[str, Any] = {
        "pooled_test_pr_auc": {
            ab: summarize_multiseed_metrics([e8_runs[f"seed_{s}"]["pooled"][ab]["pr_auc"] for s in seeds])
            for ab in ("txn_only", "plus_local_graph", "plus_cross_bank_graph", "full_fusion")
        },
        "pooled_test_roc_auc": {
            ab: summarize_multiseed_metrics([e8_runs[f"seed_{s}"]["pooled"][ab]["roc_auc"] for s in seeds])
            for ab in ("txn_only", "plus_local_graph", "plus_cross_bank_graph", "full_fusion")
        },
        "per_bank_full_fusion": {
            b: {
                "pr_auc": summarize_multiseed_metrics(
                    [e8_runs[f"seed_{s}"]["per_bank"][b]["ablations"]["full_fusion"]["pr_auc"] for s in seeds]
                ),
                "recall_at_1pct_fpr": summarize_multiseed_metrics(
                    [
                        e8_runs[f"seed_{s}"]["per_bank"][b]["ablations"]["full_fusion"]["threshold_metrics"]["fpr_0.010"]["recall"]
                        for s in seeds
                    ]
                ),
                "recall_at_5pct_fpr": summarize_multiseed_metrics(
                    [
                        e8_runs[f"seed_{s}"]["per_bank"][b]["ablations"]["full_fusion"]["threshold_metrics"]["fpr_0.050"]["recall"]
                        for s in seeds
                    ]
                ),
            }
            for b in banks
        },
        "per_bank_txn_only_recall_at_1pct_fpr": {
            b: summarize_multiseed_metrics(
                [
                    e8_runs[f"seed_{s}"]["per_bank"][b]["ablations"]["txn_only"]["threshold_metrics"]["fpr_0.010"]["recall"]
                    for s in seeds
                ]
            )
            for b in banks
            if "fpr_0.010" in e8_runs[f"seed_{seeds[0]}"]["per_bank"][b]["ablations"]["txn_only"].get("threshold_metrics", {})
        },
    }

    payload = {
        "verification": "ML1_Day4_multiseed_E1_E8",
        "seeds": seeds,
        "seed_config_source": "configs/seeds.yaml",
        "reused_primary_seed_42": bool(reuse_primary_seed_42),
        "e1_summary": e1_summary,
        "e8_summary": e8_summary,
        "notes": (
            "E8 uses the frozen E2 GlobalMLP predictions (seed=42) across E1/E8 seeds; "
            "per-seed variation captures local XGBoost, local MLP, GraphXGBoost, calibration, "
            "and LR fusion stacker variance. Re-run after BE-1 merges live M6 hints."
        ),
    }
    save_experiment_artifact(payload, out_summary_json)
    print(f"[MultiSeed] Saved summary -> {out_summary_json}", flush=True)
    return payload


def run_ml2_multiseed_verification(
    seeds: list[int] | None = None,
    data_dir: Path = Path("artifacts/data"),
    features_dir: Path = Path("artifacts/data/features"),
    base_models_dir: Path = Path("artifacts/models"),
    base_experiments_dir: Path = Path("artifacts/experiments"),
    out_summary_json: Path = Path("artifacts/experiments/ml2_multiseed_summary.json"),
    e2_max_rounds: int = 8,
    e2_local_epochs: int = 1,
    e2_batch_size: int = 2048,
    e3_rounds: int = 3,
    e3_neg_sample_ratio: float = 0.20,
    n_bootstrap: int = 100,
    reuse_primary_seed_42: bool = True,
) -> dict[str, Any]:
    """Run ML-2 Day 4 multi-seed verification ([42, 1337, 2025]) for E2, E3 & 3-cycle RDP."""
    import yaml
    from ml.experiments.e2_federated_uplift import run_e2_federated_uplift
    from ml.experiments.e3_privacy_utility import run_e3_privacy_utility
    from ml.privacy.privacy_accounting import CumulativePrivacyAccountant

    torch.set_num_threads(2)
    if seeds is None:
        seeds = [int(s) for s in load_seeds_config().get("all_seeds", [42, 1337, 2025])]

    e2_runs: dict[str, dict[str, Any]] = {}
    e3_runs: dict[str, dict[str, Any]] = {}
    multiseed_root = base_experiments_dir / "multiseed"
    multiseed_root.mkdir(parents=True, exist_ok=True)

    for s in seeds:
        s_key = f"seed_{s}"
        s_dir = multiseed_root / s_key
        s_models = s_dir / "models"
        s_e1 = s_dir / "e1_baselines.json"
        if not s_e1.exists():
            s_e1 = base_experiments_dir / "e1_baselines.json"

        # E2
        if reuse_primary_seed_42 and s == 42 and (base_experiments_dir / "e2_federated_uplift.json").exists():
            print("[ML2-MultiSeed] Reusing existing frozen seed=42 E2 artifact.", flush=True)
            e2_res = json.loads((base_experiments_dir / "e2_federated_uplift.json").read_text(encoding="utf-8"))
        else:
            print(f"[ML2-MultiSeed] Running E2 for seed={s} -> {s_dir}", flush=True)
            e2_res = run_e2_federated_uplift(
                data_dir=data_dir,
                features_dir=features_dir,
                models_dir=s_models,
                e1_json=s_e1,
                out_json=s_dir / "e2_federated_uplift.json",
                max_rounds=e2_max_rounds,
                local_epochs=e2_local_epochs,
                batch_size=e2_batch_size,
                seed=s,
                n_bootstrap=n_bootstrap,
            )
        e2_runs[s_key] = e2_res

        # E3 (also populates primary artifacts/experiments/e3_privacy_utility.json for seed=42 if missing)
        primary_e3 = base_experiments_dir / "e3_privacy_utility.json"
        if s == 42 and primary_e3.exists() and reuse_primary_seed_42:
            print("[ML2-MultiSeed] Reusing existing seed=42 E3 artifact.", flush=True)
            e3_res = json.loads(primary_e3.read_text(encoding="utf-8"))
        elif s == 42:
            print("[ML2-MultiSeed] Running primary seed=42 E3 -> artifacts/experiments/e3_privacy_utility.json", flush=True)
            e3_res = run_e3_privacy_utility(
                data_dir=data_dir,
                features_dir=features_dir,
                models_dir=base_models_dir,
                out_json=primary_e3,
                rounds=e3_rounds,
                local_epochs=1,
                batch_size=2048,
                neg_sample_ratio=e3_neg_sample_ratio,
                seed=s,
            )
        else:
            print(f"[ML2-MultiSeed] Running E3 for seed={s} -> {s_dir}", flush=True)
            e3_res = run_e3_privacy_utility(
                data_dir=data_dir,
                features_dir=features_dir,
                models_dir=s_models,
                out_json=s_dir / "e3_privacy_utility.json",
                rounds=e3_rounds,
                local_epochs=1,
                batch_size=2048,
                neg_sample_ratio=e3_neg_sample_ratio,
                seed=s,
            )
        e3_runs[s_key] = e3_res

    # Cumulative 3-cycle RDP accountant verification matching configs/mlops_schedule.yaml
    sched = yaml.safe_load(Path("configs/mlops_schedule.yaml").read_text(encoding="utf-8"))
    acct = CumulativePrivacyAccountant(record_delta=1.0e-5, client_delta=0.05)
    cycle_trace: list[dict[str, Any]] = []
    for cyc in sched["outer_cadence"]["cycles"]:
        cid = int(cyc["cycle_id"])
        acct.record_p2_cycle(
            cycle_id=cid,
            sample_rate=0.012,
            noise_multiplier=1.1,
            steps=75,
            clipping_norm=1.0,
            dataset_size=150_000,
            epochs=1,
            composition_period=f"cycles_1_to_{cid}",
        )
        acct.record_p1_round(
            cycle_id=cid,
            round_id=f"c{cid}_r01",
            noise_multiplier=1.2,
            clipping_norm=1.0,
            steps=3,
            sample_rate=1.0,
            composition_period=f"cycles_1_to_{cid}",
        )
        cycle_trace.append(
            {
                "cycle_id": cid,
                "train_window": cyc["train_window"],
                "record_level_summary": acct.get_record_level_summary(),
                "client_level_summary": acct.get_client_level_summary(),
            }
        )

    # Aggregate E2 metrics across seeds
    e2_pooled_pr = [e2_runs[f"seed_{s}"]["macro_summary"]["pooled_test_global_mlp"]["pr_auc"] for s in seeds]
    e2_mean_bank_pr = [e2_runs[f"seed_{s}"]["macro_summary"]["mean_per_bank_test_pr_auc_global_mlp"] for s in seeds]
    e2_uplift_pooled = [
        e2_runs[f"seed_{s}"]["macro_summary"]["pooled_uplift_delta"]
        for s in seeds
        if e2_runs[f"seed_{s}"]["macro_summary"].get("pooled_uplift_delta") is not None
    ]

    # Aggregate E3 curve points by label
    labels = [pt["label"] for pt in e3_runs[f"seed_{seeds[0]}"]["privacy_utility_curve"]]
    e3_by_label: dict[str, Any] = {}
    for lbl in labels:
        pts = [
            next(p for p in e3_runs[f"seed_{s}"]["privacy_utility_curve"] if p["label"] == lbl)
            for s in seeds
        ]
        prs = [float(p["pooled_test_metrics"]["pr_auc"]) for p in pts]
        eps_vals = []
        for p in pts:
            pa = p.get("privacy_accounting") or {}
            rec_e = (pa.get("record_level_dp") or {}).get("epsilon")
            cli_e = (pa.get("client_level_dp") or {}).get("epsilon")
            if p["privacy_mode"] == "P2" and rec_e is not None:
                eps_vals.append(float(rec_e))
            elif p["privacy_mode"] == "P1" and cli_e is not None:
                eps_vals.append(float(cli_e))
        pa0 = pts[0].get("privacy_accounting") or {}
        ref_ctx = (
            pa0.get("record_level_dp")
            if pts[0]["privacy_mode"] == "P2"
            else (pa0.get("client_level_dp") if pts[0]["privacy_mode"] == "P1" else None)
        )
        e3_by_label[lbl] = {
            "privacy_mode": pts[0]["privacy_mode"],
            "pooled_test_pr_auc": summarize_multiseed_metrics(prs),
            "epsilon_summary": summarize_multiseed_metrics(eps_vals) if eps_vals else None,
            "reference_privacy_context": ref_ctx,
        }

    payload = {
        "verification": "ML2_Day4_multiseed_E2_E3_and_3cycle_RDP",
        "seeds": seeds,
        "seed_config_source": "configs/seeds.yaml",
        "reused_primary_seed_42": bool(reuse_primary_seed_42),
        "e2_summary": {
            "pooled_test_pr_auc": summarize_multiseed_metrics(e2_pooled_pr),
            "mean_per_bank_test_pr_auc": summarize_multiseed_metrics(e2_mean_bank_pr),
            "pooled_uplift_vs_local_mlp": summarize_multiseed_metrics(e2_uplift_pooled) if e2_uplift_pooled else None,
        },
        "e3_summary": {
            "by_operating_point": e3_by_label,
        },
        "cumulative_3_cycle_rdp_verification": {
            "monotonic_record_level": all(
                cycle_trace[i]["record_level_summary"]["epsilon"] >= cycle_trace[i - 1]["record_level_summary"]["epsilon"]
                for i in range(1, len(cycle_trace))
            ),
            "monotonic_client_level": all(
                cycle_trace[i]["client_level_summary"]["epsilon"] >= cycle_trace[i - 1]["client_level_summary"]["epsilon"]
                for i in range(1, len(cycle_trace))
            ),
            "cycles": cycle_trace,
        },
        "honest_claims_note": (
            "E3 P1/P2 epsilon figures are always paired with mechanism, privacy_unit, delta, accountant, "
            "sample_rate, and composition_period. Record-level P2 protects single rows, NOT entities. "
            "P3 is a pairwise-mask simulation, not production SecAgg+."
        ),
    }
    save_experiment_artifact(payload, out_summary_json)
    print(f"[ML2-MultiSeed] Saved summary -> {out_summary_json}", flush=True)
    return payload


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run Day 4 multi-seed verification (ML-1 or ML-2).")
    parser.add_argument("--track", choices=("ml1", "ml2"), default="ml1")
    parser.add_argument("--seeds", type=int, nargs="*", default=None)
    parser.add_argument("--n-bootstrap", type=int, default=200)
    parser.add_argument("--mlp-max-epochs", type=int, default=12)
    args = parser.parse_args()
    if args.track == "ml1":
        run_ml1_multiseed_verification(
            seeds=args.seeds,
            n_bootstrap=args.n_bootstrap,
            mlp_max_epochs=args.mlp_max_epochs,
        )
    else:
        run_ml2_multiseed_verification(
            seeds=args.seeds,
            n_bootstrap=min(args.n_bootstrap, 100),
        )
