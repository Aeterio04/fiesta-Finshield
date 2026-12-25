"""Trust-aware aggregation over clipped client deltas (PRD §7.6, §8.9, configs/privacy_modes.yaml).

Uses two independent signals on clipped deltas:
  1. Relative coordinate-wise median / MAD distance z-score
  2. Cosine similarity to coordinate-wise median delta

NOTE: With N=4 clients, median/MAD statistics are fragile and can penalize honest
non-IID clients. Always log honest_false_penalty_rate in experiments.
Incompatible with P3 secure-aggregation mode (raises ValueError on masked updates).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import torch
import yaml

from ml.models.global_mlp import (
    compute_state_dict_sha256,
    validate_state_dict_compatible,
)
from ml.privacy.update_clipping import compute_global_l2_norm
from shared.interfaces.aggregator import AggregatorStrategy


def _load_trust_defaults(privacy_config_path: Path = Path("configs/privacy_modes.yaml")) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "mad_z_threshold": 2.5,
        "cosine_similarity_threshold": 0.3,
        "dual_trigger_required": True,
        "log_honest_false_penalty_rate": True,
    }
    if privacy_config_path.exists():
        cfg = yaml.safe_load(privacy_config_path.read_text(encoding="utf-8")) or {}
        t_cfg = cfg.get("trust_aware_aggregation", {})
        if isinstance(t_cfg, dict):
            defaults.update(t_cfg)
    return defaults


def _flatten_delta(delta: dict[str, torch.Tensor], keys: list[str]) -> np.ndarray:
    return np.concatenate(
        [delta[k].detach().to(device="cpu", dtype=torch.float64).numpy().reshape(-1) for k in keys]
    )


class TrustAwareAggregator(AggregatorStrategy):
    """Experimental dual-trigger median/MAD + cosine trust-weighted FedAvg aggregator."""

    def __init__(self, privacy_config_path: Path = Path("configs/privacy_modes.yaml")) -> None:
        self.defaults = _load_trust_defaults(privacy_config_path)

    def aggregate(
        self,
        global_weights: dict[str, Any],
        client_updates: list[dict[str, Any]],
        sample_weights: dict[str, float],
        config: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Aggregate clipped client deltas weighted by trust_score * sample_weight."""
        cfg = config or {}
        min_quorum = int(cfg.get("min_clients_quorum", 4))
        expected_schema = cfg.get("expected_feature_schema_version")
        expected_model = cfg.get("expected_model_version")
        expected_round = cfg.get("expected_round_id")
        mad_z_threshold = float(cfg.get("mad_z_threshold", self.defaults["mad_z_threshold"]))
        cos_threshold = float(
            cfg.get("cosine_similarity_threshold", self.defaults["cosine_similarity_threshold"])
        )
        dual_trigger = bool(cfg.get("dual_trigger_required", self.defaults["dual_trigger_required"]))
        flagged_trust_score = float(cfg.get("flagged_trust_score", 0.0))
        known_honest = cfg.get("known_honest_clients")

        if len(client_updates) < min_quorum:
            raise ValueError(
                f"Insufficient client quorum: got {len(client_updates)}, required >= {min_quorum}"
            )

        global_ref = validate_state_dict_compatible(global_weights, global_weights, check_finite=True)
        sorted_keys = sorted(global_ref.keys())

        seen_clients: set[str] = set()
        validated: list[tuple[str, dict[str, torch.Tensor], float]] = []
        privacy_modes_seen: set[str] = set()

        for entry in client_updates:
            bank_id = entry.get("bank_id")
            if not bank_id or not isinstance(bank_id, str):
                raise ValueError("Each client update must provide a non-empty string 'bank_id'.")
            if bank_id in seen_clients:
                raise ValueError(f"Duplicate update received from client '{bank_id}'.")
            seen_clients.add(bank_id)

            pmode = entry.get("privacy_mode")
            if entry.get("is_masked_p3", False) or str(pmode) == "P3":
                raise ValueError(
                    f"TrustAwareAggregator cannot score P3-masked update from '{bank_id}'. "
                    "Per-client trust scoring is disabled under aggregate-only SecAgg (PRD §8.10)."
                )
            if pmode is not None:
                privacy_modes_seen.add(str(pmode))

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

            if bank_id not in sample_weights:
                raise ValueError(f"Missing sample_weight for participating client '{bank_id}'.")
            sw = float(sample_weights[bank_id])
            if not math.isfinite(sw) or sw <= 0.0:
                raise ValueError(f"Invalid sample_weight for '{bank_id}': {sw}")

            validated.append((bank_id, delta, sw))

        # Flatten clipped deltas and compute coordinate-wise median reference.
        matrix = np.stack([_flatten_delta(d, sorted_keys) for _, d, _ in validated], axis=0)
        median_vec = np.median(matrix, axis=0)
        median_norm = float(np.linalg.norm(median_vec))

        dists = np.linalg.norm(matrix - median_vec[None, :], axis=1)
        med_dist = float(np.median(dists))
        mad_dist = float(np.median(np.abs(dists - med_dist)))

        diagnostics: dict[str, dict[str, Any]] = {}
        raw_trust_scores: list[float] = []
        flagged_clients: list[str] = []

        for idx, (bank_id, _, sw) in enumerate(validated):
            vec = matrix[idx]
            vec_norm = float(np.linalg.norm(vec))
            dist_k = float(dists[idx])

            if mad_dist < 1.0e-12:
                # All distances identical (or degenerate 0 MAD): avoid division by zero.
                mad_z = 0.0 if abs(dist_k - med_dist) < 1.0e-12 else float("inf")
            else:
                mad_z = float(0.6745 * (dist_k - med_dist) / mad_dist)

            if vec_norm < 1.0e-12 or median_norm < 1.0e-12:
                cos_sim = 1.0 if (vec_norm < 1.0e-12 and median_norm < 1.0e-12) else 0.0
            else:
                cos_sim = float(np.dot(vec, median_vec) / (vec_norm * median_norm))

            mad_flag = bool(mad_z > mad_z_threshold)
            cos_flag = bool(cos_sim < cos_threshold)
            is_flagged = bool(mad_flag and cos_flag) if dual_trigger else bool(mad_flag or cos_flag)
            trust_score = float(flagged_trust_score if is_flagged else 1.0)
            if is_flagged:
                flagged_clients.append(bank_id)

            raw_trust_scores.append(trust_score)
            diagnostics[bank_id] = {
                "delta_l2_norm": vec_norm,
                "dist_to_median": dist_k,
                "mad_z": mad_z if math.isfinite(mad_z) else None,
                "cosine_sim_to_median": cos_sim,
                "mad_flag": mad_flag,
                "cos_flag": cos_flag,
                "is_flagged": is_flagged,
                "trust_score": trust_score,
                "input_sample_weight": sw,
            }

        eff_weights = [ts * sw for ts, (_, _, sw) in zip(raw_trust_scores, validated)]
        total_eff = sum(eff_weights)
        all_flagged_fallback = False
        if total_eff <= 0.0 or not math.isfinite(total_eff):
            # Safe fallback prevents divide-by-zero when all clients are flagged simultaneously.
            all_flagged_fallback = True
            eff_weights = [sw for _, _, sw in validated]
            total_eff = sum(eff_weights)

        agg_delta_f64: dict[str, torch.Tensor] = {
            k: torch.zeros_like(global_ref[k], dtype=torch.float64) for k in sorted_keys
        }
        normalized_weights: dict[str, float] = {}
        for (bank_id, delta, _), ew in zip(validated, eff_weights):
            alpha = float(ew / total_eff)
            normalized_weights[bank_id] = alpha
            diagnostics[bank_id]["effective_weight"] = alpha
            for k in sorted_keys:
                agg_delta_f64[k] += alpha * delta[k].to(dtype=torch.float64)

        agg_delta = {k: v.to(dtype=torch.float32) for k, v in agg_delta_f64.items()}
        new_global = {k: (global_ref[k] + agg_delta[k]).clone() for k in sorted_keys}
        validate_state_dict_compatible(new_global, global_ref, check_finite=True)

        honest_false_penalty_rate: float | None = None
        if known_honest is not None:
            honest_set = set(known_honest)
            if honest_set:
                fp_count = len(set(flagged_clients) & honest_set)
                honest_false_penalty_rate = float(fp_count / len(honest_set))

        metadata: dict[str, Any] = {
            "aggregation_convention": "delta_space_trust_weighted_fedavg",
            "participant_ids": [bank_id for bank_id, _, _ in validated],
            "num_participants": len(validated),
            "normalized_weights": normalized_weights,
            "flagged_clients": sorted(flagged_clients),
            "all_flagged_fallback": all_flagged_fallback,
            "dual_trigger_required": dual_trigger,
            "mad_z_threshold": mad_z_threshold,
            "cosine_similarity_threshold": cos_threshold,
            "median_dist": med_dist,
            "mad_dist": mad_dist,
            "honest_false_penalty_rate": honest_false_penalty_rate,
            "client_diagnostics": diagnostics,
            "privacy_modes_seen": sorted(privacy_modes_seen),
            "agg_delta_l2_norm": compute_global_l2_norm(agg_delta, check_finite=True),
            "new_global_checksum_sha256": compute_state_dict_sha256(new_global),
            "robustness_note": (
                "With N=4 clients, median/MAD statistics are fragile and can penalize honest "
                "non-IID clients; this is an experimental robustness mechanism, not general Byzantine resilience."
            ),
        }
        return new_global, metadata
