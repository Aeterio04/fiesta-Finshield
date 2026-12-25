"""P3 pairwise-mask secure aggregation simulation (PRD §8.10, §8.15, FR-PRIV-03).

PROTOTYPE SIMULATION ONLY:
  - Omits production key agreement and dropout recovery.
  - Aborts cleanly if any expected client drops out (never emits a partial aggregate).
  - Disables per-client trust scoring because the server view is aggregate-only.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
import torch

from ml.models.global_mlp import (
    compute_state_dict_sha256,
    validate_state_dict_compatible,
)
from ml.privacy.update_clipping import compute_global_l2_norm
from shared.interfaces.aggregator import AggregatorStrategy


def _pair_seed(round_seed: int, client_a: str, client_b: str) -> int:
    raw = f"{int(round_seed)}|{client_a}|{client_b}".encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return int.from_bytes(digest[:8], byteorder="little", signed=False) % (2**31 - 1)


def generate_pairwise_masks(
    bank_id: str,
    round_clients: list[str],
    reference_weights: dict[str, torch.Tensor],
    round_seed: int,
    mask_scale: float = 1.0,
) -> dict[str, torch.Tensor]:
    """Generate deterministic antisymmetric float64 pairwise mask sum for one client.

    For every unordered pair (i, j) with i < j, client i adds +mask_ij and client j adds -mask_ij,
    so sum_{k in round_clients} total_mask_k == 0 identically.
    """
    ordered = sorted(round_clients)
    if bank_id not in ordered:
        raise ValueError(f"bank_id '{bank_id}' not present in round_clients={ordered}")
    if len(set(ordered)) != len(ordered):
        raise ValueError(f"Duplicate client IDs in round_clients={ordered}")

    sorted_keys = sorted(reference_weights.keys())
    total_mask: dict[str, torch.Tensor] = {
        k: torch.zeros(reference_weights[k].shape, dtype=torch.float64) for k in sorted_keys
    }

    for other in ordered:
        if other == bank_id:
            continue
        if bank_id < other:
            sign = 1.0
            seed = _pair_seed(round_seed, bank_id, other)
        else:
            sign = -1.0
            seed = _pair_seed(round_seed, other, bank_id)

        rng = np.random.default_rng(seed)
        for k in sorted_keys:
            shape = tuple(reference_weights[k].shape)
            draw = rng.normal(loc=0.0, scale=float(mask_scale), size=shape)
            total_mask[k] += sign * torch.from_numpy(draw)

    return total_mask


def mask_client_delta(
    bank_id: str,
    delta: dict[str, torch.Tensor],
    normalized_weight: float,
    round_clients: list[str],
    round_seed: int,
    mask_scale: float = 1.0,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a P3-masked update envelope dict whose weighted sum cancels pairwise masks."""
    if not math.isfinite(normalized_weight) or normalized_weight <= 0.0:
        raise ValueError(f"normalized_weight must be positive and finite, got {normalized_weight}")

    ref = validate_state_dict_compatible(delta, delta, check_finite=True)
    masks = generate_pairwise_masks(
        bank_id=bank_id,
        round_clients=round_clients,
        reference_weights=ref,
        round_seed=round_seed,
        mask_scale=mask_scale,
    )
    masked_delta = {
        k: (ref[k].to(dtype=torch.float64) * float(normalized_weight) + masks[k])
        for k in sorted(ref.keys())
    }
    entry: dict[str, Any] = {
        "bank_id": bank_id,
        "delta": masked_delta,
        "privacy_mode": "P3",
        "is_masked_p3": True,
    }
    if extra_metadata:
        entry.update(extra_metadata)
    return entry


def verify_masked_sum_invariant(
    unmasked_sum: dict[str, torch.Tensor],
    masked_sum: dict[str, torch.Tensor],
    atol: float = 1.0e-5,
    rtol: float = 1.0e-4,
) -> tuple[bool, float]:
    """Verify masked_sum == unmasked_sum within configured tolerance (PRD §8.10)."""
    ref = validate_state_dict_compatible(unmasked_sum, unmasked_sum, check_finite=True)
    got = validate_state_dict_compatible(masked_sum, ref, check_finite=True)

    max_abs_diff = 0.0
    all_ok = True
    for k in sorted(ref.keys()):
        diff = float((got[k].to(torch.float64) - ref[k].to(torch.float64)).abs().max().item())
        if diff > max_abs_diff:
            max_abs_diff = diff
        if not torch.allclose(got[k], ref[k], atol=atol, rtol=rtol):
            all_ok = False
    return all_ok, max_abs_diff


