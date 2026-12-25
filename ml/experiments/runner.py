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
