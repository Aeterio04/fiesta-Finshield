"""Deterministic seed-42 coherent small-world sample data using prefix 'smpl_'.

Only served when neither artifacts/experiments/ nor artifacts/mock/ provides an artifact.
Contains:
- 4 banks (bank_A..bank_D)
- 40 pseudonymous tokens (smpl_acct_01..32 + smpl_ent_01..08)
- 60 alerts referencing those tokens (including nulls, long strings, held and no-hint alerts)
- 6 patterns (4 released, 1 held k=1, 1 expired) linked to the same tokens
- 3 outer model cycles with 1 rejected candidate and 1 live rollback drill
- 80 metadata-only audit events (accepted + Gate 1/Gate 2 blocked) referencing the same tokens
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

FIXED_SEED = 42
BASE_TIME = datetime(2022, 9, 7, 6, 0, tzinfo=timezone.utc)
BANKS = ("bank_A", "bank_B", "bank_C", "bank_D")


def _make_tokens() -> list[dict[str, Any]]:
    tokens: list[dict[str, Any]] = []
    for idx in range(1, 33):
        home_bank = BANKS[(idx - 1) % 4]
        if idx <= 20:
            bank_count = 2 if idx % 2 == 1 else 3
            submitted = [home_bank, BANKS[(idx) % 4]]
            if bank_count == 3:
                submitted.append(BANKS[(idx + 1) % 4])
            risk_band = "high" if idx <= 12 else "medium"
        else:
            bank_count = 1
            submitted = [home_bank]
            risk_band = "medium" if idx <= 26 else "low"
        tokens.append(
            {
                "token": f"smpl_acct_{idx:02d}_{hashlib.sha256(f'acct-{idx}'.encode()).hexdigest()[:6]}",
                "kind": "account",
                "home_bank": home_bank,
                "submitted_by": submitted,
                "bank_count": bank_count,
                "risk_band": risk_band,
            }
        )
    for idx in range(1, 9):
        home_bank = BANKS[(idx - 1) % 4]
        submitted = [home_bank, BANKS[(idx + 1) % 4]] if idx <= 5 else [home_bank]
        tokens.append(
            {
                "token": f"smpl_ent_{idx:02d}_{hashlib.sha256(f'ent-{idx}'.encode()).hexdigest()[:6]}",
                "kind": "entity",
                "home_bank": home_bank,
                "submitted_by": submitted,
                "bank_count": len(submitted),
                "risk_band": "high" if idx <= 4 else "medium",
            }
        )
    return tokens


@lru_cache(maxsize=1)
def get_sample_world() -> dict[str, Any]:
    """Build and cache the deterministic seed-42 coherent small-world dataset."""
    rng = random.Random(FIXED_SEED)
    tokens = _make_tokens()
    acct_tokens = [t for t in tokens if t["kind"] == "account"]
    ent_tokens = [t for t in tokens if t["kind"] == "entity"]

    patterns = [
        {
            "id": "pat-smpl-01",
            "type": "CYCLE",
            "ring_score": 88.4,
            "component_size": 4,
            "bank_count": 3,
            "release_status": "released",
            "tokens": [acct_tokens[0]["token"], acct_tokens[1]["token"], acct_tokens[2]["token"], acct_tokens[3]["token"]],
        },
        {
            "id": "pat-smpl-02",
            "type": "SCATTER-GATHER",
            "ring_score": 81.2,
            "component_size": 5,
            "bank_count": 2,
            "release_status": "released",
            "tokens": [acct_tokens[4]["token"], acct_tokens[5]["token"], acct_tokens[6]["token"], acct_tokens[7]["token"], ent_tokens[0]["token"]],
        },
        {
            "id": "pat-smpl-03",
            "type": "FAN-OUT",
            "ring_score": 72.5,
            "component_size": 4,
            "bank_count": 2,
            "release_status": "released",
            "tokens": [acct_tokens[8]["token"], acct_tokens[9]["token"], acct_tokens[10]["token"], acct_tokens[11]["token"]],
        },
        {
            "id": "pat-smpl-04",
            "type": "BIPARTITE",
            "ring_score": 66.0,
            "component_size": 4,
            "bank_count": 2,
            "release_status": "released",
            "tokens": [acct_tokens[12]["token"], acct_tokens[13]["token"], ent_tokens[1]["token"], ent_tokens[2]["token"]],
        },
        {
            "id": "pat-smpl-05",
            "type": "FAN-IN",
            "ring_score": 59.5,
            "component_size": 3,
            "bank_count": 1,
            "release_status": "held",
            "tokens": [acct_tokens[20]["token"], acct_tokens[24]["token"], acct_tokens[28]["token"]],
        },
        {
            "id": "pat-smpl-06",
            "type": "STACK",
            "ring_score": 54.0,
            "component_size": 3,
            "bank_count": 2,
            "release_status": "expired",
            "tokens": [acct_tokens[14]["token"], acct_tokens[15]["token"], ent_tokens[3]["token"]],
        },
    ]

    token_to_patterns: dict[str, list[dict[str, Any]]] = {}
    for pat in patterns:
        for tok in pat["tokens"]:
            token_to_patterns.setdefault(tok, []).append(pat)

    # Directed edges covering all 40 tokens (~64 edges)
    # Only banks present in BOTH endpoints (or explicitly submitting the edge) submit it;
    # ensure submitting banks are recorded on both endpoints of their submitted edge.
    edges: list[dict[str, Any]] = []
    token_by_str = {t["token"]: t for t in tokens}
    buckets = ("2022-09-07T00_to_06", "2022-09-07T06_to_12", "2022-09-07T12_to_18", "2022-09-08T00_to_06")
    amount_buckets = ("1k_to_10k_equivalent", "10k_to_50k_equivalent", "50k_to_250k_equivalent")
    for pat in patterns:
        ptoks = pat["tokens"]
        for i in range(len(ptoks)):
            src = ptoks[i]
            dst = ptoks[(i + 1) % len(ptoks)]
            sub_banks = [token_by_str[src]["home_bank"]]
            if pat["release_status"] != "held" and token_by_str[dst]["home_bank"] not in sub_banks:
                # Only cross-bank patterns have multiple submitters; private single-bank tokens stay isolated
                pass
            for b in sub_banks:
                if b not in token_by_str[dst]["submitted_by"] and pat["bank_count"] > 1:
                    token_by_str[dst]["submitted_by"].append(b)
            edges.append(
                {
                    "source": src,
                    "target": dst,
                    "amount_bucket": amount_buckets[(i + len(ptoks)) % len(amount_buckets)],
                    "time_bucket": buckets[i % len(buckets)],
                    "count": rng.randint(2, 9),
                    "submitted_by": sub_banks,
                }
            )

    for idx in range(len(tokens)):
        src_t = tokens[idx]
        # Connect to another token owned by the same home_bank (preserving private bank tokens)
        same_bank = [t for t in tokens if t["home_bank"] == src_t["home_bank"] and t["token"] != src_t["token"]]
        dst_t = same_bank[idx % len(same_bank)]
        if not any(e["source"] == src_t["token"] and e["target"] == dst_t["token"] for e in edges):
            edges.append(
                {
                    "source": src_t["token"],
                    "target": dst_t["token"],
                    "amount_bucket": amount_buckets[idx % len(amount_buckets)],
                    "time_bucket": buckets[idx % len(buckets)],
                    "count": rng.randint(1, 5),
                    "submitted_by": [src_t["home_bank"]],
                }
            )

    payment_formats = (
        "Wire",
        "ACH",
        "Cheque",
        "Credit Card",
        "Cross-Border Correspondent Wire Settlement with Extended Intermediary Routing Chain",
    )
    alerts: list[dict[str, Any]] = []
    for i in range(1, 61):
        bank = BANKS[(i - 1) % 4]
        bank_accts = [t for t in acct_tokens if t["home_bank"] == bank]
        sender_meta = bank_accts[(i - 1) % len(bank_accts)]
        sender_tok = sender_meta["token"]
        # Receiver must also be visible to this bank (submitted_by includes bank)
        linked_edges = [e for e in edges if e["source"] == sender_tok and bank in e["submitted_by"] and bank in token_by_str[e["target"]]["submitted_by"]]
        receiver_tok = linked_edges[0]["target"] if linked_edges else bank_accts[i % len(bank_accts)]["token"]

        matched_pats = token_to_patterns.get(sender_tok, [])
        if i == 2:
            # Explicit alert with no cross-bank hint and nullable graph fields
            cross_bank = "none"
            hint = None
            graph_score = None
            ring_score = None
            amount_bucket = None
            risk_band = "medium"
            fused = 0.61
        elif i == 5:
            # Long text + held alert (only 1 bank reported)
            cross_bank = "held"
            hint = None
            graph_score = 0.48
            ring_score = 59.5
            amount_bucket = "50k_to_250k_equivalent"
            risk_band = "high"
            fused = 0.79
        elif matched_pats and matched_pats[0]["release_status"] == "released":
            pat = matched_pats[0]
            cross_bank = "released"
            hint = {
                "corroboration_band": "3_plus_banks" if pat["bank_count"] >= 3 else "2_banks",
                "component_size": pat["component_size"],
                "component_bank_count": pat["bank_count"],
                "pattern_types": [p["type"] for p in matched_pats],
                "expires_bucket": "2022-09-14T00_to_06",
            }
            graph_score = round(0.72 + rng.uniform(0.0, 0.2), 4)
            ring_score = pat["ring_score"]
            amount_bucket = amount_buckets[i % len(amount_buckets)]
            risk_band = "high" if i % 3 != 0 else "medium"
            fused = (
                round(0.78 + rng.uniform(0.0, 0.18), 4)
                if risk_band == "high"
                else round(0.56 + rng.uniform(0.0, 0.14), 4)
            )
        elif sender_meta["bank_count"] == 1:
            cross_bank = "held" if i % 4 == 0 else "none"
            hint = None
            graph_score = None if cross_bank == "none" else 0.41
            ring_score = None
            amount_bucket = amount_buckets[i % len(amount_buckets)] if i % 7 != 0 else None
            risk_band = "low" if i % 3 == 0 else "medium"
            fused = (
                round(0.22 + rng.uniform(0.0, 0.18), 4)
                if risk_band == "low"
                else round(0.48 + rng.uniform(0.0, 0.20), 4)
            )
        else:
            cross_bank = "released" if i % 2 == 0 else "held"
            hint = (
                {
                    "corroboration_band": "2_banks",
                    "component_size": 3,
                    "component_bank_count": 2,
                    "pattern_types": ["LINKED_COMPONENT"],
                    "expires_bucket": "2022-09-14T00_to_06",
                }
                if cross_bank == "released"
                else None
            )
            graph_score = round(0.55 + rng.uniform(0.0, 0.2), 4) if cross_bank == "released" else None
            ring_score = 64.0 if cross_bank == "released" else None
            amount_bucket = amount_buckets[i % len(amount_buckets)]
            risk_band = "high" if fused_high(i) else ("medium" if i % 2 == 0 else "low")
            fused = (
                round(0.78 + rng.uniform(0.0, 0.16), 4)
                if risk_band == "high"
                else (
                    round(0.52 + rng.uniform(0.0, 0.18), 4)
                    if risk_band == "medium"
                    else round(0.22 + rng.uniform(0.0, 0.18), 4)
                )
            )

        local_score = round(min(0.99, max(0.12, fused - rng.uniform(-0.08, 0.12))), 4)
        global_score = round(min(0.98, max(0.10, fused - rng.uniform(-0.1, 0.14))), 4)
        threshold = 0.65 if i % 9 != 0 else None  # Exercise nullable threshold without inventing 0
        fmt = payment_formats[4] if i == 5 else (payment_formats[i % 4] if i % 11 != 0 else None)

        alerts.append(
            {
                "alert_id": f"alert-smpl-{i:03d}",
                "bank_id": bank,
                "created_bucket": buckets[i % len(buckets)],
                "risk_band": risk_band,
                "fused_score": fused,
                "threshold": threshold,
                "local_score": local_score,
                "global_score": global_score,
                "graph_score": graph_score,
                "ring_score": ring_score,
                "sender_token": sender_tok,
                "receiver_token": receiver_tok,
                "amount_bucket": amount_bucket,
                "payment_format": fmt,
                "pattern_types": [p["type"] for p in matched_pats] if matched_pats else [],
                "cross_bank": cross_bank,
                "hint": hint,
                "reasons": [
                    {
                        "feature": "out_to_in_volume_ratio_currency_consistent",
                        "label": "Out-to-in volume ratio (same currency)"
                        if i != 5
                        else "Out-to-in currency-consistent relay ratio across nested 24h rolling counterparty windows",
                        "value_display": "3.4x (6h window)",
                        "contribution": 0.34,
                        "direction": "positive",
                    },
                    {
                        "feature": "src_tx_velocity_1h",
                        "label": "Sender 1h transaction velocity",
                        "value_display": "7 tx / 1h",
                        "contribution": 0.22,
                        "direction": "positive",
                    },
                    {
                        "feature": "local_relay_indicator",
                        "label": "Local pass-through relay signal",
                        "value_display": "Present",
                        "contribution": 0.15,
                        "direction": "positive",
                    },
                    {
                        "feature": "dst_unique_counterparties_24h",
                        "label": "Receiver 24h unique counterparties",
                        "value_display": "4 accounts",
                        "contribution": 0.09,
                        "direction": "positive",
                    },
                    {
                        "feature": "currency_mismatch_flag",
                        "label": "Same-currency payment consistency",
                        "value_display": "Match (0)",
                        "contribution": -0.05,
                        "direction": "negative",
                    },
                ],
                "timeline": [
                    {
                        "seq": 1,
                        "bucket": buckets[i % len(buckets)],
                        "kind": "local_score",
                        "title": "Scored inside bank",
                        "detail": f"Local XGBoost and Global MLP scored {sender_tok} in {bank}.",
                    },
                    {
                        "seq": 2,
                        "bucket": buckets[(i + 1) % len(buckets)],
                        "kind": "gate1",
                        "title": "Passed bank egress check",
                        "detail": f"M3 sketch and M4 flag for {sender_tok} passed Gate 1.",
                    },
                    {
                        "seq": 3,
                        "bucket": buckets[(i + 2) % len(buckets)],
                        "kind": "hint",
                        "title": "Also flagged at another bank" if cross_bank == "released" else (
                            "Held: only 1 bank has reported this" if cross_bank == "held" else "No cross-bank flag submitted"
                        ),
                        "detail": f"Channel B release gate status for {sender_tok}: {cross_bank}.",
                    },
                ],
                "versions": {
                    "model": "v0.3.0-smpl",
                    "feature_schema": "v1.0.0",
                    "calibration": "cal-cycle-3",
                    "token_period": "2022-09-P1",
                },
            }
        )

    # 3 model cycles with 1 rejection and 1 rollback
    lifecycle = {
        "active_alias": "production",
        "active_version": "v0.3.0-smpl",
        "rollback_candidate_version": "v0.2.0-smpl",
        "cycles": [
            {
                "cycle_id": 1,
                "train_window": "2022-09-01..2022-09-03",
                "eval_window": "2022-09-03..2022-09-05",
                "rounds_completed": 5,
                "status": "approved",
                "gate_mode": "operational",
                "candidate_version": "v0.1.0-smpl",
            },
            {
                "cycle_id": 2,
                "train_window": "2022-09-01..2022-09-05",
                "eval_window": "2022-09-05..2022-09-07",
                "rounds_completed": 5,
                "status": "approved",
                "gate_mode": "operational",
                "candidate_version": "v0.2.0-smpl",
            },
            {
                "cycle_id": 3,
                "train_window": "2022-09-01..2022-09-07",
                "eval_window": "2022-09-07..2022-09-09",
                "rounds_completed": 6,
                "status": "approved",
                "gate_mode": "formal",
                "candidate_version": "v0.3.0-smpl",
            },
        ],
        "versions": [
            {
                "version": "v0.1.0-smpl",
                "parent": None,
                "cycle": 1,
                "status": "archived",
                "alias": None,
                "gate_mode": "operational",
                "is_drill": False,
                "promoted_bucket": "2022-09-05T00_to_06",
                "sha256": hashlib.sha256(b"v0.1.0-smpl").hexdigest(),
                "verified_banks": list(BANKS),
                "metrics": {
                    "global_metrics": {"pr_auc": 0.25, "recall_at_fpr": 0.49, "fpr": 0.02, "brier_score": 0.015, "prevalence": 0.0011},
                    "per_bank": {
                        b: {"pr_auc": round(0.23 + 0.01 * idx, 3), "recall_at_fpr": 0.48, "fpr": 0.02, "prevalence": 0.0011}
                        for idx, b in enumerate(BANKS)
                    },
                },
                "privacy": {"mode": "P2", "unit": "transaction_record", "epsilon": 2.4, "delta": 1e-5, "accountant": "rdp"},
                "gates": [
                    {"name": "schema_compatibility", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "Schema v1.0.0 matched"},
                    {"name": "global_pr_auc_delta", "value": 0.04, "limit": -0.005, "comparator": ">=", "passed": True, "detail": "Initial baseline passed"},
                ],
            },
            {
                "version": "v0.2.0-smpl",
                "parent": "v0.1.0-smpl",
                "cycle": 2,
                "status": "approved",
                "alias": "rollback_candidate",
                "gate_mode": "operational",
                "is_drill": False,
                "promoted_bucket": "2022-09-07T00_to_06",
                "sha256": hashlib.sha256(b"v0.2.0-smpl").hexdigest(),
                "verified_banks": list(BANKS),
                "metrics": {
                    "global_metrics": {"pr_auc": 0.31, "recall_at_fpr": 0.55, "fpr": 0.02, "brier_score": 0.013, "prevalence": 0.0011},
                    "per_bank": {
                        b: {"pr_auc": round(0.29 + 0.01 * idx, 3), "recall_at_fpr": 0.54, "fpr": 0.02, "prevalence": 0.0011}
                        for idx, b in enumerate(BANKS)
                    },
                },
                "privacy": {"mode": "P2", "unit": "transaction_record", "epsilon": 4.5, "delta": 1e-5, "accountant": "rdp"},
                "gates": [
                    {"name": "schema_compatibility", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "Schema v1.0.0 matched"},
                    {"name": "per_bank_recall_regression", "value": 0.0, "limit": 0.03, "comparator": "<=", "passed": True, "detail": "Zero regression"},
                ],
            },
            {
                "version": "v0.2.1-smpl-drill",
                "parent": "v0.2.0-smpl",
                "cycle": 2,
                "status": "rejected",
                "alias": None,
                "gate_mode": "INJECTED_DRILL",
                "is_drill": True,
                "promoted_bucket": None,
                "sha256": hashlib.sha256(b"v0.2.1-smpl-drill").hexdigest(),
                "verified_banks": [],
                "metrics": {
                    "global_metrics": {"pr_auc": 0.27, "recall_at_fpr": 0.44, "fpr": 0.03, "brier_score": 0.019, "prevalence": 0.0011},
                    "per_bank": {
                        "bank_A": {"pr_auc": 0.28, "recall_at_fpr": 0.48, "fpr": 0.02, "prevalence": 0.0011},
                        "bank_B": {"pr_auc": 0.22, "recall_at_fpr": 0.39, "fpr": 0.03, "prevalence": 0.0010},
                        "bank_C": {"pr_auc": 0.30, "recall_at_fpr": 0.51, "fpr": 0.02, "prevalence": 0.0012},
                        "bank_D": {"pr_auc": 0.28, "recall_at_fpr": 0.47, "fpr": 0.02, "prevalence": 0.0010},
                    },
                },
                "privacy": {"mode": "P2", "unit": "transaction_record", "epsilon": 5.1, "delta": 1e-5, "accountant": "rdp"},
                "job_id": "job-smpl-c2-drill",
                "data_hash": hashlib.sha256(b"data-c2").hexdigest()[:16],
                "feature_hash": hashlib.sha256(b"feat-v1.0.0").hexdigest()[:16],
                "code_hash": hashlib.sha256(b"code-c2").hexdigest()[:16],
                "round_ids": [1, 2, 3, 4, 5],
                "history": ["Trained in cycle 2", "Failed per-bank recall regression gate"],
                "gates": [
                    {"name": "schema_compatibility", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "Schema v1.0.0 matched"},
                    {"name": "global_pr_auc_delta", "value": -0.04, "limit": -0.005, "comparator": ">=", "passed": False, "detail": "Validation PR-AUC regressed -0.04 < -0.005"},
                    {"name": "global_recall_at_fpr", "value": 0.44, "limit": 0.45, "comparator": ">=", "passed": False, "detail": "Global recall 0.44 < 0.45"},
                    {"name": "per_bank_recall_regression", "value": 0.15, "limit": 0.03, "comparator": "<=", "passed": False, "detail": "Bank B recall fell 0.15 below the 0.03 tolerance"},
                    {"name": "fpr_alert_budget", "value": 0.03, "limit": 0.05, "comparator": "<=", "passed": True, "detail": "Within 0.05 alert budget"},
                    {"name": "calibration_brier_delta", "value": 0.006, "limit": 0.02, "comparator": "<=", "passed": True, "detail": "Calibration change within 0.02"},
                    {"name": "privacy_budget", "value": 5.1, "limit": 16.0, "comparator": "<=", "passed": True, "detail": "P2 epsilon 5.1 <= 16.0"},
                    {"name": "finite_tensors", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "All parameters finite"},
                    {"name": "checksum", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "SHA-256 candidate artifact verified"},
                ],
            },
            {
                "version": "v0.3.0-smpl",
                "parent": "v0.2.0-smpl",
                "cycle": 3,
                "status": "approved",
                "alias": "production",
                "gate_mode": "formal",
                "is_drill": False,
                "promoted_bucket": "2022-09-09T00_to_06",
                "sha256": hashlib.sha256(b"v0.3.0-smpl").hexdigest(),
                "verified_banks": list(BANKS),
                "job_id": "job-smpl-c3",
                "data_hash": hashlib.sha256(b"data-c3").hexdigest()[:16],
                "feature_hash": hashlib.sha256(b"feat-v1.0.0").hexdigest()[:16],
                "code_hash": hashlib.sha256(b"code-c3").hexdigest()[:16],
                "round_ids": [1, 2, 3, 4, 5, 6],
                "history": [
                    "Trained cycle 3 (days 1-6)",
                    "Passed 9 of 9 formal validation gates (days 7-8)",
                    "Promoted to production; SHA-256 verified at 4 of 4 banks",
                ],
                "metrics": {
                    "global_metrics": {"pr_auc": 0.36, "recall_at_fpr": 0.58, "fpr": 0.02, "brier_score": 0.012, "prevalence": 0.0011},
                    "per_bank": {
                        "bank_A": {"pr_auc": 0.35, "recall_at_fpr": 0.58, "fpr": 0.02, "prevalence": 0.0011},
                        "bank_B": {"pr_auc": 0.33, "recall_at_fpr": 0.54, "fpr": 0.02, "prevalence": 0.0010},
                        "bank_C": {"pr_auc": 0.39, "recall_at_fpr": 0.61, "fpr": 0.02, "prevalence": 0.0012},
                        "bank_D": {"pr_auc": 0.36, "recall_at_fpr": 0.57, "fpr": 0.02, "prevalence": 0.0010},
                    },
                },
                "privacy": {"mode": "P2", "unit": "transaction_record", "epsilon": 6.42, "delta": 1e-5, "accountant": "rdp"},
                "gates": [
                    {"name": "schema_compatibility", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "Schema v1.0.0 verified"},
                    {"name": "global_pr_auc_delta", "value": 0.05, "limit": -0.005, "comparator": ">=", "passed": True, "detail": "Validation PR-AUC improved +0.05"},
                    {"name": "global_recall_at_fpr", "value": 0.58, "limit": 0.45, "comparator": ">=", "passed": True, "detail": "Global recall 0.58 >= 0.45"},
                    {"name": "per_bank_recall_regression", "value": 0.0, "limit": 0.03, "comparator": "<=", "passed": True, "detail": "All 4 banks non-regressing"},
                    {"name": "fpr_alert_budget", "value": 0.02, "limit": 0.05, "comparator": "<=", "passed": True, "detail": "Within 0.05 alert budget"},
                    {"name": "calibration_brier_delta", "value": -0.001, "limit": 0.02, "comparator": "<=", "passed": True, "detail": "Brier score improved"},
                    {"name": "privacy_budget", "value": 6.42, "limit": 16.0, "comparator": "<=", "passed": True, "detail": "P2 epsilon 6.42 <= 16.0"},
                    {"name": "finite_tensors", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "All model parameters finite"},
                    {"name": "checksum", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "SHA-256 verified across 4 of 4 banks"},
                ],
            },
            {
                "version": "v0.3.1-smpl-rb",
                "parent": "v0.3.0-smpl",
                "cycle": 3,
                "status": "rolled_back",
                "alias": None,
                "gate_mode": "INJECTED_DRILL",
                "is_drill": True,
                "promoted_bucket": None,
                "sha256": hashlib.sha256(b"v0.3.1-smpl-rb").hexdigest(),
                "verified_banks": list(BANKS),
                "metrics": {
                    "global_metrics": {"pr_auc": 0.34, "recall_at_fpr": 0.56, "fpr": 0.02, "brier_score": 0.014, "prevalence": 0.0011},
                    "per_bank": {b: {"pr_auc": 0.34, "recall_at_fpr": 0.56, "fpr": 0.02, "prevalence": 0.0011} for b in BANKS},
                },
                "privacy": {"mode": "P2", "unit": "transaction_record", "epsilon": 6.8, "delta": 1e-5, "accountant": "rdp"},
                "gates": [
                    {"name": "finite_tensors", "value": True, "limit": True, "comparator": "==", "passed": True, "detail": "All parameters finite"},
                ],
            },
        ],
        "latest_rollback": {
            "rollback_id": "rb-smpl-001",
            "from_version": "v0.3.1-smpl-rb",
            "to_version": "v0.3.0-smpl",
            "reason": "INJECTED_DRILL: live rollback verification",
            "verified_banks": list(BANKS),
            "triggered_at": "2022-09-09T04:00:00Z",
        },
        "drift": {
            "status": "healthy",
            "retrain_recommended": False,
            "can_promote": False,
            "max_feature_psi": 0.06,
            "score_drift_psi": 0.04,
            "participation_rate": 1.0,
            "rejection_rate": 0.02,
            "reasons": ["All drift metrics within warning threshold (PSI < 0.10)."],
        },
    }

    # 80 metadata-only audit events linking to the same smpl_ tokens
    audit_events: list[dict[str, Any]] = []
    block_specs = [
        ("1", "RAW_ACCOUNT_BLOCKED", "Blocked raw account field before leaving bank boundary.", "M4", "valid"),
        ("1", "EXACT_AMOUNT_BLOCKED", "Blocked exact transaction amount in Channel B sketch.", "M3", "valid"),
        ("1", "M5_DISABLED", "Rejected disabled M5 behaviour sketch.", "M5", "valid"),
        ("1", "UNKNOWN_FIELD_BLOCKED", "Blocked unallowlisted nested field in outbound payload.", "M4", "valid"),
        ("2", "REPLAY_NONCE_REJECTED", "Rejected replayed nonce at Gate 2 ingress check.", "M2", "valid"),
        ("2", "INVALID_SIGNATURE", "Rejected message with unverified Ed25519 signature.", "M4", "invalid"),
    ]
    for seq in range(1, 81):
        at_dt = BASE_TIME + timedelta(minutes=seq * 7)
        bank = BANKS[(seq - 1) % 4]
        tok = tokens[(seq - 1) % len(tokens)]["token"]
        if seq % 8 == 0:
            gate, rcode, rtext, mtype, sig = block_specs[(seq // 8) % len(block_specs)]
            outcome = "blocked"
            byte_len = 512 + (seq * 13) % 400
        else:
            mtype = ("M2", "M3", "M4", "M6", "M1")[seq % 5]
            gate = "1" if seq % 2 == 1 else "2"
            if mtype == "M1":
                gate = "none"
                sig = "not_checked"
                rcode = "M1_CHECKSUM_VERIFIED"
                rtext = f"Verified M1 global model checksum for {bank}."
                byte_len = 14800
            elif mtype == "M2":
                rcode = "M2_ACCEPTED"
                sig = "valid"
                rtext = f"Accepted clipped FedAvg model update from {bank}."
                byte_len = 28600
            elif mtype == "M6":
                gate = "none"
                sig = "not_checked"
                rcode = "M6_HINT_RELEASED"
                rtext = f"Also flagged at another bank: released k>=2 hint for {tok} to {bank}."
                byte_len = 384
            else:
                rcode = f"{mtype}_ACCEPTED"
                sig = "valid"
                rtext = f"Accepted tokenised {mtype} message for {tok} from {bank}."
                byte_len = 416 + (seq * 11) % 256
            outcome = "passed"
        audit_events.append(
            {
                "seq": seq,
                "at": at_dt.isoformat(),
                "bank": bank,
                "message_type": mtype,
                "gate": gate,
                "outcome": outcome,
                "reason_code": rcode,
                "reason_text": rtext,
                "signature": sig,
                "bytes": byte_len,
            }
        )

    return {
        "tokens": tokens,
        "edges": edges,
        "patterns": patterns,
        "alerts": alerts,
        "lifecycle": lifecycle,
        "audit_events": audit_events,
    }


def fused_high(idx: int) -> bool:
    return idx % 5 == 0 or idx % 7 == 0
