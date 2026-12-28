"""Coherent sample-world fixtures for overview, privacy, and experiments E1-E8."""

from __future__ import annotations

from typing import Any

from backend.api.fixtures.sample_world import BANKS, get_sample_world


def fixture_overview() -> dict[str, Any]:
    world = get_sample_world()
    alerts = world["alerts"]
    audit = world["audit_events"]
    return {
        "is_mock": True,
        "dataset_name": "IBM AML-Data HI-Small (Sample Fixture)",
        "split_summary": {
            "train": {"window": "2022-09-01 to 2022-09-06", "rows": 3100000, "prevalence": 0.0010},
            "val": {"window": "2022-09-07 to 2022-09-08", "rows": 980000, "prevalence": 0.0011},
            "test": {"window": "2022-09-09 to 2022-09-10", "rows": 990000, "prevalence": 0.0010},
            "tail_audit": {"window": "2022-09-11 to 2022-09-18", "rows": 8345, "prevalence": None},
        },
        "active_global_model_version": world["lifecycle"]["active_version"],
        "latest_federated_job_id": "job-smpl-c3",
        "alert_counts": {
            "total_open": len(alerts),
            "high": sum(1 for a in alerts if a["risk_band"] == "high"),
            "medium": sum(1 for a in alerts if a["risk_band"] == "medium"),
            "low": sum(1 for a in alerts if a["risk_band"] == "low"),
        },
        "pipeline_counts": {
            "instant_scored_events": 980000,
            "near_real_time_edges": len(world["edges"]),
            "near_real_time_flags": sum(1 for a in alerts if a["cross_bank"] != "none"),
            "near_real_time_hints_released": sum(1 for a in alerts if a["cross_bank"] == "released"),
            "periodic_completed_cycles": len(world["lifecycle"]["cycles"]),
            "blocked_before_egress": sum(1 for ev in audit if ev["outcome"] == "blocked" and ev["gate"] == "1"),
        },
        "banks": [
            {
                "bank_id": b,
                "status": "online",
                "transaction_count": 245000 + idx * 1200,
                "entity_count": 31000 + idx * 450,
                "prevalence_train": 0.0010,
                "prevalence_val": 0.0011,
                "prevalence_test": 0.0010,
                "active_model_version": world["lifecycle"]["active_version"],
            }
            for idx, b in enumerate(BANKS)
        ],
    }


def fixture_mlops_lifecycle() -> dict[str, Any]:
    world = get_sample_world()
    return {
        "is_mock": True,
        "privacy_mode": "P2",
        "outer_cycles": world["lifecycle"]["cycles"],
        "round_metrics": [
            {"cycle_id": 1, "round": 1, "global_pr_auc": 0.21, "local_mean_pr_auc": 0.18, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 1, "round": 3, "global_pr_auc": 0.23, "local_mean_pr_auc": 0.19, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 1, "round": 5, "global_pr_auc": 0.25, "local_mean_pr_auc": 0.20, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 2, "round": 1, "global_pr_auc": 0.28, "local_mean_pr_auc": 0.22, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 2, "round": 3, "global_pr_auc": 0.30, "local_mean_pr_auc": 0.23, "prevalence": 0.0011, "participating_clients": 3},
            {"cycle_id": 2, "round": 5, "global_pr_auc": 0.31, "local_mean_pr_auc": 0.24, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 3, "round": 1, "global_pr_auc": 0.33, "local_mean_pr_auc": 0.25, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 3, "round": 3, "global_pr_auc": 0.35, "local_mean_pr_auc": 0.26, "prevalence": 0.0011, "participating_clients": 4},
            {"cycle_id": 3, "round": 6, "global_pr_auc": 0.36, "local_mean_pr_auc": 0.27, "prevalence": 0.0011, "participating_clients": 4},
        ],
        "per_bank_metrics": [
            {"bank_id": "bank_A", "pr_auc": 0.35, "recall_at_fpr": 0.58, "fpr": 0.02, "prevalence": 0.0011},
            {"bank_id": "bank_B", "pr_auc": 0.33, "recall_at_fpr": 0.54, "fpr": 0.02, "prevalence": 0.0010},
            {"bank_id": "bank_C", "pr_auc": 0.39, "recall_at_fpr": 0.61, "fpr": 0.02, "prevalence": 0.0012},
            {"bank_id": "bank_D", "pr_auc": 0.36, "recall_at_fpr": 0.57, "fpr": 0.02, "prevalence": 0.0010},
        ],
        "per_bank_round_metrics": [
            {"bank_id": b, "cycle_id": c, "round": r, "pr_auc": round(0.20 + 0.04 * c + 0.01 * idx + 0.006 * r, 3), "recall_at_fpr": round(0.42 + 0.04 * c + 0.01 * idx, 3), "prevalence": 0.0011}
            for c, rlist in ((1, (1, 3, 5)), (2, (1, 3, 5)), (3, (1, 3, 6)))
            for r in rlist
            for idx, b in enumerate(BANKS)
        ],
        "rejected_updates": [
            {"cycle_id": 2, "round": 3, "bank_id": "bank_B", "reason": "Gate 2 rejected update exceeding L2 clip norm in drill"},
        ],
        "aggregation_comparison": {
            "vanilla_fedavg_pr_auc": 0.34,
            "trust_aware_pr_auc": 0.36,
            "honest_false_penalty_rate": 0.02,
            "prevalence": 0.0011,
        },
        "trust_scores": [
            {"bank_id": b, "round": r, "trust_weight": round(0.06 if (b == "bank_D" and r >= 3) else 0.25 + idx * 0.01, 4), "cosine_similarity": -0.42 if (b == "bank_D" and r >= 3) else 0.91 - idx * 0.02, "flagged": bool(b == "bank_D" and r >= 3)}
            for r in (1, 3, 6)
            for idx, b in enumerate(BANKS)
        ],
        "registry_versions": world["lifecycle"]["versions"],
        "active_alias": world["lifecycle"]["active_alias"],
        "active_version": world["lifecycle"]["active_version"],
        "rollback_candidate_version": world["lifecycle"]["rollback_candidate_version"],
        "latest_rollback": world["lifecycle"]["latest_rollback"],
        "drift": world["lifecycle"]["drift"],
    }


