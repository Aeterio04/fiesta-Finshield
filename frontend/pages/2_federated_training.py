"""Page 2: Federated Training & MLOps Lifecycle (bound to mlops_lifecycle.json & E2)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.components.charts import build_per_bank_bars, build_pr_auc_curve
from frontend.components.live_demo import render_live_demo_cycle_widget
from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_bound_experiment_section,
    load_page_artifact,
    render_artifact_status_banner,
    render_honest_claims_footer,
    render_section_binding_badge,
)
from frontend.state.rbac import enforce_page_rbac, filter_bank_records
from shared.schemas.artifacts import FederatedTrainingArtifact, OverviewArtifact


def _try_get_val_prevalence() -> tuple[Optional[float], dict[str, float]]:
    try:
        ov_loaded = load_page_artifact(1)
        ov: OverviewArtifact = ov_loaded.data  # type: ignore[assignment]
        val_info = ov.split_summary.get("val", {})
        global_prev = float(val_info["prevalence"]) if isinstance(val_info, dict) and val_info.get("prevalence") is not None else None
        bank_prev = {b.bank_id: float(b.prevalence_val) for b in ov.banks}
        return global_prev, bank_prev
    except Exception:
        return None, {}


def render_federated_training_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Federated Training", layout="wide")
    except StreamlitAPIException:
        pass

    policy = enforce_page_rbac("federated_training")
    st.title("Federated Training & MLOps Lifecycle")

    try:
        loaded = load_page_artifact(2)
        e2_section = load_bound_experiment_section("e2_federated_uplift.json", "E2 Federated Uplift", loaded)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load live MLOps lifecycle / E2 artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    render_section_binding_badge(e2_section)
    data: FederatedTrainingArtifact = loaded.data  # type: ignore[assignment]
    e2_data = e2_section.data
    val_prev, bank_prev = _try_get_val_prevalence()

    c1, c2, c3 = st.columns(3)
    c1.metric("Active Registry Alias", e2_data.get("active_alias", data.active_alias))
    c2.metric("Active Global Version", e2_data.get("active_version", data.active_version))
    c3.metric("Rollback Candidate", e2_data.get("rollback_candidate_version", data.rollback_candidate_version) or "None")

    st.subheader("Outer 2-Simulated-Day Refresh Cycles")
    outer_cycles = e2_data.get("outer_cycles") or data.outer_cycles
    if outer_cycles:
        st.dataframe(pd.DataFrame(outer_cycles), use_container_width=True, hide_index=True)

    st.subheader("Inner FedAvg Progression & Aggregation Strategy")
    strategy_view = st.radio(
        "Aggregation Strategy View",
        options=["Vanilla FedAvg", "Trust-Aware (Clipped Median/MAD + Cosine)"],
        horizontal=True,
        key="agg_strategy_toggle",
    )

    comp = e2_data.get("aggregation_comparison") or data.aggregation_comparison
    m1, m2, m3 = st.columns(3)
    m1.metric("Vanilla FedAvg PR-AUC", f"{comp.get('vanilla_fedavg_pr_auc', 'N/A')}")
    m2.metric("Trust-Aware PR-AUC", f"{comp.get('trust_aware_pr_auc', 'N/A')}")
    m3.metric("Honest Client False-Penalty Rate", f"{comp.get('honest_false_penalty_rate', 'N/A')}")

    round_metrics = e2_data.get("round_metrics", data.round_metrics)
    if strategy_view.startswith("Trust-Aware"):
        st.caption(
            "Note: Separate trust-aware per-round curve is not stored in this artifact; "
            "showing the baseline `round_metrics` series alongside the aggregate comparison above."
        )
    fig_rounds = build_pr_auc_curve(
        round_metrics,
        positive_prevalence=val_prev,
        title="Inner Round Validation PR-AUC (baseline round_metrics)",
    )
    st.plotly_chart(fig_rounds, use_container_width=True)

    st.subheader("Per-Bank Validation Metrics")
    raw_per_bank = e2_data.get("per_bank_metrics", data.per_bank_metrics)
    scoped_bank_metrics = filter_bank_records(policy.role, list(raw_per_bank), bank_key="bank_id")
    if scoped_bank_metrics:
        scoped_prev = {
            row["bank_id"]: bank_prev[row["bank_id"]]
            for row in scoped_bank_metrics
            if row.get("bank_id") in bank_prev
        }
        fig_banks = build_per_bank_bars(
            scoped_bank_metrics,
            bank_prevalence=scoped_prev if scoped_prev else None,
            title="Per-Bank Validation Metrics (PR-AUC, Recall@FPR, FPR)",
        )
        st.plotly_chart(fig_banks, use_container_width=True)
        st.dataframe(pd.DataFrame(scoped_bank_metrics), use_container_width=True, hide_index=True)

    st.subheader("Model Registry Lineage")
    lineage_rows = e2_data.get("registry_versions") or data.registry_versions
    if lineage_rows:
        st.dataframe(pd.DataFrame(lineage_rows), use_container_width=True, hide_index=True)

    drills = (loaded.extra_data or {}).get("injected_drills")
    if drills:
        st.subheader("Injected MLOps Resilience Drills (INJECTED_DRILL)")
        st.info("Entries below are intentional fault-injection drills for rejection & rollback verification.")
        st.json(drills)

    st.divider()
    render_live_demo_cycle_widget(policy, page_key="p2")
    render_honest_claims_footer(loaded.extra_data)


render_federated_training_page()
