"""Federated client MLP replica initialized from approved Global MLP weights (PRD §6.3, §7.1-§7.5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
import yaml

from ml.models.global_mlp import (
    ARCHITECTURE_ID,
    GlobalMLP,
    build_loss_fn,
    get_clean_state_dict,
    load_clean_state_dict,
    load_global_mlp_config,
    validate_state_dict_compatible,
)
from ml.privacy.dp_training import train_client_dp
from ml.privacy.update_clipping import apply_channel_a_protection
from shared.schemas.messages import PrivacyMode, SampleWeightPolicy


def _load_privacy_defaults(privacy_config_path: Path = Path("configs/privacy_modes.yaml")) -> dict[str, Any]:
    if not privacy_config_path.exists():
        return {}
    return yaml.safe_load(privacy_config_path.read_text(encoding="utf-8")) or {}


def compute_effective_sample_weight(
    n_local: int,
    policy: SampleWeightPolicy | str = SampleWeightPolicy.BUCKETED,
    cap_value: int = 250_000,
    bucket_size: int = 50_000,
) -> float:
    """Compute outbound contribution weight per PRD §8.7 sample-count privacy policy.

    Exact local sample count remains private whenever policy != EXACT.
    """
    if n_local <= 0:
        raise ValueError(f"n_local must be positive, got {n_local}")
    if cap_value <= 0 or bucket_size <= 0:
        raise ValueError(f"cap_value and bucket_size must be positive: {cap_value}, {bucket_size}")

    pol = SampleWeightPolicy(policy) if isinstance(policy, str) else policy
    if pol == SampleWeightPolicy.EXACT:
        return float(n_local)
    if pol == SampleWeightPolicy.CAPPED:
        return float(min(n_local, cap_value))
    if pol == SampleWeightPolicy.BUCKETED:
        rounded = int(round(n_local / bucket_size) * bucket_size)
        return float(min(cap_value, max(bucket_size, rounded)))
    if pol == SampleWeightPolicy.SECURE_AGG:
        return 1.0
    raise ValueError(f"Unsupported SampleWeightPolicy: {pol}")


def compute_delta(
    local_weights: dict[str, torch.Tensor],
    global_weights: dict[str, torch.Tensor],
) -> dict[str, torch.Tensor]:
    """Compute client update delta_k = local_weights_k - global_weights_t (PRD §7.2)."""
    local_clean = validate_state_dict_compatible(local_weights, global_weights, check_finite=True)
    global_clean = validate_state_dict_compatible(global_weights, global_weights, check_finite=True)
    return {k: (local_clean[k] - global_clean[k]).clone() for k in sorted(global_clean.keys())}


def _to_feature_and_label_tensors(X: Any, y: Any) -> tuple[torch.Tensor, torch.Tensor]:
    x_t = X if isinstance(X, torch.Tensor) else torch.as_tensor(np.asarray(X), dtype=torch.float32)
    y_t = y if isinstance(y, torch.Tensor) else torch.as_tensor(np.asarray(y), dtype=torch.float32)
    x_t = x_t.detach().to(device="cpu", dtype=torch.float32)
    y_t = y_t.detach().to(device="cpu", dtype=torch.float32).view(-1)
    if x_t.ndim != 2:
        raise ValueError(f"Expected 2D feature tensor (N, D), got shape {tuple(x_t.shape)}")
    if x_t.shape[0] != y_t.shape[0]:
        raise ValueError(f"Row count mismatch between X ({x_t.shape[0]}) and y ({y_t.shape[0]})")
    if x_t.shape[0] == 0:
        raise ValueError("Empty training/validation dataset provided.")
    if not torch.isfinite(x_t).all():
        raise ValueError("Non-finite values detected in feature tensor X.")
    if not torch.isfinite(y_t).all():
        raise ValueError("Non-finite values detected in label tensor y.")
    return x_t, y_t


class FederatedClientMLP:
    """Bank-local federated client replica initialized from the active Global MLP checkpoint.

    Never returns raw transaction rows, labels, feature vectors, or unmasked local sample counts
    (unless SampleWeightPolicy.EXACT is explicitly requested).
    """

    def __init__(
        self,
        bank_id: str,
        input_dim: int,
        feature_schema_version: str = "v1.0.0",
        schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
        privacy_config_path: Path = Path("configs/privacy_modes.yaml"),
        device: torch.device | str = "cpu",
    ) -> None:
        self.bank_id = bank_id
        self.input_dim = int(input_dim)
        self.feature_schema_version = feature_schema_version
        self.device = torch.device(device)

        hp = load_global_mlp_config(schedule_config_path) if schedule_config_path.exists() else {}
        self.hidden_dims = tuple(hp.get("hidden_dims", [128, 64, 32]))
        self.dropout = float(hp.get("dropout", 0.2))
        self.normalization = str(hp.get("normalization", "layernorm"))
        self.default_lr = float(hp.get("learning_rate", 1.0e-3))
        self.default_batch_size = int(hp.get("batch_size", 1024))
        self.pos_weight_mode = str(hp.get("pos_weight_mode", "sqrt_neg_over_pos"))

        self.privacy_cfg = _load_privacy_defaults(privacy_config_path)
        self._active_global_weights: dict[str, torch.Tensor] | None = None
        self._active_model_version: str | None = None

    def _new_model(self) -> GlobalMLP:
        return GlobalMLP(
            input_dim=self.input_dim,
            hidden_dims=self.hidden_dims,
            dropout=self.dropout,
            normalization=self.normalization,
        ).to(self.device)

    def load_global_weights(
        self,
        global_weights: dict[str, Any],
        model_version: str,
        feature_schema_version: str,
    ) -> None:
        """Initialize client replica strictly from the server-broadcast Global MLP checkpoint."""
        if feature_schema_version != self.feature_schema_version:
            raise ValueError(
                f"Feature schema mismatch at {self.bank_id}: "
                f"client={self.feature_schema_version}, broadcast={feature_schema_version}"
            )
        probe = self._new_model()
        load_clean_state_dict(probe, global_weights, check_finite=True)
        self._active_global_weights = get_clean_state_dict(probe)
        self._active_model_version = model_version

    def _train_standard_or_fedprox(
        self,
        model: GlobalMLP,
        global_ref: dict[str, torch.Tensor],
        dataset: TensorDataset,
        epochs: int,
        batch_size: int,
        lr: float,
        loss_fn: nn.Module,
        fedprox_mu: float,
        seed: int,
    ) -> tuple[dict[str, torch.Tensor], float, int]:
        generator = torch.Generator()
        generator.manual_seed(int(seed))
        loader = DataLoader(
            dataset,
            batch_size=min(int(batch_size), len(dataset)),
            shuffle=True,
            drop_last=False,
            generator=generator,
        )
        optimizer = torch.optim.Adam(model.parameters(), lr=float(lr))
        ref_on_device = {k: v.to(device=self.device) for k, v in global_ref.items()}

        model.train()
        total_loss = 0.0
        total_batches = 0
        optimizer_steps = 0

        for _epoch in range(int(epochs)):
            for batch_x, batch_y in loader:
                batch_x = batch_x.to(device=self.device, dtype=torch.float32)
                batch_y = batch_y.to(device=self.device, dtype=torch.float32).view(-1, 1)

                optimizer.zero_grad()
                logits = model(batch_x)
                loss = loss_fn(logits, batch_y)

                if fedprox_mu > 0.0:
                    prox = torch.tensor(0.0, device=self.device, dtype=torch.float32)
                    for name, param in model.named_parameters():
                        prox = prox + torch.sum((param - ref_on_device[name]) ** 2)
                    loss = loss + 0.5 * float(fedprox_mu) * prox

                if not torch.isfinite(loss):
                    raise ValueError(f"Non-finite training loss at {self.bank_id}.")
                loss.backward()
                optimizer.step()

                total_loss += float(loss.item())
                total_batches += 1
                optimizer_steps += 1

        mean_loss = float(total_loss / total_batches) if total_batches > 0 else 0.0
        return get_clean_state_dict(model), mean_loss, optimizer_steps

    def train_local(
        self,
        X_train: Any,
        y_train: Any,
        round_id: str,
        job_id: str,
        privacy_mode: PrivacyMode | str = PrivacyMode.P2,
        local_epochs: int = 2,
        batch_size: int | None = None,
        lr: float | None = None,
        fedprox_mu: float = 0.0,
        clip_norm: float | None = None,
        noise_multiplier: float | None = None,
        delta: float | None = None,
        sample_weight_policy: SampleWeightPolicy | str | None = None,
        seed: int = 42,
        max_physical_batch_size: int | None = None,
    ) -> tuple[dict[str, torch.Tensor], dict[str, Any]]:
        """Train local replica from loaded Global MLP, compute delta_k, and apply Channel A protection."""
        if self._active_global_weights is None or self._active_model_version is None:
            raise RuntimeError(
                f"{self.bank_id} must call load_global_weights() before train_local()."
            )

        mode = PrivacyMode(privacy_mode) if isinstance(privacy_mode, str) else privacy_mode
        if mode == PrivacyMode.P3:
            raise NotImplementedError(
                "P3 pairwise-mask simulation lands in Day 2 (ml/federated/secagg_sim.py)."
            )
        if mode == PrivacyMode.P2 and fedprox_mu > 0.0:
            raise ValueError(
                "FedProx proximal penalty (mu > 0) is not enabled with P2 Opacus DP-SGD on Day 1; "
                "use P0/P1 for FedProx sweeps or set fedprox_mu=0.0."
            )
        if fedprox_mu < 0.0:
            raise ValueError(f"fedprox_mu must be non-negative, got {fedprox_mu}")

        x_t, y_t = _to_feature_and_label_tensors(X_train, y_train)
        if x_t.shape[1] != self.input_dim:
            raise ValueError(
                f"Feature dim mismatch at {self.bank_id}: expected {self.input_dim}, got {x_t.shape[1]}"
            )

        pos_count = int((y_t >= 0.5).sum().item())
        neg_count = int(y_t.shape[0] - pos_count)
        loss_fn = build_loss_fn(
            pos_count=pos_count,
            neg_count=neg_count,
            mode=self.pos_weight_mode,
            device=self.device,
        )

        bs = int(batch_size if batch_size is not None else self.default_batch_size)
        eff_lr = float(lr if lr is not None else self.default_lr)
        clip_cfg = self.privacy_cfg.get("update_clipping", {})
        eff_clip = float(clip_norm if clip_norm is not None else clip_cfg.get("l2_norm_clip", 1.0))

        modes_cfg = self.privacy_cfg.get("modes", {})
        mode_cfg = modes_cfg.get(mode.value, {})
        eff_noise = float(
            noise_multiplier if noise_multiplier is not None else mode_cfg.get("noise_multiplier", 0.0)
        )
        eff_delta = float(delta if delta is not None else mode_cfg.get("delta", 1.0e-5))

        sw_cfg = self.privacy_cfg.get("sample_count_policy", {})
        eff_policy = SampleWeightPolicy(
            sample_weight_policy if sample_weight_policy is not None else sw_cfg.get("default", "bucketed")
        )
        eff_sample_weight = compute_effective_sample_weight(
            n_local=int(x_t.shape[0]),
            policy=eff_policy,
            cap_value=int(sw_cfg.get("cap_value", 250_000)),
            bucket_size=int(sw_cfg.get("bucket_size", 50_000)),
        )

        torch.manual_seed(int(seed))
        model = self._new_model()
        load_clean_state_dict(model, self._active_global_weights, check_finite=True)
        dataset = TensorDataset(x_t, y_t)

        dp_meta: dict[str, Any] = {}
        if mode == PrivacyMode.P2:
            max_grad_norm = float(mode_cfg.get("max_grad_norm", eff_clip))
            local_weights, dp_meta = train_client_dp(
                model=model,
                dataset=dataset,
                epochs=int(local_epochs),
                batch_size=bs,
                lr=eff_lr,
                loss_fn=loss_fn,
                noise_multiplier=eff_noise if eff_noise > 0.0 else 1.1,
                max_grad_norm=max_grad_norm,
                delta=eff_delta,
                seed=int(seed),
                device=self.device,
                max_physical_batch_size=max_physical_batch_size,
            )
            mean_loss = float(dp_meta["mean_loss"])
            opt_steps = int(dp_meta["optimizer_steps"])
        else:
            local_weights, mean_loss, opt_steps = self._train_standard_or_fedprox(
                model=model,
                global_ref=self._active_global_weights,
                dataset=dataset,
                epochs=int(local_epochs),
                batch_size=bs,
                lr=eff_lr,
                loss_fn=loss_fn,
                fedprox_mu=float(fedprox_mu),
                seed=int(seed),
            )

        raw_delta = compute_delta(local_weights, self._active_global_weights)
        noise_gen = torch.Generator(device="cpu").manual_seed(int(seed) + 10_000)
        protected_delta, prot_meta = apply_channel_a_protection(
            raw_delta,
            mode=mode,
            clip_norm=eff_clip,
            noise_multiplier=eff_noise if mode == PrivacyMode.P1 else 0.0,
            generator=noise_gen,
            check_finite=True,
        )

        # Outbound metadata strictly excludes raw rows, labels, features, and exact n_local (unless EXACT).
        metadata: dict[str, Any] = {
            "bank_id": self.bank_id,
            "round_id": round_id,
            "job_id": job_id,
            "model_version": self._active_model_version,
            "architecture_id": ARCHITECTURE_ID,
            "feature_schema_version": self.feature_schema_version,
            "privacy_mode": mode.value,
            "update_clip_norm": eff_clip,
            "effective_sample_weight": eff_sample_weight,
            "sample_weight_policy": eff_policy.value,
            "is_masked_p3": False,
            "fedprox_mu": float(fedprox_mu),
            "local_epochs": int(local_epochs),
            "optimizer_steps": opt_steps,
            "mean_train_loss": mean_loss,
            "client_dp_epsilon": None,
            "record_dp_epsilon": dp_meta.get("epsilon_this_cycle") if mode == PrivacyMode.P2 else None,
            "protection_metadata": prot_meta,
            "accountant_step_metadata": dp_meta if mode == PrivacyMode.P2 else {
                "noise_multiplier": eff_noise if mode == PrivacyMode.P1 else 0.0,
                "sample_rate": 1.0 if mode == PrivacyMode.P1 else None,
                "delta": eff_delta if mode == PrivacyMode.P1 else None,
                "clipping_norm": eff_clip,
                "steps": 1,
            },
        }
        return protected_delta, metadata

    @torch.no_grad()
    def evaluate_local(
        self,
        weights: dict[str, Any],
        X_val: Any,
        y_val: Any,
    ) -> dict[str, float | int | None]:
        """Evaluate candidate global weights locally; return approved aggregate metrics only."""
        x_t, y_t = _to_feature_and_label_tensors(X_val, y_val)
        if x_t.shape[1] != self.input_dim:
            raise ValueError(
                f"Feature dim mismatch at {self.bank_id}: expected {self.input_dim}, got {x_t.shape[1]}"
            )

        model = self._new_model()
        load_clean_state_dict(model, weights, check_finite=True)
        model.eval()

        x_dev = x_t.to(device=self.device)
        y_dev = y_t.to(device=self.device).view(-1, 1)
        logits = model(x_dev)
        bce = float(nn.BCEWithLogitsLoss()(logits, y_dev).item())
        probs = torch.sigmoid(logits).cpu().numpy().reshape(-1)
        y_np = (y_t.numpy() >= 0.5).astype(np.int32)

        pos_count = int(y_np.sum())
        n_samples = int(y_np.shape[0])
        if 0 < pos_count < n_samples:
            pr_auc: float | None = float(average_precision_score(y_np, probs))
            roc_auc: float | None = float(roc_auc_score(y_np, probs))
        else:
            pr_auc = None
            roc_auc = None

        return {
            "sample_count": n_samples,
            "positive_count": pos_count,
            "prevalence": float(pos_count / n_samples),
            "bce_loss": bce,
            "pr_auc": pr_auc,
            "roc_auc": roc_auc,
        }
