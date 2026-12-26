"""Per-bank Local XGBoost classifier (PRD §6.1, FR-ML-01).

Trains strictly locally on one institution's data; never aggregated via FedAvg.
Uses chronological training-period early stopping (Days 1-5 fit / Day 6 monitor)
so formal validation (7-8 Sep) remains pure for calibration & threshold selection.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import xgboost as xgb


def split_train_for_early_stopping(
    train_timestamps: pl.Series | None,
    y_train: np.ndarray,
    fit_cutoff_utc: str = "2022-09-06T00:00:00Z",
) -> tuple[np.ndarray, np.ndarray, str]:
    """Build chronological fit vs internal-monitor masks inside the train split only.

    Falls back to a deterministic last-15% chronological tail slice if Day 6 has no positives
    (e.g., on compact synthetic unit-test fixtures).
    """
    n = int(y_train.shape[0])
    if n < 10:
        raise ValueError(f"Need at least 10 rows for early stopping split, got {n}.")

    if train_timestamps is not None:
        cutoff = dt.datetime.fromisoformat(fit_cutoff_utc.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
        fit_mask = (train_timestamps < cutoff).to_numpy()
        mon_mask = ~fit_mask
        if (
            fit_mask.sum() > 0
            and mon_mask.sum() > 0
            and y_train[fit_mask].sum() > 0
            and y_train[mon_mask].sum() > 0
        ):
            return fit_mask, mon_mask, "chronological_day6_internal_val"

    # Deterministic chronological 85% / 15% fallback (assumes train rows are time-sorted).
    split_idx = max(1, min(n - 1, int(n * 0.85)))
    fit_mask = np.zeros(n, dtype=bool)
    fit_mask[:split_idx] = True
    mon_mask = ~fit_mask
    return fit_mask, mon_mask, "chronological_tail_15pct_fallback"


class LocalXGBoostModel:
    """Wrapper around per-bank XGBoost hist classifier with honest metadata and JSON persistence."""

    def __init__(
        self,
        bank_id: str,
        feature_names: list[str],
        seed: int = 42,
        n_estimators: int = 400,
        max_depth: int = 6,
        learning_rate: float = 0.05,
        subsample: float = 0.8,
        colsample_bytree: float = 0.8,
        early_stopping_rounds: int = 30,
        feature_set_name: str = "shared_core_plus_local_graph",
    ) -> None:
        self.bank_id = bank_id
        self.feature_names = list(feature_names)
        self.seed = int(seed)
        self.n_estimators = int(n_estimators)
        self.max_depth = int(max_depth)
        self.learning_rate = float(learning_rate)
        self.subsample = float(subsample)
        self.colsample_bytree = float(colsample_bytree)
        self.early_stopping_rounds = int(early_stopping_rounds)
        self.feature_set_name = feature_set_name

        self.model: xgb.XGBClassifier | None = None
        self.train_metadata: dict[str, Any] = {}

    def fit(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        train_timestamps: pl.Series | None = None,
        fit_cutoff_utc: str = "2022-09-06T00:00:00Z",
    ) -> dict[str, Any]:
        """Fit XGBoost strictly inside the training window with internal chronological early stopping."""
        if X_train.ndim != 2 or X_train.shape[1] != len(self.feature_names):
            raise ValueError(
                f"Expected X_train shape (N, {len(self.feature_names)}), got {X_train.shape}"
            )
        y_arr = np.asarray(y_train, dtype=np.int32).reshape(-1)
        if y_arr.shape[0] != X_train.shape[0]:
            raise ValueError("Row count mismatch between X_train and y_train.")

        fit_mask, mon_mask, split_policy = split_train_for_early_stopping(
            train_timestamps=train_timestamps,
            y_train=y_arr,
            fit_cutoff_utc=fit_cutoff_utc,
        )
        X_fit, y_fit = X_train[fit_mask], y_arr[fit_mask]
        X_mon, y_mon = X_train[mon_mask], y_arr[mon_mask]

        pos_fit = int((y_fit == 1).sum())
        neg_fit = int((y_fit == 0).sum())
        scale_pos_weight = float(neg_fit / max(pos_fit, 1))

        self.model = xgb.XGBClassifier(
            n_estimators=self.n_estimators,
            max_depth=self.max_depth,
            learning_rate=self.learning_rate,
            subsample=self.subsample,
            colsample_bytree=self.colsample_bytree,
            scale_pos_weight=scale_pos_weight,
            eval_metric="aucpr",
            tree_method="hist",
            early_stopping_rounds=self.early_stopping_rounds,
            random_state=self.seed,
            n_jobs=-1,
        )
        self.model.fit(
            X_fit,
            y_fit,
            eval_set=[(X_mon, y_mon)],
            verbose=False,
        )

        best_iter = int(getattr(self.model, "best_iteration", self.n_estimators - 1))
        best_score = float(getattr(self.model, "best_score", 0.0))

        self.train_metadata = {
            "bank_id": self.bank_id,
            "model_role": "local_xgboost",
            "contributes_to_fedavg": False,
            "feature_set_name": self.feature_set_name,
            "num_features": len(self.feature_names),
            "feature_names": self.feature_names,
            "seed": self.seed,
            "early_stopping_policy": split_policy,
            "fit_rows": int(X_fit.shape[0]),
            "fit_positives": pos_fit,
            "monitor_rows": int(X_mon.shape[0]),
            "monitor_positives": int((y_mon == 1).sum()),
            "scale_pos_weight": scale_pos_weight,
            "best_iteration": best_iter,
            "best_internal_aucpr": best_score,
        }
        return self.train_metadata

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Return positive-class probability predictions of shape (N,)."""
        if self.model is None:
            raise RuntimeError("LocalXGBoostModel must be fit or loaded before calling predict_proba().")
        if X.ndim != 2 or X.shape[1] != len(self.feature_names):
            raise ValueError(f"Expected X shape (N, {len(self.feature_names)}), got {X.shape}")
        probs = self.model.predict_proba(X)[:, 1]
        return np.asarray(probs, dtype=np.float64)

    def save(self, model_path: Path, metadata_path: Path | None = None) -> None:
        """Persist native XGBoost JSON model and metadata JSON."""
        if self.model is None:
            raise RuntimeError("Cannot save unfitted LocalXGBoostModel.")
        model_path.parent.mkdir(parents=True, exist_ok=True)
        self.model.save_model(str(model_path))
        meta_file = metadata_path or model_path.with_suffix(".meta.json")
        meta_file.write_text(json.dumps(self.train_metadata, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, model_path: Path, metadata_path: Path | None = None) -> "LocalXGBoostModel":
        """Load persisted XGBoost JSON model and metadata."""
        meta_file = metadata_path or model_path.with_suffix(".meta.json")
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        obj = cls(
            bank_id=str(meta["bank_id"]),
            feature_names=list(meta["feature_names"]),
            seed=int(meta["seed"]),
            feature_set_name=str(meta.get("feature_set_name", "shared_core_plus_local_graph")),
        )
        clf = xgb.XGBClassifier()
        try:
            clf.load_model(str(model_path))
        except AttributeError:
            # Compatibility workaround for xgboost==2.1.3 + scikit-learn==1.6.1
            # where XGBClassifier.load_model triggers missing __sklearn_tags__.
            booster = xgb.Booster()
            booster.load_model(str(model_path))
            clf._Booster = booster
            clf.n_classes_ = 2
        obj.model = clf
        obj.train_metadata = meta
        return obj