def fixture_cross_bank() -> dict[str, Any]:
    world = get_sample_world()
    nodes = [
        {
            "id": t["token"],
            "namespace": "acct" if t["kind"] == "account" else "entity",
            "risk_band": t["risk_band"],
            "bank_count": t["bank_count"],
            "submitted_by": list(t["submitted_by"]),
        }
        for t in world["tokens"]
    ]
    return {
        "is_mock": True,
        "nodes": nodes,
        "edges": world["edges"],
        "detected_patterns": world["patterns"],
        "release_gate_summary": {
            "k_threshold": 2,
            "hints_released": sum(1 for p in world["patterns"] if p["release_status"] == "released"),
            "hints_suppressed_k_lt_2": sum(1 for p in world["patterns"] if p["release_status"] == "held"),
            "rate_limit_blocks": 1,
        },
        "e6_evaluation_summary": {
            "local_only_pattern_recall": 0.34,
            "channel_b_token_graph_recall": 0.71,
            "prevalence": 0.0011,
        },
    }


def fixture_e6() -> dict[str, Any]:
    return {
        "is_mock": True,
        "prevalence": 0.0011,
        "matching_rule": "Hub token overlap for FAN-IN/FAN-OUT; >=2 or >=50% token overlap for multi-node typologies. RANDOM gets coverage only.",
        "local_only": {
            "overall_non_random_recall": 0.34,
            "per_typology": {
                "CYCLE": {"evaluation_only": False, "attempt_count": 12, "precision": 0.42, "recall": 0.25, "coverage": 0.33},
                "FAN-OUT": {"evaluation_only": False, "attempt_count": 15, "precision": 0.61, "recall": 0.47, "coverage": 0.53},
                "FAN-IN": {"evaluation_only": False, "attempt_count": 11, "precision": 0.58, "recall": 0.45, "coverage": 0.55},
                "SCATTER-GATHER": {"evaluation_only": False, "attempt_count": 9, "precision": 0.33, "recall": 0.22, "coverage": 0.33},
                "RANDOM": {"evaluation_only": True, "attempt_count": 8, "precision": None, "recall": None, "coverage": 0.25},
            },
        },
        "channel_b": {
            "overall_non_random_recall": 0.71,
            "per_typology": {
                "CYCLE": {"evaluation_only": False, "attempt_count": 12, "precision": 0.75, "recall": 0.75, "coverage": 0.83},
                "FAN-OUT": {"evaluation_only": False, "attempt_count": 15, "precision": 0.79, "recall": 0.73, "coverage": 0.80},
                "FAN-IN": {"evaluation_only": False, "attempt_count": 11, "precision": 0.78, "recall": 0.72, "coverage": 0.82},
                "SCATTER-GATHER": {"evaluation_only": False, "attempt_count": 9, "precision": 0.67, "recall": 0.67, "coverage": 0.78},
                "RANDOM": {"evaluation_only": True, "attempt_count": 8, "precision": None, "recall": None, "coverage": 0.50},
            },
        },
    }


