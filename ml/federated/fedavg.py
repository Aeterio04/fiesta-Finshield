"""Sample-weighted FedAvg / FedProx aggregator implementing AggregatorStrategy (PRD §7.2-§7.5)."""

from __future__ import annotations

import math
from typing import Any

import torch

from ml.models.global_mlp import (
    compute_state_dict_sha256,
    validate_state_dict_compatible,
)
from ml.privacy.update_clipping import compute_global_l2_norm
from shared.interfaces.aggregator import AggregatorStrategy


def fedavg_aggregate_weights(
    local_weights_list: list[dict[str, torch.Tensor]],
    sample_weights_list: list[float],
) -> dict[str, torch.Tensor]:
    """Reference full-weight FedAvg convenience helper (used for equivalence testing)."""
    if not local_weights_list or len(local_weights_list) != len(sample_weights_list):
        raise ValueError("local_weights_list and sample_weights_list must be non-empty and equal length.")
    total = float(sum(sample_weights_list))
    if not math.isfinite(total) or total <= 0.0:
        raise ValueError(f"Invalid sum of sample weights: {total}")

    ref = validate_state_dict_compatible(local_weights_list[0], local_weights_list[0], check_finite=True)
    agg: dict[str, torch.Tensor] = {k: torch.zeros_like(v, dtype=torch.float64) for k, v in ref.items()}

    for weights, sw in zip(local_weights_list, sample_weights_list):
        if not math.isfinite(sw) or sw <= 0.0:
            raise ValueError(f"Sample weight must be positive and finite, got {sw}")
        alpha = float(sw) / total
        validated = validate_state_dict_compatible(weights, ref, check_finite=True)
        for k in agg:
            agg[k] += alpha * validated[k].to(dtype=torch.float64)

    return {k: v.to(dtype=torch.float32) for k, v in agg.items()}


class FedAvgAggregator(AggregatorStrategy):
    """Delta-space sample-weighted FedAvg aggregator (fail-closed validation)."""

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Aggregate protected client deltas: global_(t+1) = global_t + sum_k(alpha_k * delta_k).

        Each entry in client_updates must contain:
            - "bank_id": str
            - "delta": dict[str, torch.Tensor | np.ndarray]
        Optional validated metadata keys:
            - "feature_schema_version", "model_version", "round_id", "privacy_mode",
              "is_masked_p3", "sample_weight_policy"
        """
        cfg = config or {}
        min_quorum = int(cfg.get("min_clients_quorum", 4))
        expected_schema = cfg.get("expected_feature_schema_version")
        expected_model = cfg.get("expected_model_version")
        expected_round = cfg.get("expected_round_id")
        enforce_clip_norm = cfg.get("enforce_clip_norm")
        clip_tol = float(cfg.get("clip_norm_tol", 1.0e-4))
        allow_p3_masked = bool(cfg.get("allow_p3_masked", False))

        if len(client_updates) < min_quorum:
            raise ValueError(
                f"Insufficient client quorum: got {len(client_updates)}, required >= {min_quorum}"
            )

        global_ref = validate_state_dict_compatible(global_weights, global_weights, check_finite=True)

        seen_clients: set[str] = set()
        validated_updates: list[tuple[str, dict[str, torch.Tensor], float]] = []
        privacy_modes_seen: set[str] = set()
        weight_policies_seen: set[str] = set()

        for entry in client_updates:
            bank_id = entry.get("bank_id")
            if not bank_id or not isinstance(bank_id, str):
                raise ValueError("Each client update must provide a non-empty string 'bank_id'.")
            if bank_id in seen_clients:
                raise ValueError(f"Duplicate update received from client '{bank_id}'.")
            seen_clients.add(bank_id)

            if entry.get("is_masked_p3", False) and not allow_p3_masked:
                raise ValueError(
                    f"Received P3-masked update from '{bank_id}' in unmasked FedAvgAggregator. "
                    "Use Day 2 SecAggSim aggregator instead; never mix masked and unmasked updates."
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
                raise ValueError(f"Missing or invalid 'delta' tensor dict from '{bank_id}'.")
            delta = validate_state_dict_compatible(raw_delta, global_ref, check_finite=True)

            # Enforce L2 clipping bound when explicitly configured and unnoised (P0/P2).
            pmode = entry.get("privacy_mode")
            if pmode is not None:
                privacy_modes_seen.add(str(pmode))
            if entry.get("sample_weight_policy") is not None:
                weight_policies_seen.add(str(entry["sample_weight_policy"]))

            if enforce_clip_norm is not None and pmode != "P1":
                d_norm = compute_global_l2_norm(delta, check_finite=True)
                if d_norm > float(enforce_clip_norm) + clip_tol:
                    raise ValueError(
                        f"Update from '{bank_id}' exceeds clip norm: "
                        f"norm={d_norm:.6f} > {float(enforce_clip_norm):.6f}"
                    )

            if bank_id not in sample_weights:
                raise ValueError(f"Missing sample_weight for participating client '{bank_id}'.")
            sw = float(sample_weights[bank_id])
            if not math.isfinite(sw) or sw <= 0.0:
                raise ValueError(f"Invalid sample_weight for '{bank_id}': {sw}")

            validated_updates.append((bank_id, delta, sw))

        total_weight = sum(sw for _, _, sw in validated_updates)
        if not math.isfinite(total_weight) or total_weight <= 0.0:
            raise ValueError(f"Invalid total sample weight sum: {total_weight}")

        agg_delta_f64: dict[str, torch.Tensor] = {
            k: torch.zeros_like(v, dtype=torch.float64) for k, v in global_ref.items()
        }
        normalized_weights: dict[str, float] = {}
        for bank_id, delta, sw in validated_updates:
            alpha = sw / total_weight
            normalized_weights[bank_id] = float(alpha)
            for key in agg_delta_f64:
                agg_delta_f64[key] += alpha * delta[key].to(dtype=torch.float64)

        agg_delta: dict[str, torch.Tensor] = {
            k: v.to(dtype=torch.float32) for k, v in agg_delta_f64.items()
        }
        new_global: dict[str, torch.Tensor] = {
            k: (global_ref[k] + agg_delta[k]).clone() for k in sorted(global_ref.keys())
        }

        # Verify output finiteness before returning.
        validate_state_dict_compatible(new_global, global_ref, check_finite=True)

        metadata: dict[str, Any] = {
            "aggregation_convention": "delta_space_weighted_fedavg",
            "participant_ids": [bank_id for bank_id, _, _ in validated_updates],
            "num_participants": len(validated_updates),
            "normalized_weights": normalized_weights,
            "sample_weight_policies_seen": sorted(weight_policies_seen),
            "privacy_modes_seen": sorted(privacy_modes_seen),
            "fedprox_mu": float(cfg.get("fedprox_mu", 0.0)),
            "agg_delta_l2_norm": compute_global_l2_norm(agg_delta, check_finite=True),
            "new_global_checksum_sha256": compute_state_dict_sha256(new_global),
            "rejected_updates": 0,
        }
        return new_global, metadata
