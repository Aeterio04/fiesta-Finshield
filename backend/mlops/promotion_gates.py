"""Validation-only model promotion gates (PRD 11.7)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Mapping, Optional

import yaml

from shared import FEATURE_SCHEMA_VERSION
from shared.schemas.registry_models import PromotionGateCheck, PromotionGateResult

GateDecision = Literal["approved", "rejected", "deferred"]


@dataclass(frozen=True)
class GateEvaluationOutcome:
    """Wrapper pairing strict PromotionGateResult with explicit approved/rejected/deferred decision."""

    result: PromotionGateResult
    decision: GateDecision


def load_promotion_gate_config(config_path: Path | str = "configs/mlops_schedule.yaml") -> dict[str, Any]:
    """Load promotion_gates section from YAML config without inventing fallback thresholds."""
    raw = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping) or "promotion_gates" not in raw:
        raise ValueError(f"Missing 'promotion_gates' section in {config_path}")
    return dict(raw["promotion_gates"])


def _all_finite(obj: Any) -> bool:
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return not (math.isnan(float(obj)) or math.isinf(float(obj)))
    if isinstance(obj, Mapping):
        return all(_all_finite(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return all(_all_finite(v) for v in obj)
    return True


class PromotionGateEvaluator:
    """Evaluates candidate Global MLP models strictly on validation metrics and config thresholds."""

    REQUIRED_CONFIG_KEYS = (
        "require_schema_compatibility",
        "require_finite_tensors",
        "require_reproducibility_hashes",
        "min_val_positives_per_bank",
        "min_global_pr_auc_delta",
        "max_per_bank_recall_regression",
        "max_fpr_alert_budget",
        "max_brier_score_regression",
        "max_record_level_epsilon",
        "max_client_level_epsilon",
    )

    def __init__(
        self,
        gate_config: Optional[Mapping[str, Any]] = None,
        config_path: Path | str = "configs/mlops_schedule.yaml",
    ) -> None:
        self._config = dict(gate_config) if gate_config is not None else load_promotion_gate_config(config_path)

    def evaluate(
        self,
        model_version: str,
        candidate_global_metrics: Mapping[str, float],
        candidate_per_bank_metrics: Mapping[str, Mapping[str, float]],
        feature_schema_version: str,
        expected_feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        reproducibility_hashes: Optional[Mapping[str, Optional[str]]] = None,
        privacy_mode: str = "P2",
        privacy_state: Optional[Mapping[str, Any]] = None,
        baseline_global_metrics: Optional[Mapping[str, float]] = None,
        baseline_per_bank_metrics: Optional[Mapping[str, Mapping[str, float]]] = None,
        weights: Optional[Mapping[str, Any]] = None,
        metrics_split: str = "val",
        is_initial_baseline: bool = False,
    ) -> GateEvaluationOutcome:
        """Run all promotion gates; missing config thresholds or metrics fail closed (reject)."""
        checks: list[PromotionGateCheck] = []
        deferred = False

        # 0. Validation-only split guard
        split_ok = metrics_split == "val"
        checks.append(
            PromotionGateCheck(
                gate_name="validation_only_metrics",
                passed=split_ok,
                observed_value=metrics_split,
                threshold="val",
                details=None if split_ok else f"Promotion requires validation split ('val'), got '{metrics_split}'",
            )
        )

        # Verify all required config thresholds are present (missing threshold rejects)
        missing_cfg = [k for k in self.REQUIRED_CONFIG_KEYS if k not in self._config or self._config[k] is None]
        if missing_cfg:
            checks.append(
                PromotionGateCheck(
                    gate_name="config_thresholds_present",
                    passed=False,
                    observed_value=missing_cfg,
                    threshold="all required keys present",
                    details=f"Missing required promotion threshold(s): {missing_cfg}",
                )
            )
            return GateEvaluationOutcome(
                result=PromotionGateResult(
                    model_version=model_version,
                    overall_passed=False,
                    checks=checks,
                    evaluated_at=datetime.now(timezone.utc),
                ),
                decision="rejected",
            )

        # 1. Schema compatibility
        req_schema = bool(self._config["require_schema_compatibility"])
        schema_ok = (feature_schema_version == expected_feature_schema_version) if req_schema else True
        checks.append(
            PromotionGateCheck(
                gate_name="schema_compatibility",
                passed=schema_ok,
                observed_value=feature_schema_version,
                threshold=expected_feature_schema_version,
                details=None if schema_ok else "Feature schema version mismatch",
            )
        )

        # 2. Finite-tensor integrity (and finite metrics)
        req_finite = bool(self._config["require_finite_tensors"])
        finite_ok = True
        if req_finite:
            weights_finite = _all_finite(weights) if weights is not None else True
            metrics_finite = _all_finite(candidate_global_metrics) and _all_finite(candidate_per_bank_metrics)
            finite_ok = weights_finite and metrics_finite
        checks.append(
            PromotionGateCheck(
                gate_name="finite_tensor_integrity",
                passed=finite_ok,
                observed_value=finite_ok,
                threshold=True,
                details=None if finite_ok else "Non-finite tensor or metric value detected",
            )
        )

        # 3. Reproducibility hashes
        req_hashes = bool(self._config["require_reproducibility_hashes"])
        hashes = dict(reproducibility_hashes or {})
        required_hash_keys = ("data_release_hash", "code_commit", "config_hash", "checksum_sha256")
        missing_hashes = [k for k in required_hash_keys if not hashes.get(k)]
        hashes_ok = (len(missing_hashes) == 0) if req_hashes else True
        checks.append(
            PromotionGateCheck(
                gate_name="reproducibility_hashes",
                passed=hashes_ok,
                observed_value={k: bool(hashes.get(k)) for k in required_hash_keys},
                threshold="all non-empty",
                details=None if hashes_ok else f"Missing reproducibility hashes: {missing_hashes}",
            )
        )

        # 4. Positive-support / stability check -> DEFER instead of promoting if too few positives
        min_pos = int(self._config["min_val_positives_per_bank"])
        low_support_banks: dict[str, Any] = {}
        missing_pos_banks: list[str] = []
        if not candidate_per_bank_metrics:
            missing_pos_banks.append("no_banks_provided")
        for bank_id, b_metrics in candidate_per_bank_metrics.items():
            if "val_positives" not in b_metrics or b_metrics["val_positives"] is None:
                missing_pos_banks.append(bank_id)
            else:
                pos_cnt = float(b_metrics["val_positives"])
                if pos_cnt < min_pos:
                    low_support_banks[bank_id] = pos_cnt

        if missing_pos_banks:
            checks.append(
                PromotionGateCheck(
                    gate_name="min_val_positives_per_bank",
                    passed=False,
                    observed_value=missing_pos_banks,
                    threshold=min_pos,
                    details=f"Missing val_positives metric for banks: {missing_pos_banks}",
                )
            )
        elif low_support_banks:
            deferred = True
            checks.append(
                PromotionGateCheck(
                    gate_name="min_val_positives_per_bank",
                    passed=False,
                    observed_value=low_support_banks,
                    threshold=min_pos,
                    details=f"DEFERRED: insufficient validation positives (< {min_pos}) in banks {low_support_banks}",
                )
            )
        else:
            min_observed_pos = min(float(m["val_positives"]) for m in candidate_per_bank_metrics.values())
            checks.append(
                PromotionGateCheck(
                    gate_name="min_val_positives_per_bank",
                    passed=True,
                    observed_value=min_observed_pos,
                    threshold=min_pos,
                )
            )

        # 5. Global PR-AUC & recall (delta vs baseline, plus optional absolute minimums if configured)
        min_delta = float(self._config["min_global_pr_auc_delta"])
        cand_pr_auc = candidate_global_metrics.get("pr_auc")
        cand_recall = candidate_global_metrics.get("recall")
        if cand_pr_auc is None or cand_recall is None:
            checks.append(
                PromotionGateCheck(
                    gate_name="global_pr_auc_and_recall",
                    passed=False,
                    observed_value={"pr_auc": cand_pr_auc, "recall": cand_recall},
                    threshold={"min_delta": min_delta},
                    details="Missing required global validation metric (pr_auc or recall)",
                )
            )
        else:
            pr_auc_ok = True
            details_list: list[str] = []
            if baseline_global_metrics and "pr_auc" in baseline_global_metrics:
                delta = float(cand_pr_auc) - float(baseline_global_metrics["pr_auc"])
                if delta < min_delta:
                    pr_auc_ok = False
                    details_list.append(f"PR-AUC delta {delta:.4f} < {min_delta:.4f}")
            elif not is_initial_baseline:
                pr_auc_ok = False
                details_list.append("Missing baseline global pr_auc for delta comparison")

            if "min_global_pr_auc" in self._config and self._config["min_global_pr_auc"] is not None:
                if float(cand_pr_auc) < float(self._config["min_global_pr_auc"]):
                    pr_auc_ok = False
                    details_list.append(
                        f"Global PR-AUC {cand_pr_auc:.4f} < min_global_pr_auc {self._config['min_global_pr_auc']}"
                    )
            if "min_global_recall" in self._config and self._config["min_global_recall"] is not None:
                if float(cand_recall) < float(self._config["min_global_recall"]):
                    pr_auc_ok = False
                    details_list.append(
                        f"Global recall {cand_recall:.4f} < min_global_recall {self._config['min_global_recall']}"
                    )
            if not _all_finite({"pr_auc": cand_pr_auc, "recall": cand_recall}):
                pr_auc_ok = False
                details_list.append("Non-finite global pr_auc or recall")

            checks.append(
                PromotionGateCheck(
                    gate_name="global_pr_auc_and_recall",
                    passed=pr_auc_ok,
                    observed_value={"pr_auc": float(cand_pr_auc), "recall": float(cand_recall)},
                    threshold={
                        "min_global_pr_auc_delta": min_delta,
                        "min_global_pr_auc": self._config.get("min_global_pr_auc"),
                        "min_global_recall": self._config.get("min_global_recall"),
                    },
                    details="; ".join(details_list) if details_list else None,
                )
            )

        # 6. Per-bank recall regression tolerance
        max_bank_reg = float(self._config["max_per_bank_recall_regression"])
        bank_reg_failures: dict[str, str] = {}
        observed_regressions: dict[str, float] = {}
        for bank_id, b_metrics in candidate_per_bank_metrics.items():
            if "recall" not in b_metrics or b_metrics["recall"] is None:
                bank_reg_failures[bank_id] = "missing candidate recall"
                continue
            cand_b_rec = float(b_metrics["recall"])
            if baseline_per_bank_metrics and bank_id in baseline_per_bank_metrics and "recall" in baseline_per_bank_metrics[bank_id]:
                base_b_rec = float(baseline_per_bank_metrics[bank_id]["recall"])
                reg = base_b_rec - cand_b_rec
                observed_regressions[bank_id] = reg
                if reg > max_bank_reg:
                    bank_reg_failures[bank_id] = f"recall regression {reg:.4f} > {max_bank_reg:.4f}"
            elif is_initial_baseline:
                observed_regressions[bank_id] = 0.0
            else:
                bank_reg_failures[bank_id] = "missing baseline bank recall"

        bank_reg_ok = bool(candidate_per_bank_metrics) and len(bank_reg_failures) == 0
        checks.append(
            PromotionGateCheck(
                gate_name="per_bank_recall_regression",
                passed=bank_reg_ok,
                observed_value=observed_regressions if observed_regressions else bank_reg_failures,
                threshold=max_bank_reg,
                details=str(bank_reg_failures) if bank_reg_failures else None,
            )
        )

        # 7. FPR / alert budget
        max_fpr = float(self._config["max_fpr_alert_budget"])
        cand_fpr = candidate_global_metrics.get("fpr")
        fpr_failures: list[str] = []
        if cand_fpr is None:
            fpr_failures.append("missing global fpr")
        elif float(cand_fpr) > max_fpr:
            fpr_failures.append(f"global fpr {float(cand_fpr):.4f} > {max_fpr:.4f}")
        for bank_id, b_metrics in candidate_per_bank_metrics.items():
            b_fpr = b_metrics.get("fpr")
            if b_fpr is None:
                fpr_failures.append(f"{bank_id}: missing fpr")
            elif float(b_fpr) > max_fpr:
                fpr_failures.append(f"{bank_id}: fpr {float(b_fpr):.4f} > {max_fpr:.4f}")

        fpr_ok = len(fpr_failures) == 0
        checks.append(
            PromotionGateCheck(
                gate_name="fpr_alert_budget",
                passed=fpr_ok,
                observed_value=cand_fpr,
                threshold=max_fpr,
                details="; ".join(fpr_failures) if fpr_failures else None,
            )
        )

        # 8. Calibration (Brier score regression)
        max_brier_reg = float(self._config["max_brier_score_regression"])
        cand_brier = candidate_global_metrics.get("brier_score")
        cal_ok = True
        cal_detail: Optional[str] = None
        if cand_brier is None:
            cal_ok = False
            cal_detail = "Missing global brier_score calibration metric"
        else:
            brier_val = float(cand_brier)
            if not (0.0 <= brier_val <= 1.0):
                cal_ok = False
                cal_detail = f"Invalid brier_score {brier_val}"
            elif baseline_global_metrics and "brier_score" in baseline_global_metrics:
                brier_reg = brier_val - float(baseline_global_metrics["brier_score"])
                if brier_reg > max_brier_reg:
                    cal_ok = False
                    cal_detail = f"Brier score regression {brier_reg:.4f} > {max_brier_reg:.4f}"
            elif not is_initial_baseline:
                cal_ok = False
                cal_detail = "Missing baseline brier_score for regression check"

        checks.append(
            PromotionGateCheck(
                gate_name="calibration_brier_score",
                passed=cal_ok,
                observed_value=cand_brier,
                threshold=max_brier_reg,
                details=cal_detail,
            )
        )

        # 9. Privacy budget (record-level vs client-level checked separately)
        max_rec_eps = float(self._config["max_record_level_epsilon"])
        max_cli_eps = float(self._config["max_client_level_epsilon"])
        pstate = dict(privacy_state or {})
        priv_ok = True
        priv_details: list[str] = []

        rec_eps = pstate.get("record_level_epsilon")
        cli_eps = pstate.get("client_level_epsilon")

        if privacy_mode == "P2":
            if rec_eps is None:
                priv_ok = False
                priv_details.append("P2 requires record_level_epsilon in privacy_state")
            elif float(rec_eps) > max_rec_eps:
                priv_ok = False
                priv_details.append(f"record_level_epsilon {float(rec_eps):.3f} > {max_rec_eps:.3f}")
        elif privacy_mode == "P1":
            if cli_eps is None:
                priv_ok = False
                priv_details.append("P1 requires client_level_epsilon in privacy_state")
            elif float(cli_eps) > max_cli_eps:
                priv_ok = False
                priv_details.append(f"client_level_epsilon {float(cli_eps):.3f} > {max_cli_eps:.3f}")
        elif privacy_mode == "P3":
            if rec_eps is not None and float(rec_eps) > max_rec_eps:
                priv_ok = False
                priv_details.append(f"record_level_epsilon {float(rec_eps):.3f} > {max_rec_eps:.3f}")
            if cli_eps is not None and float(cli_eps) > max_cli_eps:
                priv_ok = False
                priv_details.append(f"client_level_epsilon {float(cli_eps):.3f} > {max_cli_eps:.3f}")

        checks.append(
            PromotionGateCheck(
                gate_name="privacy_budget",
                passed=priv_ok,
                observed_value={"mode": privacy_mode, "record_eps": rec_eps, "client_eps": cli_eps},
                threshold={"max_record_eps": max_rec_eps, "max_client_eps": max_cli_eps},
                details="; ".join(priv_details) if priv_details else None,
            )
        )

        overall_passed = all(c.passed for c in checks)
        if overall_passed:
            decision: GateDecision = "approved"
        elif deferred and all(c.passed for c in checks if c.gate_name != "min_val_positives_per_bank"):
            decision = "deferred"
        else:
            decision = "rejected"

        result = PromotionGateResult(
            model_version=model_version,
            overall_passed=overall_passed,
            checks=checks,
            evaluated_at=datetime.now(timezone.utc),
        )
        return GateEvaluationOutcome(result=result, decision=decision)