def fixture_investigation() -> dict[str, Any]:
    world = get_sample_world()
    return {"is_mock": True, "alerts": world["alerts"]}


def fixture_privacy() -> dict[str, Any]:
    return {
        "is_mock": True,
        "active_mode": "P2",
        "record_level_dp": {
            "mechanism": "Opacus DP-SGD",
            "privacy_unit": "transaction_record",
            "epsilon": 6.42,
            "delta": 1e-5,
            "accountant": "rdp",
            "noise_multiplier": 1.1,
            "max_grad_norm": 1.0,
            "sample_rate": 0.001,
            "steps_or_rounds": 16,
            "cumulative_by_cycle": [
                {"cycle_id": 1, "cumulative_epsilon": 2.40, "delta": 1e-5},
                {"cycle_id": 2, "cumulative_epsilon": 4.50, "delta": 1e-5},
                {"cycle_id": 3, "cumulative_epsilon": 6.42, "delta": 1e-5},
            ],
            "composition_period": "cycles_1_to_3",
            "notes": "Protects individual transaction records, not account-level or entity-level privacy.",
        },
        "client_level_dp": {
            "mechanism": "Gaussian Update Noise (P1)",
            "privacy_unit": "participating_client",
            "epsilon": 18.0,
            "delta": 0.05,
            "accountant": "rdp",
            "noise_multiplier": 0.85,
            "max_grad_norm": 1.0,
            "steps_or_rounds": 16,
            "cumulative_by_cycle": [
                {"cycle_id": 1, "cumulative_epsilon": 7.20, "delta": 0.05},
                {"cycle_id": 2, "cumulative_epsilon": 13.10, "delta": 0.05},
                {"cycle_id": 3, "cumulative_epsilon": 18.00, "delta": 0.05},
            ],
            "notes": "Reported separately from record-level DP; values shown from P1 reference run.",
        },
        "mia_results": {
            "p0_mia_auc": 0.56,
            "p2_mia_auc": 0.51,
            "overfit_stress_mia_auc": 0.74,
        },
        "token_linkage_results": {
            "baseline_attack_success": 0.14,
            "without_key_attack_success": 0.14,
            "with_key_attack_success": 0.99,
            "notes": "Sample privacy benchmark pending ML E5 execution.",
        },
        "channel_traffic": {
            "channel_a_messages": 64,
            "channel_a_bytes": 1843200,
            "channel_b_messages": 420,
            "channel_b_bytes": 102400,
        },
        "privacy_utility_curve": [
            {"mode": "P0", "privacy_unit": "none", "epsilon": None, "delta": None, "accountant": "none", "pr_auc": 0.39, "recall_at_fpr": 0.61, "prevalence": 0.0011},
            {"mode": "P2", "privacy_unit": "transaction_record", "epsilon": 16.0, "delta": 1e-5, "accountant": "rdp", "pr_auc": 0.37, "recall_at_fpr": 0.59, "prevalence": 0.0011},
            {"mode": "P2", "privacy_unit": "transaction_record", "epsilon": 8.0, "delta": 1e-5, "accountant": "rdp", "pr_auc": 0.35, "recall_at_fpr": 0.56, "prevalence": 0.0011},
            {"mode": "P2", "privacy_unit": "transaction_record", "epsilon": 4.0, "delta": 1e-5, "accountant": "rdp", "pr_auc": 0.31, "recall_at_fpr": 0.51, "prevalence": 0.0011},
            {"mode": "P2", "privacy_unit": "transaction_record", "epsilon": 1.0, "delta": 1e-5, "accountant": "rdp", "pr_auc": 0.24, "recall_at_fpr": 0.42, "prevalence": 0.0011},
        ],
    }


