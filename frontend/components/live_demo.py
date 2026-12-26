"""Shared live demo trigger UI widget for Pages 2 and 4 (Consortium Operator only)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.state.rbac import RolePolicy

try:
    from backend.orchestrator.demo_trigger import DemoCycleResult, run_demo_cycle
    _DEMO_TRIGGER_AVAILABLE = True
except Exception:
    DemoCycleResult = object  # type: ignore[misc, assignment]
    run_demo_cycle = None  # type: ignore[assignment]
    _DEMO_TRIGGER_AVAILABLE = False


def render_live_demo_cycle_widget(policy: RolePolicy, page_key: str) -> None:
    """Render 'Run Live Federated & Graph Cycle' button with RBAC & double-click guard."""
    st.subheader("Live Deterministic Federated & Graph Cycle Trigger")
    is_operator = policy.role == "Consortium Operator"
    lock_key = f"demo_running_{page_key}"
    result_key = "last_demo_cycle_result"

    if lock_key not in st.session_state:
        st.session_state[lock_key] = False

    if not _DEMO_TRIGGER_AVAILABLE:
        st.warning("Live cycle trigger unavailable until the `backend` branch is merged with `frontend`.")
    elif not is_operator:
        st.info("Live trigger disabled: switch Demo Role to `Consortium Operator` to run a live cycle.")

    clicked = st.button(
        "Run Live Federated & Graph Cycle",
        key=f"btn_live_demo_{page_key}",
        disabled=(not _DEMO_TRIGGER_AVAILABLE) or (not is_operator) or bool(st.session_state[lock_key]),
        help="Runs 2 isolated FedAvg rounds, 1 raw-field Gate 1 block, 1 k>=2 release, and 1 gate check (<15s, never mutates production).",
    )

    if clicked and _DEMO_TRIGGER_AVAILABLE and is_operator and not st.session_state[lock_key]:
        st.session_state[lock_key] = True
        try:
            res = run_demo_cycle()
            st.session_state[result_key] = res
        finally:
            st.session_state[lock_key] = False

    res_obj = st.session_state.get(result_key)
    if _DEMO_TRIGGER_AVAILABLE and isinstance(res_obj, DemoCycleResult):
        st.success(
            f"Live Cycle `{res_obj.run_id}` completed in **{res_obj.duration_seconds:.3f}s** "
            f"| Production alias untouched: `{res_obj.production_alias_untouched}`"
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Inner Rounds", res_obj.rounds_completed)
        c2.metric("Gate 1 Egress Block", res_obj.egress_block_rule)
        c3.metric("Channel B Release", f"{res_obj.k_release_status} ({res_obj.corroboration_band})")
        c4.metric("Promotion Gate", res_obj.gate_decision.upper())

        with st.expander("Live Run Metadata: Firewall Rejections, Gate Checks & Audit Log"):
            st.markdown("**Gate 1 Firewall Rejections (Metadata Only)**")
            if res_obj.firewall_rejections:
                st.dataframe(pd.DataFrame(res_obj.firewall_rejections), use_container_width=True, hide_index=True)
            st.markdown("**Promotion Gate Checks**")
            st.dataframe(pd.DataFrame(res_obj.gate_checks_summary), use_container_width=True, hide_index=True)
            st.markdown("**Security Audit Entries (Metadata Only — Zero Raw IDs)**")
            st.dataframe(pd.DataFrame(res_obj.audit_entries), use_container_width=True, hide_index=True)
