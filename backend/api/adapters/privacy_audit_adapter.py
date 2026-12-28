"""Adapters for /api/privacy, /api/privacy/firewall, /api/audit, and /api/quarantine."""

from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from backend.api.adapters.common import opt_float, opt_int, opt_str
from backend.api.deps import Scope
from backend.api.models.responses import (
    AuditEvent,
    AuditListData,
    BudgetCyclePoint,
    ChannelTrafficStats,
    FirewallReasonCount,
    PrivacyAttackResults,
    PrivacyBudgetBlock,
    PrivacyData,
    PrivacyFirewallData,
    PrivacyModeDescriptor,
    PrivacyUtilityPoint,
    SharedBoundaryPolicy,
)

SHARED_BOUNDARY = SharedBoundaryPolicy(
    shared=[
        "Clipped/noised FedAvg model updates with mode & sample policy metadata (M2, Channel A)",
        "Aggregated edge sketches: HMAC tokens, currency-aware amount bucket, coarse time bucket, count, key version, token period (M3, Channel B)",
        "Risk flag reports: HMAC token, namespace, risk band, coarse typology category, reporting period, expiry bucket (M4, Channel B)",
        "Cross-bank release hints M6 only after k >= 2 distinct banks report a token your bank submitted",
    ],
    never_shared=[
        "Raw account IDs or entity names (never alter account digits; HMAC stays inside each bank)",
        "Exact transaction amounts, exact timestamps, or transaction IDs",
        "Raw Is Laundering labels or SHAP / transaction feature rows",
        "Disabled M5 behaviour sketches (always blocked at Gate 1 and Gate 2)",
        "The bank HMAC key (hmac_v1.json) and Ed25519 signing private keys",
    ],
)


def adapt_privacy(raw_privacy: Mapping[str, Any], default_prevalence: Optional[float] = None) -> PrivacyData:
    active_mode = str(raw_privacy.get("active_mode", "P2")).upper()
    if active_mode not in ("P0", "P1", "P2", "P3"):
        active_mode = "P2"

    modes = [
        PrivacyModeDescriptor(
            mode="P0",
            label="Baseline (No DP, No SecAgg)",
            active=(active_mode == "P0"),
            privacy_unit="none",
            is_simulation=False,
            description="No-DP utility baseline. Never claim P0 is privacy-preserving.",
        ),
        PrivacyModeDescriptor(
            mode="P1",
            label="Client-Level Update Noise",
            active=(active_mode == "P1"),
            privacy_unit="participating_client",
            is_simulation=False,
            description="Gaussian update noise per participating bank client.",
        ),
        PrivacyModeDescriptor(
            mode="P2",
            label="Record-Level DP-SGD (Opacus)",
            active=(active_mode == "P2"),
            privacy_unit="transaction_record",
            is_simulation=False,
            description="Per-transaction gradient clipping + RDP accounting.",
        ),
        PrivacyModeDescriptor(
            mode="P3",
            label="Pairwise-Mask Secure Aggregation (Simulation)",
            active=(active_mode == "P3"),
            privacy_unit="aggregate_only_view_simulation",
            is_simulation=True,
            description="Prototype simulation only (no production key ceremony or dropout recovery).",
        ),
    ]

    rec = raw_privacy.get("record_level_dp") or {}
    cli = raw_privacy.get("client_level_dp") or {}
    mia = raw_privacy.get("mia_results") or {}
    tok = raw_privacy.get("token_linkage_results") or {}

    curve: list[PrivacyUtilityPoint] = []
    for pt in raw_privacy.get("privacy_utility_curve") or []:
        if not isinstance(pt, Mapping):
            continue
        mode = str(pt.get("mode", "P2"))
        unit = opt_str(pt.get("privacy_unit")) or (
            "none" if mode == "P0" else ("participating_client" if mode == "P1" else "transaction_record")
        )
        curve.append(
            PrivacyUtilityPoint(
                mode=mode,
                privacy_unit=unit,
                epsilon=opt_float(pt.get("epsilon")),
                delta=opt_float(pt.get("delta")),
                accountant=opt_str(pt.get("accountant")),
                pr_auc=opt_float(pt.get("pr_auc")),
                recall_at_fpr=opt_float(pt.get("recall_at_fpr")),
                prevalence=opt_float(pt.get("prevalence")) or default_prevalence,
            )
        )

    def _cycle_points(block: Mapping[str, Any], unit: str) -> list[BudgetCyclePoint]:
        out: list[BudgetCyclePoint] = []
        for cp in block.get("cumulative_by_cycle") or []:
            if isinstance(cp, Mapping):
                out.append(
                    BudgetCyclePoint(
                        cycle_id=int(cp.get("cycle_id", 0)),
                        cumulative_epsilon=opt_float(cp.get("cumulative_epsilon", cp.get("epsilon"))),
                        delta=opt_float(cp.get("delta")) or opt_float(block.get("delta")),
                        privacy_unit=unit,
                    )
                )
        return out

    return PrivacyData(
        active_mode=active_mode,  # type: ignore[arg-type]
        modes=modes,
        record_level_dp=PrivacyBudgetBlock(
            mechanism=str(rec.get("mechanism", "Opacus DP-SGD")),
            privacy_unit="transaction_record",
            epsilon=opt_float(rec.get("epsilon")),
            delta=opt_float(rec.get("delta")),
            accountant=opt_str(rec.get("accountant")),
            noise_multiplier=opt_float(rec.get("noise_multiplier")),
            max_grad_norm=opt_float(rec.get("max_grad_norm")),
            sample_rate=opt_float(rec.get("sample_rate")),
            steps_or_rounds=opt_int(rec.get("steps_or_rounds")),
            cumulative_by_cycle=_cycle_points(rec, "transaction_record"),
            composition_period=opt_str(rec.get("composition_period")),
            notes=opt_str(rec.get("notes")),
        ),
        client_level_dp=PrivacyBudgetBlock(
            mechanism=str(cli.get("mechanism", "Gaussian Update Noise (P1)")),
            privacy_unit="participating_client",
            epsilon=opt_float(cli.get("epsilon")),
            delta=opt_float(cli.get("delta")),
            accountant=opt_str(cli.get("accountant")),
            noise_multiplier=opt_float(cli.get("noise_multiplier")),
            max_grad_norm=opt_float(cli.get("max_grad_norm")),
            sample_rate=opt_float(cli.get("sample_rate")),
            steps_or_rounds=opt_int(cli.get("steps_or_rounds")),
            cumulative_by_cycle=_cycle_points(cli, "participating_client"),
            composition_period=opt_str(cli.get("composition_period")),
            notes=opt_str(cli.get("notes")),
        ),
        boundary_policy=SHARED_BOUNDARY,
        attack_results=PrivacyAttackResults(
            p0_mia_auc=opt_float(mia.get("p0_mia_auc")),
            p2_mia_auc=opt_float(mia.get("p2_mia_auc")),
            overfit_stress_mia_auc=opt_float(mia.get("overfit_stress_mia_auc")),
            token_linkage_attack_success=opt_float(tok.get("baseline_attack_success")),
            token_linkage_with_key_success=opt_float(tok.get("with_key_attack_success")),
            token_linkage_without_key_success=opt_float(tok.get("without_key_attack_success")),
            notes=opt_str(tok.get("notes")),
        ),
        privacy_utility_curve=curve,
    )


