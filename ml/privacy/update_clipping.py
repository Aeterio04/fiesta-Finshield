"""L2 update clipping and P0/P1/P2 Channel A protection primitives (PRD §8.9-§8.10)."""

from __future__ import annotations

from typing import Any

import torch

from ml.models.global_mlp import strip_opacus_prefix
from shared.schemas.messages import PrivacyMode


def compute_global_l2_norm(delta: dict[str, torch.Tensor], check_finite: bool = True) -> float:
    """Compute single flattened L2 norm across all parameter tensors in a client delta."""
    cleaned = strip_opacus_prefix(delta)
    if not cleaned:
        raise ValueError("Cannot compute L2 norm of an empty delta dict.")

    sq_sum = 0.0
    for key in sorted(cleaned.keys()):
        t = cleaned[key].detach().to(device="cpu", dtype=torch.float64)
        if check_finite and not torch.isfinite(t).all():
            raise ValueError(f"Non-finite values (NaN/Inf) detected in delta parameter '{key}'.")
        sq_sum += float((t * t).sum().item())
    return float(sq_sum ** 0.5)


def clip_update_l2(
    delta: dict[str, torch.Tensor],
    max_norm: float = 1.0,
    check_finite: bool = True,
) -> tuple[dict[str, torch.Tensor], dict[str, float]]:
    """Clip flattened client update delta uniformly so ||delta||_2 <= max_norm."""
    if max_norm <= 0.0:
        raise ValueError(f"max_norm must be strictly positive, got {max_norm}")

    cleaned = strip_opacus_prefix(delta)
    norm_before = compute_global_l2_norm(cleaned, check_finite=check_finite)
    if norm_before > max_norm:
        clip_factor = float(max_norm / (norm_before + 1e-12))
        was_clipped = True
    else:
        clip_factor = 1.0
        was_clipped = False

    clipped: dict[str, torch.Tensor] = {}
    for key in sorted(cleaned.keys()):
        t = cleaned[key].detach().to(device="cpu", dtype=torch.float32)
        clipped[key] = (t * clip_factor).clone()

    norm_after = compute_global_l2_norm(clipped, check_finite=check_finite)
    return clipped, {
        "norm_before": norm_before,
        "norm_after": norm_after,
        "clip_factor": clip_factor,
        "was_clipped": float(1.0 if was_clipped else 0.0),
        "max_norm": float(max_norm),
    }


def add_gaussian_noise_p1(
    clipped_delta: dict[str, torch.Tensor],
    clip_norm: float,
    noise_multiplier: float,
    generator: torch.Generator | None = None,
) -> tuple[dict[str, torch.Tensor], dict[str, float]]:
    """Add i.i.d. Gaussian noise N(0, (noise_multiplier * clip_norm)^2) for P1 client-level DP."""
    if clip_norm <= 0.0:
        raise ValueError(f"clip_norm must be positive, got {clip_norm}")
    if noise_multiplier < 0.0:
        raise ValueError(f"noise_multiplier must be non-negative, got {noise_multiplier}")

    cleaned = strip_opacus_prefix(clipped_delta)
    sigma = float(noise_multiplier * clip_norm)
    norm_after_clip = compute_global_l2_norm(cleaned, check_finite=True)

    noised: dict[str, torch.Tensor] = {}
    for key in sorted(cleaned.keys()):
        t = cleaned[key].detach().to(device="cpu", dtype=torch.float32)
        if sigma > 0.0:
            noise = torch.randn(t.shape, dtype=torch.float32, device="cpu", generator=generator) * sigma
            noised[key] = (t + noise).clone()
        else:
            noised[key] = t.clone()

    norm_after_noise = compute_global_l2_norm(noised, check_finite=True)
    return noised, {
        "sigma": sigma,
        "noise_multiplier": float(noise_multiplier),
        "norm_after_clip": norm_after_clip,
        "norm_after_noise": norm_after_noise,
    }


