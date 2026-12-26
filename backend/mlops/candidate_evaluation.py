"""Bank-side candidate validation & aggregate metric collector (PRD 11.6 & 14.3)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from shared.interfaces.bank_client import BankClient

APPROVED_VALIDATION_METRICS: frozenset[str] = frozenset(
    {"pr_auc", "recall", "fpr", "brier_score", "val_positives", "val_prevalence"}
)

FORBIDDEN_EVAL_KEYS: frozenset[str] = frozenset(
    {"src_account", "dst_account", "account", "account_number", "entity_id", "entity_name", "raw_rows", "dataframe"}
)


@dataclass(frozen=True)
class CandidateEvaluationReport:
    """Aggregate-only candidate validation report across all 4 consortium banks."""

    model_version: str
    participating_clients: list[str]
    global_metrics: dict[str, float]
    per_bank_metrics: dict[str, dict[str, float]]
    sufficient_positive_support: bool
    low_support_banks: dict[str, float]
    total_val_positives: float


class CandidateEvaluator:
    """Invokes BankClient.validate() across all 4 banks and collects approved aggregate metrics only."""

    def __init__(
        self,
        expected_clients: Sequence[str] = ("bank_A", "bank_B", "bank_C", "bank_D"),
        min_val_positives_per_bank: int = 20,
    ) -> None:
        self._expected_clients = list(expected_clients)
        self._min_val_positives_per_bank = int(min_val_positives_per_bank)

    def evaluate_candidate(
        self,
        clients: Sequence[BankClient],
        global_weights: Mapping[str, Any],
        model_version: str,
    ) -> CandidateEvaluationReport:
        """Call BankClient.validate() on all 4 banks, verify support, and return approved aggregates."""
        by_id = {c.bank_id: c for c in clients}
        missing = [bid for bid in self._expected_clients if bid not in by_id]
        if missing:
            raise ValueError(f"Cannot evaluate candidate {model_version}: missing banks {missing}")

        per_bank: dict[str, dict[str, float]] = {}
        low_support: dict[str, float] = {}

        for bid in self._expected_clients:
            raw_metrics = by_id[bid].validate(dict(global_weights), model_version)
            if not isinstance(raw_metrics, Mapping):
                raise TypeError(f"{bid}.validate() must return a mapping of approved metrics")

            for key in raw_metrics:
                if str(key).lower() in FORBIDDEN_EVAL_KEYS:
                    raise ValueError(f"Forbidden raw field '{key}' returned by {bid}.validate()")

            approved = {
                k: float(v)
                for k, v in raw_metrics.items()
                if k in APPROVED_VALIDATION_METRICS and v is not None
            }
            if "val_positives" not in approved:
                raise ValueError(f"{bid}.validate() missing required 'val_positives' count")
            if approved["val_positives"] < self._min_val_positives_per_bank:
                low_support[bid] = approved["val_positives"]
            per_bank[bid] = approved

        # Compute aggregate global metrics (positive-weighted for rates/PR-AUC where available)
        total_pos = sum(m["val_positives"] for m in per_bank.values())
        global_metrics: dict[str, float] = {}
        for metric_name in ("pr_auc", "recall", "fpr", "brier_score"):
            vals = [m[metric_name] for m in per_bank.values() if metric_name in m]
            if len(vals) == len(per_bank):
                if total_pos > 0:
                    weighted = sum(per_bank[b][metric_name] * per_bank[b]["val_positives"] for b in self._expected_clients) / total_pos
                    global_metrics[metric_name] = float(weighted)
                else:
                    global_metrics[metric_name] = float(sum(vals) / len(vals))

        return CandidateEvaluationReport(
            model_version=model_version,
            participating_clients=list(self._expected_clients),
            global_metrics=global_metrics,
            per_bank_metrics=per_bank,
            sufficient_positive_support=len(low_support) == 0,
            low_support_banks=low_support,
            total_val_positives=float(total_pos),
        )