def fixture_experiment(exp_id: str) -> dict[str, Any]:
    world = get_sample_world()
    if exp_id == "e1":
        return {
            "is_mock": True,
            "experiment_id": "e1",
            "title": "E1: Local XGBoost vs Local-Only MLP Baselines",
            "split": "val (2022-09-07 to 2022-09-08)",
            "seed": 42,
            "confidence_intervals_available": False,
            "per_bank_baselines": [
                {"bank_id": "bank_A", "xgboost_pr_auc": 0.41, "xgboost_recall_at_fpr": 0.62, "local_mlp_pr_auc": 0.29, "local_mlp_recall_at_fpr": 0.48, "prevalence": 0.0011, "support": 269},
                {"bank_id": "bank_B", "xgboost_pr_auc": 0.39, "xgboost_recall_at_fpr": 0.59, "local_mlp_pr_auc": 0.27, "local_mlp_recall_at_fpr": 0.45, "prevalence": 0.0010, "support": 246},
                {"bank_id": "bank_C", "xgboost_pr_auc": 0.44, "xgboost_recall_at_fpr": 0.65, "local_mlp_pr_auc": 0.31, "local_mlp_recall_at_fpr": 0.51, "prevalence": 0.0012, "support": 297},
                {"bank_id": "bank_D", "xgboost_pr_auc": 0.40, "xgboost_recall_at_fpr": 0.61, "local_mlp_pr_auc": 0.28, "local_mlp_recall_at_fpr": 0.47, "prevalence": 0.0010, "support": 249},
            ],
        }
    if exp_id == "e2":
        return {
            "is_mock": True,
            "experiment_id": "e2",
            "title": "E2: Federated Global MLP Uplift vs Local Baselines",
            "split": "val (2022-09-07 to 2022-09-08)",
            "seed": 42,
            "confidence_intervals_available": False,
            "overall": [
                {"model_family": "Local-only MLP", "pr_auc": 0.29, "recall_at_fpr": 0.48, "prevalence": 0.0011},
                {"model_family": "Global MLP (FedAvg)", "pr_auc": 0.36, "recall_at_fpr": 0.58, "prevalence": 0.0011},
                {"model_family": "Local XGBoost + Graph + Global Fusion", "pr_auc": 0.52, "recall_at_fpr": 0.71, "prevalence": 0.0011},
            ],
            "per_bank": fixture_mlops_lifecycle()["per_bank_metrics"],
            "per_bank_uplift": [
                {"bank_id": "bank_A", "local_pr_auc": 0.29, "federated_pr_auc": 0.35, "local_recall_at_fpr": 0.48, "federated_recall_at_fpr": 0.58, "prevalence": 0.0011},
                {"bank_id": "bank_B", "local_pr_auc": 0.27, "federated_pr_auc": 0.33, "local_recall_at_fpr": 0.45, "federated_recall_at_fpr": 0.54, "prevalence": 0.0010},
                {"bank_id": "bank_C", "local_pr_auc": 0.31, "federated_pr_auc": 0.39, "local_recall_at_fpr": 0.51, "federated_recall_at_fpr": 0.61, "prevalence": 0.0012},
                {"bank_id": "bank_D", "local_pr_auc": 0.28, "federated_pr_auc": 0.36, "local_recall_at_fpr": 0.47, "federated_recall_at_fpr": 0.57, "prevalence": 0.0010},
            ],
        }
    if exp_id == "e3":
        priv = fixture_privacy()
        return {
            "is_mock": True,
            "experiment_id": "e3",
            "title": "E3: Privacy-Utility Tradeoff (Record DP vs Client DP vs P3 Simulation)",
            "record_dp_curve": [p for p in priv["privacy_utility_curve"] if p["mode"] == "P2"],
            "client_dp_curve": [
                {"mode": "P1", "privacy_unit": "participating_client", "epsilon": 18.0, "delta": 0.05, "accountant": "rdp", "pr_auc": 0.29, "recall_at_fpr": 0.49, "prevalence": 0.0011},
                {"mode": "P1", "privacy_unit": "participating_client", "epsilon": 12.0, "delta": 0.05, "accountant": "rdp", "pr_auc": 0.25, "recall_at_fpr": 0.43, "prevalence": 0.0011},
            ],
            "baseline_p0": priv["privacy_utility_curve"][0],
            "p3_simulation_note": "P3 is a pairwise-mask secure-aggregation prototype simulation only (omits dropout recovery).",
        }
    if exp_id == "e4":
        return {
            "is_mock": True,
            "experiment_id": "e4",
            "title": "E4: Trust-Aware Aggregation Robustness Under Poisoning Drills",
            "scenarios": [
                {"scenario": "clean_4_banks", "aggregator": "trust_aware", "clean_pr_auc": 0.36, "attacked_pr_auc": 0.36, "malicious_detection_rate": None, "honest_false_penalty_rate": 0.02, "prevalence": 0.0011},
                {"scenario": "label_flip_1_client", "aggregator": "vanilla_fedavg", "clean_pr_auc": 0.36, "attacked_pr_auc": 0.22, "malicious_detection_rate": 0.0, "honest_false_penalty_rate": 0.0, "prevalence": 0.0011},
                {"scenario": "label_flip_1_client", "aggregator": "trust_aware", "clean_pr_auc": 0.36, "attacked_pr_auc": 0.34, "malicious_detection_rate": 1.0, "honest_false_penalty_rate": 0.03, "prevalence": 0.0011},
            ],
        }
    if exp_id == "e5":
        return {
            "is_mock": True,
            "experiment_id": "e5",
            "title": "E5: Membership Inference and Token Linkage Audit",
            "scenarios": [
                {"mode": "P0", "attack_name": "loss_threshold_mia", "mia_auc": 0.56, "advantage": 0.12, "notes": "No DP noise"},
                {"mode": "P2", "attack_name": "loss_threshold_mia", "mia_auc": 0.51, "advantage": 0.02, "notes": "Record-level DP-SGD eps=6.42"},
                {"mode": "P0_overfit_stress", "attack_name": "loss_threshold_mia", "mia_auc": 0.74, "advantage": 0.48, "notes": "Intentional high-epoch stress baseline"},
            ],
            "token_linkage_success": 0.14,
            "token_linkage_without_key_success": 0.14,
            "token_linkage_with_key_success": 0.99,
        }
    if exp_id == "e7":
        return {
            "is_mock": True,
            "experiment_id": "e7",
            "title": "E7: Held-Out Typology Generalisation",
            "held_out_typology": "CYCLE",
            "seeding_bank_id": "bank_C",
            "outer_cycle": 2,
            "seeding_round": 1,
            "seeding_window": "Days 3-4 (outer cycle 2)",
            "prevalence": 0.0011,
            "support": 36,
            "seed_count": 4,
            "round_results": [
                {"round": 1, "mlp_only_recall": 0.12, "graph_only_recall": 0.61, "fusion_recall": 0.64, "mlp_only_precision": 0.34, "graph_only_precision": 0.68, "fusion_precision": 0.72},
                {"round": 2, "mlp_only_recall": 0.16, "graph_only_recall": 0.61, "fusion_recall": 0.66, "mlp_only_precision": 0.38, "graph_only_precision": 0.69, "fusion_precision": 0.74},
                {"round": 3, "mlp_only_recall": 0.21, "graph_only_recall": 0.62, "fusion_recall": 0.69, "mlp_only_precision": 0.42, "graph_only_precision": 0.71, "fusion_precision": 0.76},
                {"round": 4, "mlp_only_recall": 0.25, "graph_only_recall": 0.62, "fusion_recall": 0.71, "mlp_only_precision": 0.45, "graph_only_precision": 0.72, "fusion_precision": 0.78},
                {"round": 5, "mlp_only_recall": 0.28, "graph_only_recall": 0.63, "fusion_recall": 0.74, "mlp_only_precision": 0.48, "graph_only_precision": 0.73, "fusion_precision": 0.80},
            ],
            "per_bank_curves": [
                {
                    "bank_id": "bank_A",
                    "local_only_control_recall": 0.08,
                    "prevalence": 0.0011,
                    "support": 12,
                    "round_results": [
                        {"round": 1, "mlp_only_recall": 0.10, "graph_only_recall": 0.58, "fusion_recall": 0.62, "fusion_precision": 0.70},
                        {"round": 2, "mlp_only_recall": 0.15, "graph_only_recall": 0.58, "fusion_recall": 0.65, "fusion_precision": 0.72},
                        {"round": 3, "mlp_only_recall": 0.20, "graph_only_recall": 0.60, "fusion_recall": 0.68, "fusion_precision": 0.75},
                        {"round": 4, "mlp_only_recall": 0.24, "graph_only_recall": 0.60, "fusion_recall": 0.71, "fusion_precision": 0.77},
                        {"round": 5, "mlp_only_recall": 0.27, "graph_only_recall": 0.61, "fusion_recall": 0.73, "fusion_precision": 0.79},
                    ],
                },
                {
                    "bank_id": "bank_B",
                    "local_only_control_recall": 0.09,
                    "prevalence": 0.0010,
                    "support": 11,
                    "round_results": [
                        {"round": 1, "mlp_only_recall": 0.11, "graph_only_recall": 0.60, "fusion_recall": 0.63, "fusion_precision": 0.71},
                        {"round": 2, "mlp_only_recall": 0.16, "graph_only_recall": 0.60, "fusion_recall": 0.66, "fusion_precision": 0.73},
                        {"round": 3, "mlp_only_recall": 0.22, "graph_only_recall": 0.62, "fusion_recall": 0.69, "fusion_precision": 0.75},
                        {"round": 4, "mlp_only_recall": 0.26, "graph_only_recall": 0.63, "fusion_recall": 0.72, "fusion_precision": 0.77},
                        {"round": 5, "mlp_only_recall": 0.29, "graph_only_recall": 0.64, "fusion_recall": 0.75, "fusion_precision": 0.81},
                    ],
                },
                {
                    "bank_id": "bank_D",
                    "local_only_control_recall": 0.07,
                    "prevalence": 0.0012,
                    "support": 13,
                    "round_results": [
                        {"round": 1, "mlp_only_recall": 0.14, "graph_only_recall": 0.65, "fusion_recall": 0.67, "fusion_precision": 0.75},
                        {"round": 2, "mlp_only_recall": 0.18, "graph_only_recall": 0.65, "fusion_recall": 0.68, "fusion_precision": 0.76},
                        {"round": 3, "mlp_only_recall": 0.22, "graph_only_recall": 0.65, "fusion_recall": 0.70, "fusion_precision": 0.78},
                        {"round": 4, "mlp_only_recall": 0.25, "graph_only_recall": 0.64, "fusion_recall": 0.71, "fusion_precision": 0.79},
                        {"round": 5, "mlp_only_recall": 0.28, "graph_only_recall": 0.64, "fusion_recall": 0.74, "fusion_precision": 0.80},
                    ],
                },
            ],
            "local_only_control_recall": 0.08,
            "mlp_only_final_recall": 0.28,
            "graph_only_final_recall": 0.63,
            "fusion_final_recall": 0.74,
            "notes": "Synthetic sample run: bank_C observes CYCLE first in outer cycle 2; receiving banks measured across rounds 1-5.",
        }
    if exp_id == "e8":
        return {
            "is_mock": True,
            "experiment_id": "e8",
            "title": "E8: System Ablation Comparison",
            "seed": 42,
            "confidence_intervals_available": False,
            "variants": [
                {"variant": "transaction_only", "pr_auc": 0.35, "recall_at_fpr": 0.54, "prevalence": 0.0011, "delta_vs_full": -0.17},
                {"variant": "plus_local_graph_windows", "pr_auc": 0.41, "recall_at_fpr": 0.60, "prevalence": 0.0011, "delta_vs_full": -0.11},
                {"variant": "plus_cross_bank_global_mlp", "pr_auc": 0.44, "recall_at_fpr": 0.63, "prevalence": 0.0011, "delta_vs_full": -0.08},
                {"variant": "full_fusion_local_global_graph", "pr_auc": 0.52, "recall_at_fpr": 0.71, "prevalence": 0.0011, "delta_vs_full": 0.0},
            ],
            "per_bank": [
                {"bank_id": b, "variant": v, "pr_auc": round(base + 0.01 * idx, 3), "recall_at_fpr": round(rec + 0.01 * idx, 3), "prevalence": 0.0011}
                for idx, b in enumerate(BANKS)
                for v, base, rec in (
                    ("transaction_only", 0.33, 0.52),
                    ("plus_local_graph_windows", 0.39, 0.58),
                    ("plus_cross_bank_global_mlp", 0.42, 0.61),
                    ("full_fusion_local_global_graph", 0.50, 0.69),
                )
            ],
        }
    return {}


def fixture_audit_events() -> list[dict[str, Any]]:
    return list(get_sample_world()["audit_events"])