def apply_channel_a_protection(
    delta: dict[str, torch.Tensor],
    mode: PrivacyMode | str,
    clip_norm: float = 1.0,
    noise_multiplier: float = 0.0,
    generator: torch.Generator | None = None,
    check_finite: bool = True,
) -> tuple[dict[str, torch.Tensor], dict[str, Any]]:
    """Apply Channel A outbound delta protection matching P0-P3 contract (PRD §8.9-§8.10).

    - P0: Finite check + L2 clip bound only (NO noise; NEVER describe P0 as privacy-preserving).
    - P1: L2 clip + client-level Gaussian noise (no subsampling amplification for 4/4 sync).
    - P2: L2 clip + finite check (record-level DP-SGD already ran inside Opacus training).
    - P3: Raises NotImplementedError (pairwise-mask simulation implemented in Day 2 secagg_sim.py).
    """
    privacy_mode = PrivacyMode(mode) if isinstance(mode, str) else mode

    if privacy_mode == PrivacyMode.P3:
        raise NotImplementedError(
            "P3 pairwise-mask secure-aggregation simulation is scheduled for Day 2 "
            "(ml/federated/secagg_sim.py). Do not silently skip masking."
        )

    clipped, clip_meta = clip_update_l2(delta, max_norm=clip_norm, check_finite=check_finite)

    if privacy_mode == PrivacyMode.P0:
        return clipped, {
            "privacy_mode": privacy_mode.value,
            "privacy_unit": "none",
            "formal_dp_guarantee": False,
            "noise_added": False,
            "update_clip_norm": float(clip_norm),
            "delta_l2_norm_before_clip": clip_meta["norm_before"],
            "delta_l2_norm_after_clip": clip_meta["norm_after"],
            "delta_l2_norm_final": clip_meta["norm_after"],
            "was_clipped": bool(clip_meta["was_clipped"]),
            "limitations_note": "P0 baseline has NO formal DP guarantee. Never describe P0 as privacy-preserving.",
        }

    if privacy_mode == PrivacyMode.P1:
        noised, noise_meta = add_gaussian_noise_p1(
            clipped,
            clip_norm=clip_norm,
            noise_multiplier=noise_multiplier,
            generator=generator,
        )
        return noised, {
            "privacy_mode": privacy_mode.value,
            "privacy_unit": "participating_client",
            "formal_dp_guarantee": noise_multiplier > 0.0,
            "noise_added": noise_multiplier > 0.0,
            "noise_multiplier": float(noise_multiplier),
            "noise_sigma": noise_meta["sigma"],
            "update_clip_norm": float(clip_norm),
            "delta_l2_norm_before_clip": clip_meta["norm_before"],
            "delta_l2_norm_after_clip": clip_meta["norm_after"],
            "delta_l2_norm_final": noise_meta["norm_after_noise"],
            "was_clipped": bool(clip_meta["was_clipped"]),
            "subsampling_amplification_allowed": False,
            "limitations_note": (
                "P1 client-level DP with 4 synchronous clients yields weak epsilon guarantees "
                "and cannot claim subsampling amplification."
            ),
        }

    # P2: Record-level DP-SGD already applied via Opacus during local training.
    return clipped, {
        "privacy_mode": privacy_mode.value,
        "privacy_unit": "transaction_record",
        "formal_dp_guarantee": True,
        "noise_added": False,  # Noise already added to per-sample clipped gradients in Opacus.
        "update_clip_norm": float(clip_norm),
        "delta_l2_norm_before_clip": clip_meta["norm_before"],
        "delta_l2_norm_after_clip": clip_meta["norm_after"],
        "delta_l2_norm_final": clip_meta["norm_after"],
        "was_clipped": bool(clip_meta["was_clipped"]),
        "limitations_note": (
            "P2 record-level DP-SGD protects individual transaction records, "
            "NOT automatically account-level or entity-level."
        ),
    }
