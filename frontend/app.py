"""FinShield Streamlit Dashboard Entrypoint (Pages 1-6 + Demo Role Switch)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.state.rbac import enforce_page_rbac


def main() -> None:
    try:
        st.set_page_config(
            page_title="FinShield AML Consortium",
            page_icon="🛡️",
            layout="wide",
        )
    except StreamlitAPIException:
        pass

    policy = enforce_page_rbac("home")

    st.title("FinShield — Privacy-Preserving Collaborative AML Intelligence")
    st.caption(
        "Simulated 4-bank consortium on synthetic IBM AML-Data HI-Small. "
        "Dashboard displays approved aggregate and pseudonymous outputs only."
    )

    st.info(
        f"**Active Demo Context:** `{policy.role}` — {policy.description} "
        "*(Demo Role Switch only; not production authentication.)*"
    )

    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("1. Consortium Overview")
        st.write("4-bank status, split prevalence, E1 baseline binding, active Global MLP, and alerts.")
        st.page_link("pages/1_overview.py", label="Open Overview", icon="📊")
    with c2:
        st.subheader("2. Federated Training & MLOps")
        st.write("Outer cycles, E2 FedAvg curves, vanilla vs. trust-aware, lineage, and rollback status.")
        st.page_link("pages/2_federated_training.py", label="Open Federated Training", icon="🔄")
    with c3:
        st.subheader("3. Privacy & Security Audit")
        st.write("Active P0–P3 mode, separate record/client epsilon, E3 privacy-utility, MIA AUC, egress.")
        st.page_link("pages/3_privacy.py", label="Open Privacy & Audit", icon="🔒")

    c4, c5, c6 = st.columns(3)
    with c4:
        st.subheader("4. Cross-Bank Intelligence")
        st.write("Channel B token graph, detected pattern types, ring score, k >= 2 release, E6 summary.")
        st.page_link("pages/4_cross_bank_intelligence.py", label="Open Cross-Bank Graph", icon="🕸️")
    with c5:
        st.subheader("5. Investigator Workbench")
        st.write("Bank-scoped alerts, fused/local/global/graph scores, top-5 XGBoost SHAP, timeline.")
        st.page_link("pages/5_investigation.py", label="Open Investigation", icon="🔍")
    with c6:
        st.subheader("6. Held-Out Typology Demo")
        st.write("E7 held-out typology transfer: MLP-only vs. Graph-only vs. Fusion recall curves.")
        st.page_link("pages/6_typology_demo.py", label="Open Typology Demo", icon="🧪")

    st.divider()
    st.markdown(
        "**Data-Boundary Invariants:** Raw transaction rows, account numbers, synthetic Entity IDs, and local "
        "labels remain inside each bank. No role on this central dashboard can resolve another bank's raw identifiers."
    )


if __name__ == "__main__":
    main()
