"""Page 1: Consortium Overview (4-bank status, split prevalence, E1 baselines, alerts)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from frontend.state.artifact_loader import (
    ArtifactLoadError,
    load_bound_experiment_section,
    load_page_artifact,
    render_artifact_status_banner,
    render_honest_claims_footer,
    render_section_binding_badge,
)
from frontend.state.rbac import can_resolve_bank_raw_ids, enforce_page_rbac, filter_bank_records
from shared.schemas.artifacts import OverviewArtifact


def render_overview_page() -> None:
    try:
        st.set_page_config(page_title="FinShield | Overview", layout="wide")
    except StreamlitAPIException:
        pass

    policy = enforce_page_rbac("overview")
    st.title("Consortium Overview")

    try:
        loaded = load_page_artifact(1)
        e1_section = load_bound_experiment_section("e1_baselines.json", "E1 Local Baselines", loaded)
    except ArtifactLoadError as exc:
        st.error(f"Failed to load live overview/E1 artifact: {exc}")
        st.stop()
        return

    render_artifact_status_banner(loaded)
    data: OverviewArtifact = loaded.data  # type: ignore[assignment]

    st.caption(f"Dataset: **{data.dataset_name}** | Latest FL Job: `{data.latest_federated_job_id}`")

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Active Global MLP", data.active_global_model_version)
    k2.metric("Total Open Alerts (Consortium)", data.alert_counts.get("total_open", 0))
    k3.metric("Critical Alerts", data.alert_counts.get("critical", 0))
    k4.metric("High Alerts", data.alert_counts.get("high", 0))
    k5.metric("Medium Alerts", data.alert_counts.get("medium", 0))

    if policy.scoped_bank_id is not None:
        st.caption(
            f"Note: Alert summary counts above are consortium-level aggregates; "
            f"bank-level tables below are scoped to `{policy.scoped_bank_id}`."
        )

    st.subheader("Chronological Split & Positive Prevalence")
    split_rows = []
    for split_name in ("train", "val", "test"):
        info = data.split_summary.get(split_name)
        if isinstance(info, dict):
            prev = info.get("prevalence")
            split_rows.append(
                {
                    "split": split_name,
                    "window": info.get("window", "N/A"),
                    "rows": info.get("rows", "N/A"),
                    "positive_prevalence": f"{float(prev) * 100:.4f}%" if prev is not None else "N/A",
                }
            )
    if split_rows:
        st.dataframe(pd.DataFrame(split_rows), use_container_width=True, hide_index=True)

    tail_rows = data.split_summary.get("tail_audit_rows")
    if tail_rows is not None:
        st.info(f"Isolated Post-Window Tail Audit Rows (11–18 Sep): **{tail_rows:,}** (excluded from modeling splits)")

    st.subheader("Consortium Bank Status & Client Prevalence")
    raw_bank_dicts = [b.model_dump() for b in data.banks]
    scoped_banks = filter_bank_records(policy.role, raw_bank_dicts, bank_key="bank_id")

    display_rows = []
    for row in scoped_banks:
        display_rows.append(
            {
                "bank_id": row["bank_id"],
                "status": row["status"],
                "transaction_count": row["transaction_count"],
                "entity_count": row["entity_count"],
                "prevalence_train": f"{row['prevalence_train'] * 100:.4f}%",
                "prevalence_val": f"{row['prevalence_val'] * 100:.4f}%",
                "prevalence_test": f"{row['prevalence_test'] * 100:.4f}%",
                "active_model_version": row["active_model_version"],
                "local_id_resolution_allowed": can_resolve_bank_raw_ids(policy.role, row["bank_id"]),
            }
        )
    st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)

    st.subheader("E1 Local Baseline Performance (XGBoost & Local-Only MLP)")
    render_section_binding_badge(e1_section)
    scoped_e1 = filter_bank_records(policy.role, list(e1_section.data.get("per_bank_baselines", [])), bank_key="bank_id")
    if scoped_e1:
        st.dataframe(pd.DataFrame(scoped_e1), use_container_width=True, hide_index=True)

    render_honest_claims_footer(loaded.extra_data)


render_overview_page()
