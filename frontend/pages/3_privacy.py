"""Page 3: Privacy Accounting, MIA, and Egress Audit (bound to E3 privacy-utility)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.components.charts import build_privacy_utility_curve
from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_bound_experiment_section,
    load_page_artifact,
    render_artifact_status_banner,
    render_honest_claims_footer,
    render_section_binding_badge,
)
from frontend.state.rbac import enforce_page_rbac
from shared.schemas.artifacts import OverviewArtifact, PrivacyArtifact


def _try_get_val_prevalence() -> Optional[float]:
    try:
        ov_loaded = load_page_artifact(1)
        ov: OverviewArtifact = ov_loaded.data  # type: ignore[assignment]
        val_info = ov.split_summary.get("val", {})
        if isinstance(val_info, dict) and val_info.get("prevalence") is not None:
            return float(val_info["prevalence"])
    except Exception:
        pass
    return None


def render_privacy_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Privacy & Security Audit", layout="wide")
    except StreamlitAPIException:
        pass

    enforce_page_rbac("privacy")
    st.title("Privacy Accounting & Egress Security Audit")

    try:
        loaded = load_page_artifact(3)
        e3_section = load_bound_experiment_section("e3_privacy_utility.json", "E3 Privacy-Utility Curve", loaded)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load live privacy / E3 artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    render_section_binding_badge(e3_section)
    data: PrivacyArtifact = loaded.data  # type: ignore[assignment]
    e3_data = e3_section.data
    val_prev = _try_get_val_prevalence()

    st.metric("Active Privacy Mode", e3_data.get("active_mode", data.active_mode))
    st.caption(
        "Honest-claim policy (PRD 8.10): Differential privacy guarantees apply strictly to the declared "
        "mechanism, privacy unit, delta, and cumulative accountant. Record-level transaction DP is NOT entity-level DP."
    )

    st.subheader("Differential Privacy Accounting (Reported Separately by Privacy Unit)")
    col_rec, col_cli = st.columns(2)

    rec = e3_data.get("record_level_dp") or data.record_level_dp
    with col_rec:
        st.markdown("#### Record-Level DP (P2: Opacus DP-SGD)")
        rec_eps = rec.get("epsilon")
        st.metric("Record-Level Epsilon (ε)", f"{rec_eps}" if rec_eps is not None else "N/A (not active)")
        st.json(
            {
                "mechanism": rec.get("mechanism", "N/A"),
                "privacy_unit": rec.get("privacy_unit", "N/A"),
                "delta": rec.get("delta", "N/A"),
                "accountant": rec.get("accountant", "N/A"),
                "noise_multiplier": rec.get("noise_multiplier", "not provided"),
                "max_grad_norm": rec.get("max_grad_norm", "not provided"),
                "sample_rate": rec.get("sample_rate", "not provided"),
                "composition_period": rec.get("composition_period", "not provided"),
            }
        )

    cli = e3_data.get("client_level_dp") or data.client_level_dp
    with col_cli:
        st.markdown("#### Client-Level DP (P1: Update Noise)")
        cli_eps = cli.get("epsilon")
        st.metric("Client-Level Epsilon (ε)", f"{cli_eps}" if cli_eps is not None else "N/A (not active)")
        st.json(
            {
                "mechanism": cli.get("mechanism", "N/A"),
                "privacy_unit": cli.get("privacy_unit", "N/A"),
                "delta": cli.get("delta", "N/A"),
                "accountant": cli.get("accountant", "N/A"),
                "notes": cli.get("notes", ""),
            }
        )

    st.subheader("Privacy-Utility Trade-off Curve")
    curve = e3_data.get("privacy_utility_curve", data.privacy_utility_curve)
    fig_pu = build_privacy_utility_curve(
        curve,
        privacy_unit=str(rec.get("privacy_unit", "transaction_record")),
        positive_prevalence=val_prev,
    )
    st.plotly_chart(fig_pu, use_container_width=True)

    st.subheader("Empirical Privacy Risk: MIA & Token Linkage")
    mia = e3_data.get("mia_results") or data.mia_results
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("P0 (No DP) MIA AUC", f"{mia.get('p0_mia_auc', 'N/A')}")
    m2.metric("P2 (DP-SGD) MIA AUC", f"{mia.get('p2_mia_auc', 'N/A')}")
    m3.metric("Overfit Stress-Test MIA AUC", f"{mia.get('overfit_stress_mia_auc', 'N/A')}")
    tok_link = e3_data.get("token_linkage_results") or data.token_linkage_results
    m4.metric("Token Linkage Attack Success", f"{tok_link.get('baseline_attack_success', 'N/A')}")

    st.subheader("Egress Firewall Rejections & Channel Traffic")
    c_rej, c_traf = st.columns(2)
    egress_rej = e3_data.get("egress_rejections") or data.egress_rejections
    with c_rej:
        st.markdown("**Gate 1 Egress Rejection Counts (Metadata Only)**")
        if egress_rej:
            rej_df = pd.DataFrame([{"rule": k, "count": v} for k, v in egress_rej.items()])
            fig_rej = go.Figure(go.Bar(x=rej_df["rule"], y=rej_df["count"], name="Rejections"))
            fig_rej.update_layout(xaxis_title="Violated Rule", yaxis_title="Rejected Count")
            st.plotly_chart(fig_rej, use_container_width=True)

    traf = e3_data.get("channel_traffic") or data.channel_traffic
    with c_traf:
        st.markdown("**Channel A / Channel B Traffic Volume**")
        t_rows = [
            {"channel": "Channel A (FL Model Updates)", "messages": traf.get("channel_a_messages", 0), "bytes": traf.get("channel_a_bytes", 0)},
            {"channel": "Channel B (Token Edges & Flags)", "messages": traf.get("channel_b_messages", 0), "bytes": traf.get("channel_b_bytes", 0)},
        ]
        st.dataframe(pd.DataFrame(t_rows), use_container_width=True, hide_index=True)

    render_honest_claims_footer(loaded.extra_data)


render_privacy_page()
