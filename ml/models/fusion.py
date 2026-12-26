"""Per-bank Graph XGBoost (`s_graph`) + Logistic Regression fusion stacker (PRD §10).

Fusion pipeline (per bank, strictly local):
  1. `s_local`: calibrated probability from Local XGBoost
  2. `s_global`: calibrated probability from the active Global MLP
  3. `s_graph`: calibrated probability from a dedicated XGBoost model trained on graph
     features (local graph + approved cross-bank M6 hint features)
  4. Approved cross-bank features (`CROSS_BANK_FEATURE_COLUMNS`)
  5. `LocalFusionStacker`: Logistic Regression head fit strictly on validation (7–8 Sep)
     with out-of-fold CV diagnostics and frozen validation-only operating thresholds.
  6. `compute_ring_score`: normalized 0–100 ring severity score.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.model_selection import StratifiedKFold

from ml.features.cross_bank_features import CROSS_BANK_FEATURE_COLUMNS
from ml.models.calibration import (
    ALLOWED_CALIBRATION_SPLITS,
    apply_calibrator,
    fit_calibrator,
    select_operating_thresholds,
)

FUSION_BASE_SCORE_COLUMNS: list[str] = ["s_local", "s_global", "s_graph"]
FUSION_INPUT_COLUMNS: list[str] = FUSION_BASE_SCORE_COLUMNS + list(CROSS_BANK_FEATURE_COLUMNS)


class GraphXGBoostModel:
    """Dedicated XGBoost classifier converting graph features into calibrated `s_graph`."""

    def __init__(
        self,
        bank_id: str,
        feature_names: list[str],
        seed: int = 42,
        n_estimators: int = 200,
        max_depth: int = 4,
        learning_rate: float = 0.05,
        subsample: float = 0.85,
        colsample_bytree: float = 0.85,
        early_stopping_rounds: int = 20,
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

        self.model: xgb.XGBClassifier | None = None
        self.calibrator: dict[str, Any] | None = None
        self.is_constant_fallback: bool = False
        self.train_metadata: dict[str, Any] = {}

    def fit(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        X_val: np.ndarray | None = None,
        y_val: np.ndarray | None = None,
        val_split_name: str = "val",
    ) -> dict[str, Any]:
        """Fit graph XGBoost on train graph features and calibrate strictly on val."""
        X_tr = np.asarray(X_train, dtype=np.float32)
        y_tr = np.asarray(y_train, dtype=np.int32).reshape(-1)
        if X_tr.ndim != 2 or X_tr.shape[1] != len(self.feature_names):
            raise ValueError(
                f"Expected X_train shape (N, {len(self.feature_names)}), got {X_tr.shape}"
            )
        if X_tr.shape[0] != y_tr.shape[0]:
            raise ValueError("Row count mismatch between X_train and y_train.")

        pos = int((y_tr == 1).sum())
        neg = int((y_tr == 0).sum())
        has_signal = bool(np.any(np.abs(X_tr) > 0.0))

        if pos == 0 or neg == 0 or not has_signal:
            self.is_constant_fallback = True
            self.model = None
            self.calibrator = None
            self.train_metadata = {
                "bank_id": self.bank_id,
                "model_role": "graph_xgboost_s_graph",
                "feature_names": self.feature_names,
                "is_constant_fallback": True,
                "reason": "no_graph_signal_or_single_class",
                "train_rows": int(X_tr.shape[0]),
                "train_positives": pos,
            }
            return self.train_metadata

        # Deterministic chronological 85/15 split inside train for early stopping.
        n = int(X_tr.shape[0])
        split_idx = max(1, min(n - 1, int(n * 0.85)))
        X_fit, y_fit = X_tr[:split_idx], y_tr[:split_idx]
        X_mon, y_mon = X_tr[split_idx:], y_tr[split_idx:]
        use_eval_set = (
            X_mon.shape[0] > 0
            and int((y_mon == 1).sum()) > 0
            and int((y_mon == 0).sum()) > 0
            and int((y_fit == 1).sum()) > 0
            and int((y_fit == 0).sum()) > 0
        )
        if not use_eval_set:
            X_fit, y_fit = X_tr, y_tr

        scale_pos_weight = float(int((y_fit == 0).sum()) / max(int((y_fit == 1).sum()), 1))
        xgb_kwargs: dict[str, Any] = {
            "n_estimators": self.n_estimators,
            "max_depth": self.max_depth,
            "learning_rate": self.learning_rate,
            "subsample": self.subsample,
            "colsample_bytree": self.colsample_bytree,
            "scale_pos_weight": scale_pos_weight,
            "eval_metric": "aucpr",
            "tree_method": "hist",
            "random_state": self.seed,
            "n_jobs": -1,
        }
        if use_eval_set:
            xgb_kwargs["early_stopping_rounds"] = self.early_stopping_rounds

        clf = xgb.XGBClassifier(**xgb_kwargs)
        if use_eval_set:
            clf.fit(X_fit, y_fit, eval_set=[(X_mon, y_mon)], verbose=False)
        else:
            clf.fit(X_fit, y_fit, verbose=False)

        self.model = clf
        self.is_constant_fallback = False

        if X_val is not None and y_val is not None:
            if val_split_name.lower() not in ALLOWED_CALIBRATION_SPLITS:
                raise ValueError(
                    f"GraphXGBoostModel calibration must use validation split; got {val_split_name!r}."
                )
            y_v = np.asarray(y_val, dtype=np.int32).reshape(-1)
            raw_val = self.predict_raw_proba(X_val)
            if int((y_v == 1).sum()) > 0 and int((y_v == 0).sum()) > 0:
                self.calibrator = fit_calibrator(
                    raw_probs=raw_val,
                    y_true=y_v,
                    fit_split_name=val_split_name,
                    method="auto",
                    seed=self.seed,
                )

        self.train_metadata = {
            "bank_id": self.bank_id,
            "model_role": "graph_xgboost_s_graph",
            "feature_names": self.feature_names,
            "num_features": len(self.feature_names),
            "is_constant_fallback": False,
            "seed": self.seed,
            "train_rows": int(X_tr.shape[0]),
            "train_positives": pos,
            "scale_pos_weight": scale_pos_weight,
            "used_internal_early_stopping": use_eval_set,
            "calibrated_on_val": self.calibrator is not None,
        }
        return self.train_metadata

    def predict_raw_proba(self, X: np.ndarray) -> np.ndarray:
        """Return uncalibrated positive-class graph probability `s_graph_raw`."""
        X_arr = np.asarray(X, dtype=np.float32)
        if X_arr.ndim != 2 or X_arr.shape[1] != len(self.feature_names):
            raise ValueError(f"Expected X shape (N, {len(self.feature_names)}), got {X_arr.shape}")
        if self.is_constant_fallback or self.model is None:
            return np.zeros(X_arr.shape[0], dtype=np.float64)
        return np.asarray(self.model.predict_proba(X_arr)[:, 1], dtype=np.float64)

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Return calibrated `s_graph` probability (falls back to raw if uncalibrated)."""
        raw = self.predict_raw_proba(X)
        if self.calibrator is None:
            return raw
        return np.asarray(apply_calibrator(self.calibrator, raw), dtype=np.float64)

    def save(self, model_path: Path, metadata_path: Path | None = None) -> None:
        model_path.parent.mkdir(parents=True, exist_ok=True)
        meta_file = metadata_path or model_path.with_suffix(".meta.json")
        payload = {
            **self.train_metadata,
            "calibrator": self.calibrator,
        }
        if not self.is_constant_fallback and self.model is not None:
            self.model.save_model(str(model_path))
        meta_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, model_path: Path, metadata_path: Path | None = None) -> "GraphXGBoostModel":
        meta_file = metadata_path or model_path.with_suffix(".meta.json")
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        obj = cls(
            bank_id=str(meta["bank_id"]),
            feature_names=list(meta["feature_names"]),
            seed=int(meta.get("seed", 42)),
        )
        obj.is_constant_fallback = bool(meta.get("is_constant_fallback", False))
        obj.calibrator = meta.get("calibrator")
        obj.train_metadata = {k: v for k, v in meta.items() if k != "calibrator"}
        if not obj.is_constant_fallback and model_path.exists():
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
        return obj


