"""Independent per-bank Local-only MLP baseline (PRD §6.2 & §6.5, FR-ML-02).

Reuses GlobalMLP architecture (128 -> 64 -> 32 -> 1, LayerNorm, Dropout 0.2) from
ml/models/global_mlp.py for apples-to-apples comparison against FedAvg in Experiment E2.
Does NOT contribute weights to FedAvg.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score
import torch
from torch.utils.data import DataLoader, TensorDataset

from ml.models.global_mlp import (
    ARCHITECTURE_ID,
    GlobalMLP,
    build_global_mlp_from_config,
    build_loss_fn,
    compute_state_dict_sha256,
    get_clean_state_dict,
    load_clean_state_dict,
)
from ml.models.local_xgboost import split_train_for_early_stopping


class LocalOnlyMLPModel:
    """Per-bank independent neural-network baseline (never aggregated via Channel A)."""

    def __init__(
        self,
        bank_id: str,
        input_dim: int,
        feature_names: list[str],
        seed: int = 42,
        lr: float = 1.0e-3,
        batch_size: int = 1024,
        max_epochs: int = 15,
        patience: int = 3,
        schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
        device: torch.device | str = "cpu",
    ) -> None:
        self.bank_id = bank_id
        self.input_dim = int(input_dim)
        self.feature_names = list(feature_names)
        self.seed = int(seed)
        self.lr = float(lr)
        self.batch_size = int(batch_size)
        self.max_epochs = int(max_epochs)
        self.patience = int(patience)
        self.schedule_config_path = schedule_config_path
        self.device = torch.device(device)

        self.model: GlobalMLP | None = None
        self.train_metadata: dict[str, Any] = {}

    def fit(
        self,
        X_train: np.ndarray,
        y_train: np.ndarray,
        train_timestamps: Any | None = None,
        fit_cutoff_utc: str = "2022-09-06T00:00:00Z",
    ) -> dict[str, Any]:
        """Train local-only MLP strictly on train window with chronological internal early stopping."""
        if X_train.ndim != 2 or X_train.shape[1] != self.input_dim:
            raise ValueError(f"Expected X_train shape (N, {self.input_dim}), got {X_train.shape}")

        y_arr = np.asarray(y_train, dtype=np.float32).reshape(-1)
        if y_arr.shape[0] != X_train.shape[0]:
            raise ValueError("Row count mismatch between X_train and y_train.")

        fit_mask, mon_mask, split_policy = split_train_for_early_stopping(
            train_timestamps=train_timestamps,
            y_train=y_arr.astype(np.int32),
            fit_cutoff_utc=fit_cutoff_utc,
        )

        X_fit = torch.as_tensor(X_train[fit_mask], dtype=torch.float32)
        y_fit = torch.as_tensor(y_arr[fit_mask], dtype=torch.float32)
        X_mon = torch.as_tensor(X_train[mon_mask], dtype=torch.float32)
        y_mon_np = (y_arr[mon_mask] >= 0.5).astype(np.int32)

        pos_fit = int((y_fit >= 0.5).sum().item())
        neg_fit = int(y_fit.shape[0] - pos_fit)

        torch.manual_seed(self.seed)
        np.random.seed(self.seed)

        self.model = build_global_mlp_from_config(
            input_dim=self.input_dim,
            schedule_config_path=self.schedule_config_path,
        ).to(self.device)
        loss_fn = build_loss_fn(
            pos_count=pos_fit,
            neg_count=neg_fit,
            mode="sqrt_neg_over_pos",
            device=self.device,
        )
        optimizer = torch.optim.Adam(self.model.parameters(), lr=self.lr)

        gen = torch.Generator().manual_seed(self.seed)
        loader = DataLoader(
            TensorDataset(X_fit, y_fit),
            batch_size=min(self.batch_size, int(X_fit.shape[0])),
            shuffle=True,
            drop_last=False,
            generator=gen,
        )

        best_pr_auc = -1.0
        best_epoch = 0
        best_weights = get_clean_state_dict(self.model)
        epochs_without_improve = 0
        history: list[dict[str, float | int]] = []

        for epoch in range(1, self.max_epochs + 1):
            self.model.train()
            total_loss = 0.0
            n_batches = 0
            for bx, by in loader:
                bx = bx.to(device=self.device, dtype=torch.float32)
                by = by.to(device=self.device, dtype=torch.float32).view(-1, 1)
                optimizer.zero_grad()
                logits = self.model(bx)
                loss = loss_fn(logits, by)
                if not torch.isfinite(loss):
                    raise ValueError(f"Non-finite loss in LocalOnlyMLPModel for {self.bank_id}.")
                loss.backward()
                optimizer.step()
                total_loss += float(loss.item())
                n_batches += 1

            mon_probs = self.predict_proba(X_mon.numpy())
            if 0 < int(y_mon_np.sum()) < int(y_mon_np.shape[0]):
                mon_pr_auc = float(average_precision_score(y_mon_np, mon_probs))
            else:
                mon_pr_auc = 0.0

            mean_loss = float(total_loss / max(n_batches, 1))
            history.append({"epoch": epoch, "train_loss": mean_loss, "internal_val_pr_auc": mon_pr_auc})

            if mon_pr_auc > best_pr_auc + 1.0e-4:
                best_pr_auc = mon_pr_auc
                best_epoch = epoch
                best_weights = get_clean_state_dict(self.model)
                epochs_without_improve = 0
            else:
                epochs_without_improve += 1
                if epochs_without_improve >= self.patience:
                    break

        load_clean_state_dict(self.model, best_weights, check_finite=True)

        self.train_metadata = {
            "bank_id": self.bank_id,
            "model_role": "local_only_mlp_baseline",
            "contributes_to_fedavg": False,
            "architecture_id": ARCHITECTURE_ID,
            "input_dim": self.input_dim,
            "seed": self.seed,
            "early_stopping_policy": split_policy,
            "fit_rows": int(X_fit.shape[0]),
            "fit_positives": pos_fit,
            "monitor_rows": int(X_mon.shape[0]),
            "monitor_positives": int(y_mon_np.sum()),
            "best_epoch": best_epoch,
            "epochs_run": len(history),
            "best_internal_pr_auc": best_pr_auc,
            "state_dict_sha256": compute_state_dict_sha256(best_weights),
            "history": history,
        }
        return self.train_metadata

    @torch.no_grad()
    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """Return sigmoid probabilities of shape (N,) in eval mode."""
        if self.model is None:
            raise RuntimeError("LocalOnlyMLPModel must be fit or loaded before calling predict_proba().")
        if X.ndim != 2 or X.shape[1] != self.input_dim:
            raise ValueError(f"Expected X shape (N, {self.input_dim}), got {X.shape}")

        was_training = self.model.training
        self.model.eval()
        try:
            n = X.shape[0]
            probs = np.empty(n, dtype=np.float64)
            bs = max(4096, self.batch_size)
            for start in range(0, n, bs):
                end = min(start + bs, n)
                bx = torch.as_tensor(X[start:end], dtype=torch.float32, device=self.device)
                probs[start:end] = torch.sigmoid(self.model(bx)).cpu().numpy().reshape(-1)
            return probs
        finally:
            if was_training:
                self.model.train()

    def save(self, checkpoint_path: Path) -> None:
        """Save Local-only MLP checkpoint and metadata."""
        if self.model is None:
            raise RuntimeError("Cannot save unfitted LocalOnlyMLPModel.")
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "state_dict": get_clean_state_dict(self.model),
            "feature_names": self.feature_names,
            "metadata": self.train_metadata,
        }
        torch.save(payload, checkpoint_path)

    @classmethod
    def load(
        cls,
        checkpoint_path: Path,
        schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
        device: torch.device | str = "cpu",
    ) -> "LocalOnlyMLPModel":
        """Load persisted Local-only MLP checkpoint."""
        payload = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
        meta = payload["metadata"]
        obj = cls(
            bank_id=str(meta["bank_id"]),
            input_dim=int(meta["input_dim"]),
            feature_names=list(payload["feature_names"]),
            seed=int(meta["seed"]),
            schedule_config_path=schedule_config_path,
            device=device,
        )
        obj.model = build_global_mlp_from_config(
            input_dim=obj.input_dim,
            schedule_config_path=schedule_config_path,
        ).to(obj.device)
        load_clean_state_dict(obj.model, payload["state_dict"], check_finite=True)
        obj.train_metadata = meta
        return obj
