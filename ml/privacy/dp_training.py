"""P2 Record-level DP-SGD training wrapper via Opacus PrivacyEngine (PRD §8.10)."""

from __future__ import annotations

from typing import Any

from opacus import PrivacyEngine
from opacus.utils.batch_memory_manager import BatchMemoryManager
from opacus.validators import ModuleValidator
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from ml.models.global_mlp import get_clean_state_dict


def validate_opacus_compatibility(model: nn.Module) -> None:
    """Fail loudly if model contains Opacus-incompatible layers (e.g., BatchNorm)."""
    errors = ModuleValidator.validate(model, strict=True)
    if errors:
        details = "; ".join(str(e) for e in errors)
        raise ValueError(f"Model is not Opacus-compatible: {details}")


def train_client_dp(
    model: nn.Module,
    dataset: TensorDataset,
    epochs: int,
    batch_size: int,
    lr: float,
    loss_fn: nn.Module,
    noise_multiplier: float = 1.1,
    max_grad_norm: float = 1.0,
    delta: float = 1.0e-5,
    seed: int = 42,
    device: torch.device | str = "cpu",
    max_physical_batch_size: int | None = None,
) -> tuple[dict[str, torch.Tensor], dict[str, Any]]:
    """Train a local GlobalMLP replica under P2 record-level DP-SGD using Opacus.

    - Uses the Poisson-sampled DataLoader returned by PrivacyEngine.make_private().
    - Extracts a clean CPU float32 state dict with Opacus '_module.' prefixes stripped.
    - Tracks exact sample_rate, optimizer_steps, epsilon, delta, and accountant history.
    - Privacy unit: single transaction training record (NOT account-level or entity-level).
    """
    if epochs <= 0:
        raise ValueError(f"epochs must be > 0, got {epochs}")
    if batch_size <= 0:
        raise ValueError(f"batch_size must be > 0, got {batch_size}")
    if len(dataset) == 0:
        raise ValueError("Cannot train DP-SGD on an empty dataset.")
    if noise_multiplier <= 0.0:
        raise ValueError(f"P2 noise_multiplier must be > 0, got {noise_multiplier}")
    if max_grad_norm <= 0.0:
        raise ValueError(f"P2 max_grad_norm must be > 0, got {max_grad_norm}")

    validate_opacus_compatibility(model)

    torch_device = torch.device(device)
    model = model.to(torch_device)
    model.train()

    generator = torch.Generator()
    generator.manual_seed(int(seed))

    raw_loader = DataLoader(
        dataset,
        batch_size=min(int(batch_size), len(dataset)),
        shuffle=True,
        drop_last=False,
        generator=generator,
    )
    optimizer = torch.optim.Adam(model.parameters(), lr=float(lr))

    privacy_engine = PrivacyEngine(accountant="rdp")
    dp_model, dp_optimizer, dp_loader = privacy_engine.make_private(
        module=model,
        optimizer=optimizer,
        data_loader=raw_loader,
        noise_multiplier=float(noise_multiplier),
        max_grad_norm=float(max_grad_norm),
        poisson_sampling=True,
    )

    sample_rate = float(getattr(dp_loader, "sample_rate", min(batch_size, len(dataset)) / len(dataset)))
    total_loss = 0.0
    total_batches = 0
    optimizer_steps = 0

    for _epoch in range(int(epochs)):
        if max_physical_batch_size is not None and max_physical_batch_size > 0:
            with BatchMemoryManager(
                data_loader=dp_loader,
                max_physical_batch_size=int(max_physical_batch_size),
                optimizer=dp_optimizer,
            ) as memory_safe_loader:
                for batch_x, batch_y in memory_safe_loader:
                    if batch_x.shape[0] == 0:
                        continue
                    batch_x = batch_x.to(device=torch_device, dtype=torch.float32)
                    batch_y = batch_y.to(device=torch_device, dtype=torch.float32).view(-1, 1)

                    dp_optimizer.zero_grad()
                    logits = dp_model(batch_x)
                    loss = loss_fn(logits, batch_y)
                    if not torch.isfinite(loss):
                        raise ValueError("Non-finite loss encountered during P2 DP-SGD training.")
                    loss.backward()
                    dp_optimizer.step()

                    total_loss += float(loss.item())
                    total_batches += 1
                    if not getattr(dp_optimizer, "_is_last_step_skipped", False):
                        optimizer_steps += 1
        else:
            for batch_x, batch_y in dp_loader:
                if batch_x.shape[0] == 0:
                    continue
                batch_x = batch_x.to(device=torch_device, dtype=torch.float32)
                batch_y = batch_y.to(device=torch_device, dtype=torch.float32).view(-1, 1)

                dp_optimizer.zero_grad()
                logits = dp_model(batch_x)
                loss = loss_fn(logits, batch_y)
                if not torch.isfinite(loss):
                    raise ValueError("Non-finite loss encountered during P2 DP-SGD training.")
                loss.backward()
                dp_optimizer.step()

                total_loss += float(loss.item())
                total_batches += 1
                optimizer_steps += 1

    if hasattr(privacy_engine.accountant, "get_privacy_spent") and privacy_engine.accountant.history:
        epsilon, best_alpha = privacy_engine.accountant.get_privacy_spent(delta=float(delta))
        epsilon_val = float(epsilon)
        best_alpha_val: float | None = float(best_alpha)
    else:
        epsilon_val = 0.0
        best_alpha_val = None

    clean_weights = get_clean_state_dict(dp_model)
    meta: dict[str, Any] = {
        "privacy_mode": "P2",
        "privacy_unit": "transaction_record",
        "mechanism": "dp_sgd_opacus_poisson_gaussian",
        "accountant": "rdp",
        "dataset_size": int(len(dataset)),
        "epochs": int(epochs),
        "batch_size": int(batch_size),
        "sample_rate": sample_rate,
        "optimizer_steps": int(optimizer_steps),
        "noise_multiplier": float(noise_multiplier),
        "max_grad_norm": float(max_grad_norm),
        "delta": float(delta),
        "epsilon_this_cycle": epsilon_val,
        "best_alpha": best_alpha_val,
        "mean_loss": float(total_loss / total_batches) if total_batches > 0 else 0.0,
        "accountant_history": [list(entry) for entry in privacy_engine.accountant.history],
        "formal_dp_guarantee": True,
        "limitations_note": (
            "Record-level transaction DP protects individual transaction rows, "
            "NOT automatically account-level or entity-level DP."
        ),
    }
    return clean_weights, meta
