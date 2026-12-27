"""Page 4: Cross-Bank Intelligence (bound to cross_bank_intelligence.json & e6_graph_patterns.json)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.components.graph_viz import build_token_graph_figure
from frontend.components.live_demo import render_live_demo_cycle_widget
from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_page_artifact,
    render_artifact_status_banner,
    render_honest_claims_footer,
)
from frontend.state.rbac import enforce_page_rbac
from shared.schemas.artifacts import CrossBankArtifact


def render_cross_bank_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Cross-Bank Intelligence", layout="wide")
    except StreamlitAPIException:
        pass

    policy = enforce_page_rbac("cross_bank")
    st.title("Cross-Bank Intelligence (Channel B Token Graph)")

    try:
        loaded = load_page_artifact(4)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load cross-bank intelligence / E6 artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    data: CrossBankArtifact = loaded.data  # type: ignore[assignment]

    st.caption(
        "Baseline Channel B uses NetworkX rule-based pattern detectors over HMAC-tokenised accounts/entities "
        "(not a trained GNN). Hints are released only to submitting banks after k >= 2 distinct-bank corroboration."
    )

    rg = data.release_gate_summary
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Corroboration Threshold (k)", rg.get("k_threshold", 2))
    k2.metric("Hints Released (k >= 2)", rg.get("hints_released", 0))
    k3.metric("Suppressed (k < 2)", rg.get("hints_suppressed_k_lt_2", 0))
    k4.metric("Rate-Limit / Scope Blocks", rg.get("rate_limit_blocks", 0))

    st.subheader("Token-Labelled Neighbourhood Graph")
    fig_graph = build_token_graph_figure(data.nodes, data.edges)
    st.plotly_chart(fig_graph, use_container_width=True)

    st.subheader("Detected Cross-Bank Patterns & Release Status")
    if data.detected_patterns:
        st.dataframe(pd.DataFrame(data.detected_patterns), use_container_width=True, hide_index=True)

    st.subheader("E6 Pattern-Sidecar Evaluation Summary")
    e6 = data.e6_evaluation_summary
    c1, c2 = st.columns(2)
    c1.metric("Local-Only Graph Pattern Recall", f"{e6.get('local_only_pattern_recall', 'N/A')}")
    c2.metric("Channel B Token-Graph Pattern Recall", f"{e6.get('channel_b_token_graph_recall', 'N/A')}")
    if e6.get("notes"):
        st.caption(str(e6["notes"]))

    e6_detail = (loaded.extra_data or {}).get("e6_graph_patterns")
    if isinstance(e6_detail, dict):
        st.markdown(f"**E6 Matching Rule:** {e6_detail.get('matching_rule', '')}")
        cb_typ = e6_detail.get("channel_b", {}).get("per_typology", {})
        if cb_typ:
            rows = [{"typology": k, **v} for k, v in cb_typ.items()]
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    st.divider()
    render_live_demo_cycle_widget(policy, page_key="p4")
    render_honest_claims_footer(loaded.extra_data)


render_cross_bank_page()
