"""Shared Global MLP architecture and state-dict integrity helpers (PRD §6.4-§6.5).

Uses LayerNorm (never BatchNorm) for non-IID FedAvg and Opacus DP-SGD compatibility.
Outputs raw logits; apply torch.sigmoid() only via predict_proba() for scoring.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import torch
from torch import nn
import yaml

ARCHITECTURE_ID = "finshield_mlp_128_64_32_ln_v1"
OPACUS_MODULE_PREFIX = "_module."


def compute_shared_core_dim(feature_schema_path: Path = Path("configs/feature_schema_v1.yaml")) -> int:
    """Compute scalar feature count defined under shared_core in configs/feature_schema_v1.yaml.

    Note: One-hot encoding of categorical IDs on Day 2 may increase the runtime tensor width.
    Always pass the actual runtime input_dim explicitly when instantiating GlobalMLP.
    """
    cfg = yaml.safe_load(feature_schema_path.read_text(encoding="utf-8"))
    shared = cfg["shared_core"]
    tx_count = len(shared.get("transaction_features", []))
    rw = shared.get("rolling_window_specs", {})
    rolling_count = (
        len(rw.get("windows", []))
        * len(rw.get("sides", []))
        * len(rw.get("metrics_per_side_window", []))
    )
    flow_count = len(rw.get("flow_features", []))
    return tx_count + rolling_count + flow_count


def load_global_mlp_config(schedule_config_path: Path = Path("configs/mlops_schedule.yaml")) -> dict[str, Any]:
    """Load frozen Global MLP hyperparameters from configs/mlops_schedule.yaml."""
    cfg = yaml.safe_load(schedule_config_path.read_text(encoding="utf-8"))
    return dict(cfg["inner_fedavg"]["global_mlp"])


class GlobalMLP(nn.Module):
    """Shared cross-silo AML MLP: input -> 128 -> 64 -> 32 -> 1 logit (LayerNorm, ReLU, Dropout)."""

    def __init__(
        self,
        input_dim: int,
        hidden_dims: tuple[int, ...] | list[int] = (128, 64, 32),
        dropout: float = 0.2,
        normalization: str = "layernorm",
    ) -> None:
        super().__init__()
        if input_dim <= 0:
            raise ValueError(f"input_dim must be positive, got {input_dim}")
        norm_mode = normalization.lower()
        if norm_mode not in ("layernorm", "none"):
            raise ValueError(
                f"Unsupported normalization '{normalization}'. "
                "Use 'layernorm' or 'none' (BatchNorm is disallowed for non-IID FedAvg & Opacus DP-SGD)."
            )
        if not (0.0 <= dropout < 1.0):
            raise ValueError(f"dropout must be in [0, 1), got {dropout}")

        self.input_dim = int(input_dim)
        self.hidden_dims = tuple(int(h) for h in hidden_dims)
        self.dropout = float(dropout)
        self.normalization = norm_mode
        self.architecture_id = ARCHITECTURE_ID

        layers: list[nn.Module] = []
        in_features = self.input_dim
        for width in self.hidden_dims:
            layers.append(nn.Linear(in_features, width))
            if self.normalization == "layernorm":
                layers.append(nn.LayerNorm(width))
            layers.append(nn.ReLU())
            if self.dropout > 0.0:
                layers.append(nn.Dropout(p=self.dropout))
            in_features = width

        layers.append(nn.Linear(in_features, 1))
        self.network = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Return raw logits of shape (batch_size, 1)."""
        return self.network(x)

    @torch.no_grad()
    def predict_proba(self, x: torch.Tensor) -> torch.Tensor:
        """Return sigmoid probabilities of shape (batch_size, 1) in eval mode."""
        was_training = self.training
        self.eval()
        try:
            logits = self.forward(x)
            return torch.sigmoid(logits)
        finally:
            if was_training:
                self.train()


def build_global_mlp_from_config(
    input_dim: int,
    schedule_config_path: Path = Path("configs/mlops_schedule.yaml"),
) -> GlobalMLP:
    """Instantiate GlobalMLP using frozen defaults from configs/mlops_schedule.yaml."""
    hp = load_global_mlp_config(schedule_config_path)
    return GlobalMLP(
        input_dim=input_dim,
        hidden_dims=tuple(hp.get("hidden_dims", [128, 64, 32])),
        dropout=float(hp.get("dropout", 0.2)),
        normalization=str(hp.get("normalization", "layernorm")),
    )


