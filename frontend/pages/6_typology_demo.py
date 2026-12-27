"""Page 6: Held-Out Typology Demonstration (E7: MLP-only vs Graph-only vs Fusion)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_page_artifact,
    render_artifact_status_banner,
    render_honest_claims_footer,
)
from frontend.state.rbac import enforce_page_rbac
from shared.schemas.artifacts import TypologyDemoArtifact


def render_typology_demo_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Held-Out Typology Demo", layout="wide")
    except StreamlitAPIException:
        pass

    enforce_page_rbac("typology_demo")
    st.title("E7 Held-Out Typology Transfer Demonstration")

    try:
        loaded = load_page_artifact(6)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load typology demo artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    data: TypologyDemoArtifact = loaded.data  # type: ignore[assignment]

    latest_round = max((r.get("round", 0) for r in data.round_results), default=0)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Held-Out Typology", data.held_out_typology)
    k2.metric("Seeding Bank", data.seeding_bank_id)
    k3.metric("Outer MLOps Cycle", data.outer_cycle)
    k4.metric("Latest FL Round", latest_round)

    # Separate MLP-only, Graph-only, and Fusion recall curves
    st.subheader("Separate Detection Recall Curves: MLP-Only vs. Graph-Only vs. Fusion")
    if data.round_results:
        rounds = [r["round"] for r in data.round_results]
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(x=rounds, y=[r["mlp_only_recall"] for r in data.round_results], mode="lines+markers", name="Global MLP-Only Recall")
        )
        fig.add_trace(
            go.Scatter(x=rounds, y=[r["graph_only_recall"] for r in data.round_results], mode="lines+markers", name="Graph-Only Detector Recall")
        )
        fig.add_trace(
            go.Scatter(x=rounds, y=[r["fusion_recall"] for r in data.round_results], mode="lines+markers", name="Combined Fusion Recall")
        )
        fig.update_layout(
            title=f"Held-Out Typology ({data.held_out_typology}) Recall Across Federated Rounds",
            xaxis_title="Inner Federated Round",
            yaxis_title="Recall on Target Held-Out Typology",
            yaxis={"range": [0, 1]},
        )
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(pd.DataFrame(data.round_results), use_container_width=True, hide_index=True)

    st.subheader("Comparison Summary (vs. Local-Only Control)")
    comp = data.comparison_summary
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Local-Only Control Recall", f"{comp.get('local_only_control_recall', 'N/A')}")
    c2.metric("MLP-Only Final Recall", f"{comp.get('mlp_only_final_recall', 'N/A')}")
    c3.metric("Graph-Only Final Recall", f"{comp.get('graph_only_final_recall', 'N/A')}")
    c4.metric("Combined Fusion Final Recall", f"{comp.get('fusion_final_recall', 'N/A')}")
    if comp.get("notes"):
        st.caption(str(comp["notes"]))
    render_honest_claims_footer(loaded.extra_data)


render_typology_demo_page()
