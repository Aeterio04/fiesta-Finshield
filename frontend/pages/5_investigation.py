"""Page 5: Investigator Workbench (bank-scoped alerts, scores, XGBoost-only SHAP, versions)."""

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
from frontend.state.rbac import enforce_page_rbac, filter_bank_records
from shared.schemas.artifacts import InvestigationArtifact


def render_investigation_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Investigation", layout="wide")
    except StreamlitAPIException:
        pass

    policy = enforce_page_rbac("investigation")
    st.title("Investigator Alert Workbench")

    try:
        loaded = load_page_artifact(5)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load investigation artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    data: InvestigationArtifact = loaded.data  # type: ignore[assignment]

    # Bank Investigator sees ONLY their own bank's alerts; central views see pseudonymous summaries only
    scoped_alerts = filter_bank_records(policy.role, list(data.alerts), bank_key="bank_id")
    if policy.scoped_bank_id is not None:
        st.info(f"Investigator alert scope strictly restricted to `{policy.scoped_bank_id}`.")
    else:
        st.info("Central view: pseudonymous tokenised alerts only (no cross-bank raw account resolution).")

    if not scoped_alerts:
        st.warning(f"No alerts available for role `{policy.role}` in the loaded artifact.")
        render_honest_claims_footer(loaded.extra_data)
        return

    alert_ids = [str(a.get("alert_id", f"alert-{idx}")) for idx, a in enumerate(scoped_alerts)]
    selected_id = st.selectbox("Select Alert", options=alert_ids, key="selected_alert_id")
    alert = next(a for idx, a in enumerate(scoped_alerts) if str(a.get("alert_id", f"alert-{idx}")) == selected_id)

    # Risk Scores Breakdown
    st.subheader(f"Alert `{alert.get('alert_id')}` — Token `{alert.get('token')}` ({alert.get('bank_id')})")
    s1, s2, s3, s4, s5 = st.columns(5)
    s1.metric("Fused Risk Score", f"{alert.get('fused_risk_score', 'N/A')}")
    s2.metric("Local XGBoost Score", f"{alert.get('local_xgboost_score', 'N/A')}")
    s3.metric("Global MLP Score", f"{alert.get('global_mlp_score', 'N/A')}")
    s4.metric("Graph Feature Score", f"{alert.get('graph_feature_score', 'N/A')}")
    s5.metric("Ring Score (0–100)", f"{alert.get('ring_score', 'N/A')}")

    # Top-5 SHAP clearly labelled as XGBoost only
    c_shap, c_meta = st.columns(2)
    with c_shap:
        st.subheader("Top-5 SHAP Reasons (XGBoost only)")
        st.caption(
            alert.get(
                "shap_scope_note",
                "XGBoost only: Local TreeExplainer contributions for s_local (not full-fusion SHAP).",
            )
        )
        shap_rows = alert.get("top_5_shap_reasons", [])
        if shap_rows:
            sdf = pd.DataFrame(shap_rows)
            fig_shap = go.Figure(
                go.Bar(x=sdf["shap_value"], y=sdf["feature"], orientation="h", name="SHAP (XGBoost only)")
            )
            fig_shap.update_layout(
                title="Local XGBoost TreeExplainer Contributions (XGBoost only)",
                xaxis_title="SHAP Value",
                yaxis={"autorange": "reversed"},
            )
            st.plotly_chart(fig_shap, use_container_width=True)

    with c_meta:
        st.subheader("Token Neighbourhood & Coarse Timeline")
        st.markdown(f"**Coarse Time Bucket:** `{alert.get('time_bucket', 'N/A')}`")
        st.markdown("**Token Neighbourhood (Zero Raw IDs):**")
        st.write(alert.get("neighbourhood_tokens", []))

        st.subheader("Model & Schema Versions")
        st.json(alert.get("versions", {}))

    st.caption(
        "Advisory priority signal only (PRD Section 16): FinShield does not issue legal findings or autonomously freeze accounts."
    )
    render_honest_claims_footer(loaded.extra_data)


render_investigation_page()