def build_loss_fn(
    pos_count: int,
    neg_count: int,
    mode: str = "sqrt_neg_over_pos",
    max_pos_weight: float | None = None,
    device: torch.device | str = "cpu",
) -> nn.BCEWithLogitsLoss:
    """Build BCEWithLogitsLoss with validated positive-class weighting (PRD §6.5)."""
    if pos_count < 0 or neg_count < 0:
        raise ValueError(f"Counts must be non-negative: pos_count={pos_count}, neg_count={neg_count}")
    if mode == "sqrt_neg_over_pos":
        weight = float(np.sqrt(max(neg_count, 1) / max(pos_count, 1)))
    elif mode == "neg_over_pos":
        weight = float(max(neg_count, 1) / max(pos_count, 1))
    elif mode == "unweighted":
        weight = 1.0
    else:
        raise ValueError(f"Unsupported pos_weight mode: {mode}")

    if max_pos_weight is not None:
        weight = min(weight, float(max_pos_weight))

    if not np.isfinite(weight) or weight <= 0.0:
        raise ValueError(f"Computed invalid pos_weight={weight}")

    return nn.BCEWithLogitsLoss(pos_weight=torch.tensor([weight], dtype=torch.float32, device=device))


def _to_float32_tensor(value: Any, key: str) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        tensor = value.detach().to(device="cpu", dtype=torch.float32).clone()
    elif isinstance(value, np.ndarray):
        if not np.issubdtype(value.dtype, np.number):
            raise TypeError(f"Non-numeric ndarray for parameter '{key}': dtype={value.dtype}")
        tensor = torch.from_numpy(np.array(value, dtype=np.float32, copy=True))
    else:
        raise TypeError(f"Unsupported tensor type for parameter '{key}': {type(value)}")
    return tensor


def strip_opacus_prefix(state_dict: dict[str, Any]) -> dict[str, Any]:
    """Strip Opacus GradSampleModule '_module.' prefix from state_dict keys if present."""
    cleaned: dict[str, Any] = {}
    for key, val in state_dict.items():
        new_key = key[len(OPACUS_MODULE_PREFIX) :] if key.startswith(OPACUS_MODULE_PREFIX) else key
        if new_key in cleaned:
            raise ValueError(f"Duplicate key '{new_key}' after stripping Opacus prefix.")
        cleaned[new_key] = val
    return cleaned


def get_clean_state_dict(model: nn.Module) -> dict[str, torch.Tensor]:
    """Extract detached CPU float32 state dict, automatically unwrapping Opacus GradSampleModule."""
    base_module = getattr(model, "_module", model)
    raw = strip_opacus_prefix(base_module.state_dict())
    return {k: _to_float32_tensor(v, k) for k, v in raw.items()}


def validate_state_dict_compatible(
    weights: dict[str, Any],
    reference_weights: dict[str, torch.Tensor],
    check_finite: bool = True,
) -> dict[str, torch.Tensor]:
    """Validate exact key parity, shapes, floating dtypes, and finiteness against reference weights."""
    weights_clean = strip_opacus_prefix(weights)
    ref_keys = set(reference_weights.keys())
    got_keys = set(weights_clean.keys())
    if got_keys != ref_keys:
        missing = sorted(ref_keys - got_keys)
        extra = sorted(got_keys - ref_keys)
        raise ValueError(f"State dict key mismatch: missing={missing}, extra={extra}")

    converted: dict[str, torch.Tensor] = {}
    for key in sorted(ref_keys):
        tensor = _to_float32_tensor(weights_clean[key], key)
        ref_t = reference_weights[key]
        if tensor.shape != ref_t.shape:
            raise ValueError(
                f"Shape mismatch for parameter '{key}': expected={tuple(ref_t.shape)}, got={tuple(tensor.shape)}"
            )
        if check_finite and not torch.isfinite(tensor).all():
            raise ValueError(f"Non-finite values (NaN/Inf) detected in parameter '{key}'.")
        converted[key] = tensor
    return converted


def load_clean_state_dict(model: nn.Module, weights: dict[str, Any], check_finite: bool = True) -> None:
    """Validate and strictly load weights into GlobalMLP (or Opacus-wrapped model)."""
    base_module = getattr(model, "_module", model)
    ref = get_clean_state_dict(base_module)
    validated = validate_state_dict_compatible(weights, ref, check_finite=check_finite)
    device = next(base_module.parameters()).device
    base_module.load_state_dict({k: v.to(device=device) for k, v in validated.items()}, strict=True)


def compute_state_dict_sha256(weights: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 digest over sorted parameter names, shapes, dtypes, and bytes."""
    cleaned = strip_opacus_prefix(weights)
    digest = hashlib.sha256()
    for key in sorted(cleaned.keys()):
        tensor = _to_float32_tensor(cleaned[key], key)
        arr = np.ascontiguousarray(tensor.numpy(), dtype="<f4")  # canonical little-endian float32
        digest.update(key.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(tuple(arr.shape)).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(arr.dtype).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(arr.tobytes())
        digest.update(b"\x01")
    return digest.hexdigest()