def _normalize_audit_event(raw: Mapping[str, Any], seq: int) -> AuditEvent:
    bank = str(raw.get("bank") or raw.get("sender_bank_id") or "server")
    raw_gate = str(raw.get("gate", "none")).lower()
    if raw_gate in ("1", "gate1") or "egress" in raw_gate:
        gate = "1"
    elif raw_gate in ("2", "gate2") or "ingress" in raw_gate:
        gate = "2"
    else:
        gate = "none"

    raw_outcome = str(raw.get("outcome", "info")).lower()
    if raw_outcome in ("passed", "accepted"):
        outcome = "passed"
    elif raw_outcome in ("blocked", "rejected"):
        outcome = "blocked"
    else:
        outcome = "info"

    reason_code = str(raw.get("reason_code") or raw.get("rule_violated") or ("ACCEPTED" if outcome == "passed" else "INFO"))
    reason_text = str(raw.get("reason_text") or raw.get("reason") or f"{reason_code} for {bank}.")
    sig_raw = str(raw.get("signature", "not_checked")).lower()
    if sig_raw not in ("valid", "invalid", "not_checked"):
        sig_raw = "valid" if (gate == "2" and reason_code != "INVALID_SIGNATURE") else "not_checked"

    at_raw = raw.get("at") or raw.get("timestamp")
    try:
        at_dt = datetime.fromisoformat(str(at_raw).replace("Z", "+00:00")) if at_raw else datetime.now(timezone.utc)
    except ValueError:
        at_dt = datetime.now(timezone.utc)

    return AuditEvent(
        seq=opt_int(raw.get("seq")) or seq,
        at=at_dt,
        bank=bank,
        message_type=opt_str(raw.get("message_type")),
        gate=gate,  # type: ignore[arg-type]
        outcome=outcome,  # type: ignore[arg-type]
        reason_code=reason_code,
        reason_text=reason_text,
        signature=sig_raw,  # type: ignore[arg-type]
        bytes=int(raw.get("bytes", raw.get("payload_bytes", 0)) or 0),
    )