class SecAggSimAggregator(AggregatorStrategy):
    """Aggregate-only P3 pairwise-mask simulation aggregator (no per-client trust scoring)."""

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Sum all pre-weighted, pairwise-masked updates; abort cleanly on any dropout."""
        del sample_weights  # Weights are already folded into each client's masked delta.
        cfg = config or {}
        expected_clients = list(cfg.get("expected_clients", ["bank_A", "bank_B", "bank_C", "bank_D"]))
        expected_schema = cfg.get("expected_feature_schema_version")
        expected_model = cfg.get("expected_model_version")
        expected_round = cfg.get("expected_round_id")

        global_ref = validate_state_dict_compatible(global_weights, global_weights, check_finite=True)
        sorted_keys = sorted(global_ref.keys())

        received_ids: list[str] = []
        seen: set[str] = set()
        agg_sum_f64: dict[str, torch.Tensor] = {
            k: torch.zeros_like(global_ref[k], dtype=torch.float64) for k in sorted_keys
        }

        for entry in client_updates:
            bank_id = entry.get("bank_id")
            if not bank_id or not isinstance(bank_id, str):
                raise ValueError("Each P3 update must provide a non-empty string 'bank_id'.")
            if bank_id in seen:
                raise ValueError(f"Duplicate P3 update from '{bank_id}'.")
            if not entry.get("is_masked_p3", False):
                raise ValueError(
                    f"SecAggSimAggregator requires pre-masked updates (is_masked_p3=True); got unmasked from '{bank_id}'."
                )
            if expected_schema is not None and entry.get("feature_schema_version") != expected_schema:
                raise ValueError(
                    f"Feature schema mismatch from '{bank_id}': "
                    f"expected={expected_schema}, got={entry.get('feature_schema_version')}"
                )
            if expected_model is not None and entry.get("model_version") != expected_model:
                raise ValueError(
                    f"Model version mismatch from '{bank_id}': "
                    f"expected={expected_model}, got={entry.get('model_version')}"
                )
            if expected_round is not None and entry.get("round_id") != expected_round:
                raise ValueError(
                    f"Round ID mismatch from '{bank_id}': "
                    f"expected={expected_round}, got={entry.get('round_id')}"
                )

            raw_delta = entry.get("delta")
            if not isinstance(raw_delta, dict):
                raise ValueError(f"Missing masked delta tensor dict from '{bank_id}'.")

            seen.add(bank_id)
            received_ids.append(bank_id)
            # Keep float64 accumulation until after pairwise masks cancel!
            for k in sorted_keys:
                if k not in raw_delta:
                    raise ValueError(f"Missing key '{k}' in P3 update from '{bank_id}'.")
                t = raw_delta[k].detach().to(device="cpu", dtype=torch.float64)
                if t.shape != global_ref[k].shape:
                    raise ValueError(f"Shape mismatch for '{k}' from '{bank_id}'.")
                if not torch.isfinite(t).all():
                    raise ValueError(f"Non-finite masked value for '{k}' from '{bank_id}'.")
                agg_sum_f64[k] += t

        # Strict all-clients-present invariant: abort on dropout (no partial aggregate).
        if set(received_ids) != set(expected_clients):
            missing = sorted(set(expected_clients) - set(received_ids))
            extra = sorted(set(received_ids) - set(expected_clients))
            raise ValueError(
                f"P3 dropout or unexpected client detected (missing={missing}, extra={extra}); "
                "prototype simulation omits dropout recovery and aborts cleanly."
            )

        agg_delta = {k: v.to(dtype=torch.float32) for k, v in agg_sum_f64.items()}
        new_global = {k: (global_ref[k] + agg_delta[k]).clone() for k in sorted_keys}
        validate_state_dict_compatible(new_global, global_ref, check_finite=True)

        metadata: dict[str, Any] = {
            "aggregation_convention": "delta_space_p3_pairwise_mask_sim",
            "participant_ids": sorted(received_ids),
            "num_participants": len(received_ids),
            "server_view": "aggregate_only_simulation",
            "trust_scoring_disabled": True,
            "dropout_recovery_implemented": False,
            "formal_production_secagg": False,
            "agg_delta_l2_norm": compute_global_l2_norm(agg_delta, check_finite=True),
            "new_global_checksum_sha256": compute_state_dict_sha256(new_global),
            "limitations_note": (
                "Prototype pairwise-mask simulation only; omits key agreement and malicious dropout recovery. "
                "Per-client trust scoring is disabled."
            ),
        }
        return new_global, metadata