def build_fusion_matrix(
    s_local: np.ndarray,
    s_global: np.ndarray,
    s_graph: np.ndarray,
    cross_bank_features: np.ndarray,
) -> np.ndarray:
    """Assemble ordered fusion matrix `[s_local, s_global, s_graph, *CROSS_BANK_FEATURE_COLUMNS]`."""
    sl = np.asarray(s_local, dtype=np.float64).reshape(-1, 1)
    sg = np.asarray(s_global, dtype=np.float64).reshape(-1, 1)
    gr = np.asarray(s_graph, dtype=np.float64).reshape(-1, 1)
    cb = np.asarray(cross_bank_features, dtype=np.float64)
    if cb.ndim != 2 or cb.shape[1] != len(CROSS_BANK_FEATURE_COLUMNS):
        raise ValueError(
            f"Expected cross_bank_features shape (N, {len(CROSS_BANK_FEATURE_COLUMNS)}), got {cb.shape}"
        )
    if not (sl.shape[0] == sg.shape[0] == gr.shape[0] == cb.shape[0]):
        raise ValueError("Row count mismatch across s_local, s_global, s_graph, and cross_bank_features.")
    X = np.hstack([sl, sg, gr, cb])
    if not np.all(np.isfinite(X)):
        raise ValueError("Fusion input matrix contains NaN or Inf values.")
    return X