def adapt_audit_events(
    raw_events: list[dict[str, Any]],
    scope: Scope,
    *,
    quarantine_only: bool = False,
    bank: Optional[str] = None,
    gate: Optional[str] = None,
    outcome: Optional[str] = None,
    message_type: Optional[str] = None,
    reason: Optional[str] = None,
    seq_min: Optional[int] = None,
    seq_max: Optional[int] = None,
    page: int = 1,
    page_size: int = 50,
) -> AuditListData:
    scoped: list[AuditEvent] = []
    reason_q = reason.strip().lower() if reason else None
    for idx, raw in enumerate(raw_events, start=1):
        if not isinstance(raw, Mapping):
            continue
        ev = _normalize_audit_event(raw, seq=idx)
        # Strict RBAC scope applied BEFORE any user-supplied filters
        if not scope.can_view_all_bank_audit and ev.bank != scope.bank_id:
            continue
        if quarantine_only and ev.outcome != "blocked":
            continue
        if bank and ev.bank != bank:
            continue
        if gate and ev.gate != gate:
            continue
        if outcome and ev.outcome != outcome:
            continue
        if message_type and ev.message_type != message_type:
            continue
        if reason_q and reason_q not in ev.reason_code.lower() and reason_q not in ev.reason_text.lower():
            continue
        if seq_min is not None and ev.seq < seq_min:
            continue
        if seq_max is not None and ev.seq > seq_max:
            continue
        scoped.append(ev)

    scoped.sort(key=lambda e: e.seq, reverse=True)
    total_items = len(scoped)
    total_pages = max(1, math.ceil(total_items / page_size)) if total_items else 0
    start = (page - 1) * page_size
    return AuditListData(
        items=scoped[start : start + page_size],
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
    )


def adapt_privacy_firewall(
    raw_privacy: Mapping[str, Any],
    raw_events: list[dict[str, Any]],
    scope: Scope,
) -> PrivacyFirewallData:
    counts: Counter[tuple[str, str]] = Counter()
    ch_a_msg = ch_a_bytes = ch_b_msg = ch_b_bytes = 0
    g1_passed = g1_blocked = g2_passed = g2_blocked = quarantine_count = 0
    by_bank: dict[str, dict[str, int]] = {}

    for idx, raw in enumerate(raw_events, start=1):
        if not isinstance(raw, Mapping):
            continue
        ev = _normalize_audit_event(raw, seq=idx)
        if not scope.can_view_all_bank_audit and ev.bank != scope.bank_id:
            continue
        if ev.bank not in by_bank:
            by_bank[ev.bank] = {"passed": 0, "blocked": 0}
        if ev.outcome == "passed":
            by_bank[ev.bank]["passed"] += 1
        elif ev.outcome == "blocked":
            by_bank[ev.bank]["blocked"] += 1
            quarantine_count += 1

        if ev.gate == "1":
            if ev.outcome == "passed":
                g1_passed += 1
            elif ev.outcome == "blocked":
                g1_blocked += 1
        elif ev.gate == "2":
            if ev.outcome == "passed":
                g2_passed += 1
            elif ev.outcome == "blocked":
                g2_blocked += 1

        if ev.message_type in ("M1", "M2"):
            ch_a_msg += 1
            ch_a_bytes += ev.bytes
        elif ev.message_type in ("M3", "M4", "M6"):
            ch_b_msg += 1
            ch_b_bytes += ev.bytes
        if ev.outcome == "blocked":
            g = "2" if ev.gate == "2" else "1"
            counts[(g, ev.reason_code)] += 1

    # Fallback to mock aggregate rejection counts only when central role and audit log had no blocked entries
    if not counts and not scope.is_bank_role and isinstance(raw_privacy.get("egress_rejections"), Mapping):
        for code, cnt in raw_privacy["egress_rejections"].items():
            if isinstance(cnt, int) and cnt > 0:
                counts[("1", str(code))] += cnt
                g1_blocked += cnt
                quarantine_count += cnt

    raw_traffic = raw_privacy.get("channel_traffic") or {}
    if not scope.is_bank_role and isinstance(raw_traffic, Mapping) and ch_a_msg == 0 and ch_b_msg == 0:
        ch_a_msg = int(raw_traffic.get("channel_a_messages", 0) or 0)
        ch_a_bytes = int(raw_traffic.get("channel_a_bytes", 0) or 0)
        ch_b_msg = int(raw_traffic.get("channel_b_messages", 0) or 0)
        ch_b_bytes = int(raw_traffic.get("channel_b_bytes", 0) or 0)

    items = [
        FirewallReasonCount(gate=g, reason_code=code, count=cnt)  # type: ignore[arg-type]
        for (g, code), cnt in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    ]

    return PrivacyFirewallData(
        total_blocked=sum(i.count for i in items),
        gate1_passed=g1_passed,
        gate1_blocked=g1_blocked,
        gate2_passed=g2_passed,
        gate2_blocked=g2_blocked,
        quarantine_count=quarantine_count,
        by_bank=by_bank,
        by_gate_and_reason=items,
        channel_traffic=ChannelTrafficStats(
            channel_a_messages=ch_a_msg,
            channel_a_bytes=ch_a_bytes,
            channel_b_messages=ch_b_msg,
            channel_b_bytes=ch_b_bytes,
        ),
    )
