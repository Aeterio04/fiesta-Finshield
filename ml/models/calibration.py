"""Validation-only probability calibration and operating-threshold selection (PRD §6.6).

Strictly forbids fitting calibrators or selecting thresholds on 'test' (or 'train').
All calibrators serialize purely as JSON (no pickle dependency).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_curve
from sklearn.model_selection import StratifiedKFold

ALLOWED_CALIBRATION_SPLITS = frozenset({"val", "validation"})


def _safe_logit(probs: np.ndarray, eps: float = 1.0e-6) -> np.ndarray:
    p = np.clip(np.asarray(probs, dtype=np.float64).reshape(-1), eps, 1.0 - eps)
    return np.log(p / (1.0 - p))


def compute_ece(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> float:
    """Compute 10-bin Expected Calibration Error."""
    y = np.asarray(y_true, dtype=np.float64).reshape(-1)
    p = np.clip(np.asarray(probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    if y.size == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        if i == n_bins - 1:
            mask = (p >= lo) & (p <= hi)
        else:
            mask = (p >= lo) & (p < hi)
        if np.any(mask):
            ece += (float(mask.sum()) / float(y.size)) * abs(float(y[mask].mean()) - float(p[mask].mean()))
    return float(ece)


def compute_calibration_metrics(y_true: np.ndarray, probs: np.ndarray) -> dict[str, float]:
    """Compute Brier score and ECE."""
    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.clip(np.asarray(probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    return {
        "brier_score": float(brier_score_loss(y, p)),
        "ece": compute_ece(y, p, n_bins=10),
    }


def _fit_platt_params(raw_probs: np.ndarray, y_true: np.ndarray) -> dict[str, Any]:
    X_logit = _safe_logit(raw_probs).reshape(-1, 1)
    lr = LogisticRegression(C=1.0, solver="lbfgs", max_iter=1000)
    lr.fit(X_logit, y_true)
    return {
        "method": "platt",
        "coef": float(lr.coef_[0, 0]),
        "intercept": float(lr.intercept_[0]),
    }


def _apply_platt_params(params: dict[str, Any], raw_probs: np.ndarray) -> np.ndarray:
    logits = _safe_logit(raw_probs)
    z = float(params["coef"]) * logits + float(params["intercept"])
    z = np.clip(z, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-z))


def _fit_isotonic_params(raw_probs: np.ndarray, y_true: np.ndarray) -> dict[str, Any]:
    p = np.clip(np.asarray(raw_probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
    iso.fit(p, y_true)
    return {
        "method": "isotonic",
        "x_thresholds": [float(v) for v in iso.X_thresholds_],
        "y_thresholds": [float(v) for v in iso.y_thresholds_],
    }


def _apply_isotonic_params(params: dict[str, Any], raw_probs: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(raw_probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    xs = np.asarray(params["x_thresholds"], dtype=np.float64)
    ys = np.asarray(params["y_thresholds"], dtype=np.float64)
    return np.interp(p, xs, ys)


def apply_calibrator(calibrator_dict: dict[str, Any], raw_probs: np.ndarray) -> np.ndarray:
    """Apply a fitted JSON-serializable calibrator (Platt or Isotonic)."""
    method = calibrator_dict.get("method")
    if method == "platt":
        return _apply_platt_params(calibrator_dict, raw_probs)
    if method == "isotonic":
        return _apply_isotonic_params(calibrator_dict, raw_probs)
    raise ValueError(f"Unsupported calibrator method: {method!r}")


def fit_calibrator(
    raw_probs: np.ndarray,
    y_true: np.ndarray,
    fit_split_name: str = "val",
    method: str = "auto",
    seed: int = 42,
) -> dict[str, Any]:
    """Fit Platt or Isotonic calibrator strictly on validation data (forbids 'test' and 'train').

    When method='auto', evaluates Platt vs Isotonic via 3-fold stratified CV on the validation
    split (without touching test) to pick the lower Brier-score method, then refits on full val.
    """
    if fit_split_name.lower() not in ALLOWED_CALIBRATION_SPLITS:
        raise ValueError(
            f"Calibrator MUST be fit strictly on validation data ('val'/'validation'); "
            f"got fit_split_name={fit_split_name!r}."
        )

    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.clip(np.asarray(raw_probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    if y.shape[0] != p.shape[0] or y.shape[0] == 0:
        raise ValueError("Invalid calibration input shapes.")
    if int((y == 1).sum()) == 0 or int((y == 0).sum()) == 0:
        raise ValueError("Calibration validation split must contain both classes.")

    chosen_method = method.lower()
    cv_brier: dict[str, float] = {}

    if chosen_method == "auto":
        n_pos = int((y == 1).sum())
        n_splits = min(3, n_pos, int((y == 0).sum()))
        if n_splits >= 2:
            skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=int(seed))
            oof_platt = np.zeros_like(p)
            oof_iso = np.zeros_like(p)
            for tr_idx, va_idx in skf.split(p, y):
                p_par = _fit_platt_params(p[tr_idx], y[tr_idx])
                i_par = _fit_isotonic_params(p[tr_idx], y[tr_idx])
                oof_platt[va_idx] = _apply_platt_params(p_par, p[va_idx])
                oof_iso[va_idx] = _apply_isotonic_params(i_par, p[va_idx])
            cv_brier["platt"] = float(brier_score_loss(y, oof_platt))
            cv_brier["isotonic"] = float(brier_score_loss(y, oof_iso))
            chosen_method = "platt" if cv_brier["platt"] <= cv_brier["isotonic"] else "isotonic"
        else:
            chosen_method = "platt"

    if chosen_method == "platt":
        cal = _fit_platt_params(p, y)
    elif chosen_method == "isotonic":
        cal = _fit_isotonic_params(p, y)
    else:
        raise ValueError(f"Unsupported calibration method: {method!r}")

    cal_probs = apply_calibrator(cal, p)
    cal["fit_split"] = fit_split_name
    cal["selection_cv_brier"] = cv_brier
    cal["val_uncalibrated_metrics"] = compute_calibration_metrics(y, p)
    cal["val_calibrated_metrics"] = compute_calibration_metrics(y, cal_probs)
    return cal


def select_operating_thresholds(
    y_true: np.ndarray,
    cal_probs: np.ndarray,
    fit_split_name: str = "val",
    fpr_targets: tuple[float, ...] = (0.005, 0.01, 0.05),
) -> dict[str, dict[str, float]]:
    """Select validation-only operating thresholds meeting FPR targets (PRD §6.6)."""
    if fit_split_name.lower() not in ALLOWED_CALIBRATION_SPLITS:
        raise ValueError(
            f"Operating thresholds MUST be selected strictly on validation data; "
            f"got fit_split_name={fit_split_name!r}."
        )

    y = np.asarray(y_true, dtype=np.int32).reshape(-1)
    p = np.clip(np.asarray(cal_probs, dtype=np.float64).reshape(-1), 0.0, 1.0)
    fpr, tpr, thresholds = roc_curve(y, p)

    selected: dict[str, dict[str, float]] = {}
    n_pos = max(int((y == 1).sum()), 1)
    n_total = max(int(y.shape[0]), 1)

    for target in fpr_targets:
        valid_idx = np.where(fpr <= float(target))[0]
        if valid_idx.size == 0:
            thr = 1.0
        else:
            best_i = valid_idx[-1]  # Highest TPR while keeping FPR <= target
            thr = float(min(max(thresholds[best_i], 0.0), 1.0))

        preds = (p >= thr).astype(np.int32)
        tp = int(((preds == 1) & (y == 1)).sum())
        fp = int(((preds == 1) & (y == 0)).sum())
        neg_total = max(int((y == 0).sum()), 1)
        selected[f"fpr_{target:.3f}"] = {
            "target_fpr": float(target),
            "threshold": thr,
            "val_fpr": float(fp / neg_total),
            "val_recall": float(tp / n_pos),
            "val_precision": float(tp / max(tp + fp, 1)),
            "val_alert_rate": float((tp + fp) / n_total),
        }
    return selected


def save_calibration_bundle(bundle: dict[str, Any], path: Path) -> None:
    """Save JSON calibration & threshold bundle."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")


def load_calibration_bundle(path: Path) -> dict[str, Any]:
    """Load JSON calibration & threshold bundle."""
    return json.loads(path.read_text(encoding="utf-8"))