class LocalFusionStacker:
    """Per-bank Logistic Regression stacking head over `[s_local, s_global, s_graph, cross_bank]`.

    Strictly enforces validation-only training and threshold selection so the test split
    remains untouched until final E8 evaluation.
    """

    def __init__(
        self,
        bank_id: str,
        feature_names: list[str] | None = None,
        c_reg: float = 1.0,
        seed: int = 42,
    ) -> None:
        self.bank_id = bank_id
        self.feature_names = list(feature_names or FUSION_INPUT_COLUMNS)
        self.c_reg = float(c_reg)
        self.seed = int(seed)

        self.scaler_mean: np.ndarray | None = None
        self.scaler_std: np.ndarray | None = None
        self.coef: np.ndarray | None = None
        self.intercept: float = 0.0
        self.thresholds: dict[str, dict[str, float]] = {}
        self.metadata: dict[str, Any] = {}

    def _standardize(self, X: np.ndarray) -> np.ndarray:
        assert self.scaler_mean is not None and self.scaler_std is not None
        return (X - self.scaler_mean) / self.scaler_std

    def _fit_lr_params(self, X_scaled: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float]:
        lr = LogisticRegression(
            C=self.c_reg,
            solver="lbfgs",
            max_iter=1000,
            random_state=self.seed,
        )
        lr.fit(X_scaled, y)
        return np.asarray(lr.coef_[0], dtype=np.float64), float(lr.intercept_[0])

    @staticmethod
    def _sigmoid(z: np.ndarray) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-np.clip(z, -40.0, 40.0)))

    def fit(
        self,
        X_val: np.ndarray,
        y_val: np.ndarray,
        fit_split_name: str = "val",
        fpr_targets: tuple[float, ...] = (0.005, 0.01, 0.05),
    ) -> dict[str, Any]:
        """Fit LR stacker strictly on validation data using OOF CV diagnostics + threshold freeze."""
        if fit_split_name.lower() not in ALLOWED_CALIBRATION_SPLITS:
            raise ValueError(
                f"LocalFusionStacker MUST be fit strictly on validation data; "
                f"got fit_split_name={fit_split_name!r}."
            )

        X = np.asarray(X_val, dtype=np.float64)
        y = np.asarray(y_val, dtype=np.int32).reshape(-1)
        if X.ndim != 2 or X.shape[1] != len(self.feature_names):
            raise ValueError(f"Expected X_val shape (N, {len(self.feature_names)}), got {X.shape}")
        if X.shape[0] != y.shape[0]:
            raise ValueError("Row count mismatch between X_val and y_val.")
        if int((y == 1).sum()) == 0 or int((y == 0).sum()) == 0:
            raise ValueError("Validation split for fusion stacker must contain both classes.")

        # OOF validation probabilities to prevent optimistic threshold selection.
        n_pos = int((y == 1).sum())
        n_neg = int((y == 0).sum())
        n_splits = min(5, n_pos, n_neg)
        oof_probs = np.zeros(y.shape[0], dtype=np.float64)

        if n_splits >= 2:
            skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=self.seed)
            for tr_idx, va_idx in skf.split(X, y):
                mu = X[tr_idx].mean(axis=0)
                sd = X[tr_idx].std(axis=0)
                sd = np.where(sd < 1.0e-8, 1.0, sd)
                c, b = self._fit_lr_params((X[tr_idx] - mu) / sd, y[tr_idx])
                oof_probs[va_idx] = self._sigmoid(((X[va_idx] - mu) / sd) @ c + b)
        else:
            mu = X.mean(axis=0)
            sd = np.where(X.std(axis=0) < 1.0e-8, 1.0, X.std(axis=0))
            c, b = self._fit_lr_params((X - mu) / sd, y)
            oof_probs = self._sigmoid(((X - mu) / sd) @ c + b)

        # Refit final LR stacker on full validation split.
        self.scaler_mean = X.mean(axis=0)
        raw_std = X.std(axis=0)
        self.scaler_std = np.where(raw_std < 1.0e-8, 1.0, raw_std)
        X_scaled = self._standardize(X)
        self.coef, self.intercept = self._fit_lr_params(X_scaled, y)

        # Freeze operating thresholds strictly on OOF validation predictions.
        self.thresholds = select_operating_thresholds(
            y_true=y,
            cal_probs=oof_probs,
            fit_split_name=fit_split_name,
            fpr_targets=fpr_targets,
        )

        self.metadata = {
            "bank_id": self.bank_id,
            "model_role": "local_fusion_lr_stacker",
            "fit_split": fit_split_name,
            "c_reg": self.c_reg,
            "seed": self.seed,
            "oof_folds": int(n_splits),
            "val_rows": int(y.shape[0]),
            "val_positives": n_pos,
            "val_oof_pr_auc": float(average_precision_score(y, oof_probs)),
            "val_oof_brier_score": float(brier_score_loss(y, oof_probs)),
            "feature_names": self.feature_names,
            "coefficients": {name: float(w) for name, w in zip(self.feature_names, self.coef)},
            "intercept": float(self.intercept),
            "thresholds": self.thresholds,
        }
        return self.metadata

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Return fused risk probabilities of shape (N,) in [0.0, 1.0]."""
        if self.coef is None or self.scaler_mean is None or self.scaler_std is None:
            raise RuntimeError("LocalFusionStacker must be fit or loaded before predict_proba().")
        X_arr = np.asarray(X, dtype=np.float64)
        if X_arr.ndim != 2 or X_arr.shape[1] != len(self.feature_names):
            raise ValueError(f"Expected X shape (N, {len(self.feature_names)}), got {X_arr.shape}")
        logits = self._standardize(X_arr) @ self.coef + self.intercept
        return self._sigmoid(logits)

    def to_dict(self) -> dict[str, Any]:
        if self.coef is None or self.scaler_mean is None or self.scaler_std is None:
            raise RuntimeError("Cannot serialize unfitted LocalFusionStacker.")
        return {
            "bank_id": self.bank_id,
            "feature_names": self.feature_names,
            "c_reg": self.c_reg,
            "seed": self.seed,
            "scaler_mean": [float(v) for v in self.scaler_mean],
            "scaler_std": [float(v) for v in self.scaler_std],
            "coef": [float(v) for v in self.coef],
            "intercept": float(self.intercept),
            "thresholds": self.thresholds,
            "metadata": self.metadata,
        }

    def save(self, path: Path) -> None:
        """Persist LR fusion stacker purely as JSON (no pickle dependency)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "LocalFusionStacker":
        payload = json.loads(path.read_text(encoding="utf-8"))
        obj = cls(
            bank_id=str(payload["bank_id"]),
            feature_names=list(payload["feature_names"]),
            c_reg=float(payload["c_reg"]),
            seed=int(payload["seed"]),
        )
        obj.scaler_mean = np.asarray(payload["scaler_mean"], dtype=np.float64)
        obj.scaler_std = np.asarray(payload["scaler_std"], dtype=np.float64)
        obj.coef = np.asarray(payload["coef"], dtype=np.float64)
        obj.intercept = float(payload["intercept"])
        obj.thresholds = dict(payload.get("thresholds", {}))
        obj.metadata = dict(payload.get("metadata", {}))
        return obj


def compute_ring_score(
    fused_score: np.ndarray | float,
    s_graph: np.ndarray | float,
    seen_at_n_banks: np.ndarray | float,
    component_size: np.ndarray | float,
    in_known_ring: np.ndarray | float,
) -> np.ndarray:
    """Compute normalized 0–100 ring severity score (PRD §10.4)."""
    fs = np.clip(np.asarray(fused_score, dtype=np.float64), 0.0, 1.0)
    sg = np.clip(np.asarray(s_graph, dtype=np.float64), 0.0, 1.0)
    banks_norm = np.clip(np.asarray(seen_at_n_banks, dtype=np.float64) / 4.0, 0.0, 1.0)
    comp_norm = np.clip(np.log1p(np.maximum(np.asarray(component_size, dtype=np.float64), 0.0)) / np.log1p(50.0), 0.0, 1.0)
    ring_flag = np.clip(np.asarray(in_known_ring, dtype=np.float64), 0.0, 1.0)

    raw = 0.35 * fs + 0.30 * sg + 0.15 * banks_norm + 0.10 * comp_norm + 0.10 * ring_flag
    return np.round(np.clip(raw * 100.0, 0.0, 100.0), 2)
