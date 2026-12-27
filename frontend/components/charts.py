"""Reusable Plotly chart builders for FinShield dashboard pages (PRD Section 13 & NFR-ML-01)."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

import plotly.graph_objects as go


def _prevalence_subtitle(positive_prevalence: Optional[float]) -> str:
    if positive_prevalence is None:
        return "Positive prevalence: not provided in artifact"
    return f"Positive prevalence: {positive_prevalence * 100:.4f}%"


def build_pr_auc_curve(
    round_metrics: Sequence[Mapping[str, Any]],
    positive_prevalence: Optional[float] = None,
    title: str = "Federated PR-AUC Progression",
) -> go.Figure:
    """Plot PR-AUC across inner rounds/cycles, always reporting positive prevalence."""
    fig = go.Figure()
    if not round_metrics:
        fig.update_layout(
            title=f"{title}<br><sup>{_prevalence_subtitle(positive_prevalence)}</sup>",
            xaxis_title="Cycle / Round",
            yaxis_title="PR-AUC",
        )
        return fig

    x_labels = [
        f"C{m.get('cycle_id', '?')}-R{m.get('round', idx + 1)}"
        for idx, m in enumerate(round_metrics)
    ]
    global_vals = [m.get("global_pr_auc") for m in round_metrics]
    fig.add_trace(
        go.Scatter(
            x=x_labels,
            y=global_vals,
            mode="lines+markers",
            name="Global MLP PR-AUC",
        )
    )

    if any(m.get("local_mean_pr_auc") is not None for m in round_metrics):
        local_vals = [m.get("local_mean_pr_auc") for m in round_metrics]
        fig.add_trace(
            go.Scatter(
                x=x_labels,
                y=local_vals,
                mode="lines+markers",
                name="Local-Only MLP Mean PR-AUC",
                line={"dash": "dash"},
            )
        )

    fig.update_layout(
        title=f"{title}<br><sup>{_prevalence_subtitle(positive_prevalence)}</sup>",
        xaxis_title="Outer Cycle - Inner Round",
        yaxis_title="Validation PR-AUC",
        yaxis={"range": [0, 1]},
        hovermode="x unified",
    )
    return fig


def build_per_bank_bars(
    per_bank_metrics: Sequence[Mapping[str, Any]],
    bank_prevalence: Optional[Mapping[str, float]] = None,
    metric_keys: Sequence[str] = ("pr_auc", "recall_at_fpr", "fpr"),
    title: str = "Per-Bank Validation Metrics",
) -> go.Figure:
    """Plot per-bank metric bars without hiding client-level performance (NFR-ML-02)."""
    fig = go.Figure()
    if not per_bank_metrics:
        fig.update_layout(title=title, xaxis_title="Bank", yaxis_title="Metric Value")
        return fig

    banks = []
    for row in per_bank_metrics:
        bid = str(row.get("bank_id", "unknown"))
        if bank_prevalence and bid in bank_prevalence:
            banks.append(f"{bid}<br>(prev {bank_prevalence[bid] * 100:.3f}%)")
        else:
            banks.append(bid)

    for key in metric_keys:
        if any(row.get(key) is not None for row in per_bank_metrics):
            fig.add_trace(
                go.Bar(
                    x=banks,
                    y=[row.get(key) for row in per_bank_metrics],
                    name=key,
                )
            )

    prev_note = (
        "Per-bank positive prevalence shown on x-axis"
        if bank_prevalence
        else "Per-bank positive prevalence: see Overview artifact"
    )
    fig.update_layout(
        title=f"{title}<br><sup>{prev_note}</sup>",
        barmode="group",
        xaxis_title="Consortium Client",
        yaxis_title="Score",
        yaxis={"range": [0, 1]},
    )
    return fig


def build_privacy_utility_curve(
    curve_points: Sequence[Mapping[str, Any]],
    privacy_unit: Optional[str] = None,
    positive_prevalence: Optional[float] = None,
    title: str = "Privacy-Utility Trade-off (PR-AUC vs Epsilon)",
) -> go.Figure:
    """Plot PR-AUC against epsilon for DP modes alongside P0 no-DP baseline."""
    fig = go.Figure()
    dp_points = [p for p in curve_points if p.get("epsilon") is not None and p.get("pr_auc") is not None]
    p0_points = [p for p in curve_points if p.get("epsilon") is None and p.get("pr_auc") is not None]

    dp_points_sorted = sorted(dp_points, key=lambda p: float(p["epsilon"]))
    if dp_points_sorted:
        fig.add_trace(
            go.Scatter(
                x=[float(p["epsilon"]) for p in dp_points_sorted],
                y=[float(p["pr_auc"]) for p in dp_points_sorted],
                mode="lines+markers",
                text=[str(p.get("mode", "DP")) for p in dp_points_sorted],
                name="DP Modes (epsilon)",
            )
        )

    for p0 in p0_points:
        fig.add_hline(
            y=float(p0["pr_auc"]),
            line_dash="dot",
            annotation_text=f"{p0.get('mode', 'P0')} (No DP): {float(p0['pr_auc']):.3f}",
            annotation_position="top left",
        )

    unit_note = f"Privacy unit: {privacy_unit}" if privacy_unit else "Privacy unit: unspecified"
    fig.update_layout(
        title=f"{title}<br><sup>{unit_note} | {_prevalence_subtitle(positive_prevalence)}</sup>",
        xaxis_title="Privacy Budget (epsilon, lower = stronger DP)",
        yaxis_title="PR-AUC",
        yaxis={"range": [0, 1]},
    )
    return fig
