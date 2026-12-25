"""Top-5 local XGBoost SHAP TreeExplainer module (PRD §6.1, §10.5).

Explanations generated here strictly describe the local XGBoost score ONLY — never
the Global MLP, graph engine, or fused score.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import shap

EXPLANATION_SOURCE = "local_xgboost_only"
EXPLANATION_DISCLAIMER = (
    "SHAP values explain the local XGBoost score only — "
    "not the Global MLP, graph engine, or fused score."
)


def _extract_positive_shap_matrix(raw_shap: Any) -> np.ndarray:
    """Normalize shap.TreeExplainer output across SHAP versions to shape (N, F)."""
    if isinstance(raw_shap, list):
        # Binary classifier returning [neg_class_matrix, pos_class_matrix]
        arr = np.asarray(raw_shap[-1], dtype=np.float64)
    else:
        arr = np.asarray(raw_shap, dtype=np.float64)
        if arr.ndim == 3 and arr.shape[-1] == 2:
            arr = arr[:, :, 1]
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D SHAP matrix, got shape {arr.shape}")
    return arr


def explain_local_xgboost_rows(
    xgb_classifier: Any,
    X_rows: np.ndarray,
    feature_names: list[str],
    row_ids: list[int] | np.ndarray | None = None,
    scores: np.ndarray | None = None,
    top_k_features: int = 5,
) -> dict[str, Any]:
    """Compute top-K local XGBoost SHAP reasons for a selected subset of rows (no raw PII)."""
    X_arr = np.asarray(X_rows, dtype=np.float32)
    if X_arr.ndim != 2 or X_arr.shape[1] != len(feature_names):
        raise ValueError(f"Expected X_rows shape (N, {len(feature_names)}), got {X_arr.shape}")
    if X_arr.shape[0] == 0:
        return {
            "explanation_source": EXPLANATION_SOURCE,
            "disclaimer": EXPLANATION_DISCLAIMER,
            "rows": [],
        }

    explainer = shap.TreeExplainer(xgb_classifier)
    shap_matrix = _extract_positive_shap_matrix(explainer.shap_values(X_arr))

    if scores is None:
        scores_arr = np.asarray(xgb_classifier.predict_proba(X_arr)[:, 1], dtype=np.float64)
    else:
        scores_arr = np.asarray(scores, dtype=np.float64).reshape(-1)

    base_val = explainer.expected_value
    if isinstance(base_val, (list, np.ndarray)):
        base_scalar = float(np.asarray(base_val).reshape(-1)[-1])
    else:
        base_scalar = float(base_val)

    k = min(int(top_k_features), len(feature_names))
    explained_rows: list[dict[str, Any]] = []
    for i in range(X_arr.shape[0]):
        sv = shap_matrix[i]
        top_idx = np.argsort(-np.abs(sv))[:k]
        reasons = [
            {
                "feature_name": feature_names[int(j)],
                "feature_value": float(X_arr[i, int(j)]),
                "shap_value": float(sv[int(j)]),
                "abs_shap_value": float(abs(sv[int(j)])),
                "direction": "increases_risk" if sv[int(j)] >= 0.0 else "decreases_risk",
            }
            for j in top_idx
        ]
        explained_rows.append(
            {
                "raw_row_id": int(row_ids[i]) if row_ids is not None else int(i),
                "local_xgb_score": float(scores_arr[i]),
                "base_value_log_odds": base_scalar,
                "explanation_source": EXPLANATION_SOURCE,
                "top_reasons": reasons,
            }
        )

    return {
        "explanation_source": EXPLANATION_SOURCE,
        "disclaimer": EXPLANATION_DISCLAIMER,
        "top_k_features": k,
        "rows": explained_rows,
    }


def explain_top_k_alerts(
    xgb_classifier: Any,
    X_full: np.ndarray,
    feature_names: list[str],
    row_ids: np.ndarray | None = None,
    scores: np.ndarray | None = None,
    top_k_alerts: int = 50,
    top_k_features: int = 5,
) -> dict[str, Any]:
    """Select the top-K highest-scored rows and compute top-5 local XGBoost SHAP reasons."""
    if scores is None:
        scores_arr = np.asarray(xgb_classifier.predict_proba(X_full)[:, 1], dtype=np.float64)
    else:
        scores_arr = np.asarray(scores, dtype=np.float64).reshape(-1)

    k_rows = min(int(top_k_alerts), int(X_full.shape[0]))
    top_row_idx = np.argsort(-scores_arr)[:k_rows]

    sel_row_ids = row_ids[top_row_idx] if row_ids is not None else top_row_idx
    return explain_local_xgboost_rows(
        xgb_classifier=xgb_classifier,
        X_rows=X_full[top_row_idx],
        feature_names=feature_names,
        row_ids=sel_row_ids,
        scores=scores_arr[top_row_idx],
        top_k_features=top_k_features,
    )
