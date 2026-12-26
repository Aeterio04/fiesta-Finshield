"""Feature, velocity, payment-format, score drift & participation monitoring (PRD 11.8)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping, Optional, Sequence

import yaml

# Untuned defaults; tune only on train/validation data.
UNTUNED_DEFAULT_MONITORING_CONFIG: dict[str, Any] = {
    "_comment": "untuned defaults - tune only on train/validation data",
    "drift_psi_warning_threshold": 0.10,
    "drift_psi_retrain_threshold": 0.20,
    "max_client_rejection_rate": 0.10,
    "never_bypass_promotion_gates": True,
    "psi_bins": 10,
}


def load_monitoring_config(config_path: Path | str = "configs/mlops_schedule.yaml") -> dict[str, Any]:
    """Load monitoring thresholds from mlops_schedule.yaml merged over untuned defaults."""
    cfg = dict(UNTUNED_DEFAULT_MONITORING_CONFIG)
    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    if isinstance(raw, Mapping) and isinstance(raw.get("monitoring"), Mapping):
        cfg.update(raw["monitoring"])
    return cfg


def compute_psi_numeric(
    baseline: Sequence[float],
    current: Sequence[float],
    bins: int = 10,
    eps: float = 1e-6,
) -> float:
    """Compute Population Stability Index (PSI) for numeric feature/velocity/score arrays."""
    if not baseline or not current:
        raise ValueError("Both baseline and current distributions must be non-empty")
    lo = min(min(baseline), min(current))
    hi = max(max(baseline), max(current))
    if math.isclose(lo, hi):
        return 0.0
    step = (hi - lo) / bins
    edges = [lo + i * step for i in range(bins + 1)]

    def _hist(vals: Sequence[float]) -> list[float]:
        counts = [0] * bins
        for v in vals:
            idx = int((v - lo) / step)
            if idx >= bins:
                idx = bins - 1
            elif idx < 0:
                idx = 0
            counts[idx] += 1
        n = float(len(vals))
        return [max(eps, c / n) for c in counts]

    p = _hist(baseline)
    q = _hist(current)
    return float(sum((q_i - p_i) * math.log(q_i / p_i) for p_i, q_i in zip(p, q)))


def compute_psi_categorical(
    baseline_counts: Mapping[str, int],
    current_counts: Mapping[str, int],
    eps: float = 1e-6,
) -> float:
    """Compute categorical PSI across payment formats or discrete buckets."""
    total_b = sum(baseline_counts.values())
    total_c = sum(current_counts.values())
    if total_b <= 0 or total_c <= 0:
        raise ValueError("Categorical counts must sum to positive totals")
    cats = set(baseline_counts) | set(current_counts)
    psi = 0.0
    for cat in cats:
        p = max(eps, baseline_counts.get(cat, 0) / float(total_b))
        q = max(eps, current_counts.get(cat, 0) / float(total_c))
        psi += (q - p) * math.log(q / p)
    return float(psi)


@dataclass(frozen=True)
class MonitoringReport:
    """Aggregate drift & participation status; never grants promotion authority."""

    status: Literal["healthy", "warning", "retrain_recommended"]
    retrain_recommended: bool
    can_promote: Literal[False]
    feature_drift_psi: dict[str, float]
    velocity_drift_psi: float
    payment_format_drift_psi: float
    score_drift_psi: float
    participation_rate: float
    rejection_rate: float
    reasons: list[str]


class DriftMonitor:
    """Monitors feature, velocity, payment-format, score drift and client rejection rates."""

    def __init__(
        self,
        config: Optional[Mapping[str, Any]] = None,
        config_path: Path | str = "configs/mlops_schedule.yaml",
    ) -> None:
        self._config = dict(config) if config is not None else load_monitoring_config(config_path)
        if not self._config.get("never_bypass_promotion_gates", True):
            raise ValueError("Monitoring must never bypass promotion gates")

    def evaluate(
        self,
        baseline_features: Mapping[str, Sequence[float]],
        current_features: Mapping[str, Sequence[float]],
        baseline_velocity: Sequence[float],
        current_velocity: Sequence[float],
        baseline_payment_formats: Mapping[str, int],
        current_payment_formats: Mapping[str, int],
        baseline_scores: Sequence[float],
        current_scores: Sequence[float],
        expected_clients: int,
        participating_clients: int,
        rejected_messages: int,
        total_messages: int,
    ) -> MonitoringReport:
        """Compute drift & operational health metrics and emit retrain recommendation."""
        bins = int(self._config.get("psi_bins", 10))
        warn_thr = float(self._config["drift_psi_warning_threshold"])
        retrain_thr = float(self._config["drift_psi_retrain_threshold"])
        max_rej = float(self._config["max_client_rejection_rate"])

        feat_psi: dict[str, float] = {}
        for fname, b_vals in baseline_features.items():
            if fname in current_features:
                feat_psi[fname] = compute_psi_numeric(b_vals, current_features[fname], bins=bins)

        vel_psi = compute_psi_numeric(baseline_velocity, current_velocity, bins=bins)
        fmt_psi = compute_psi_categorical(baseline_payment_formats, current_payment_formats)
        score_psi = compute_psi_numeric(baseline_scores, current_scores, bins=bins)

        participation_rate = participating_clients / float(expected_clients) if expected_clients > 0 else 0.0
        rejection_rate = rejected_messages / float(total_messages) if total_messages > 0 else 0.0

        reasons: list[str] = []
        retrain = False
        warning = False

        all_psis = {**feat_psi, "velocity": vel_psi, "payment_format": fmt_psi, "score": score_psi}
        for name, val in all_psis.items():
            if val >= retrain_thr:
                retrain = True
                reasons.append(f"{name} PSI {val:.4f} >= retrain threshold {retrain_thr:.4f}")
            elif val >= warn_thr:
                warning = True
                reasons.append(f"{name} PSI {val:.4f} >= warning threshold {warn_thr:.4f}")

        if participation_rate < 1.0:
            retrain = True
            reasons.append(f"Client participation rate {participation_rate:.2f} < 1.00")
        if rejection_rate > max_rej:
            retrain = True
            reasons.append(f"Rejection rate {rejection_rate:.4f} > max {max_rej:.4f}")

        status: Literal["healthy", "warning", "retrain_recommended"]
        if retrain:
            status = "retrain_recommended"
        elif warning:
            status = "warning"
        else:
            status = "healthy"

        return MonitoringReport(
            status=status,
            retrain_recommended=retrain,
            can_promote=False,
            feature_drift_psi=feat_psi,
            velocity_drift_psi=vel_psi,
            payment_format_drift_psi=fmt_psi,
            score_drift_psi=score_psi,
            participation_rate=participation_rate,
            rejection_rate=rejection_rate,
            reasons=reasons,
        )
