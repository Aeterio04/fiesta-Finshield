"""Offline-capable token-labelled network graph renderer (PRD Section 13.4 & 13.5)."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import plotly.graph_objects as go

from frontend.state.rbac import RAW_IDENTIFIER_KEYS


def _assert_token_only(nodes: Sequence[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> None:
    for node in nodes:
        for k in node:
            if str(k).lower() in RAW_IDENTIFIER_KEYS:
                raise ValueError(f"Raw identifier field '{k}' forbidden in graph node visualization")
    for edge in edges:
        for k in edge:
            if str(k).lower() in RAW_IDENTIFIER_KEYS:
                raise ValueError(f"Raw identifier field '{k}' forbidden in graph edge visualization")


def build_token_graph_figure(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    title: str = "Channel B Pseudonymous Token Network",
) -> go.Figure:
    """Render an offline Plotly token-labelled graph with node-type badges and coarse time tooltips."""
    _assert_token_only(nodes, edges)
    fig = go.Figure()
    if not nodes:
        fig.update_layout(title=f"{title}<br><sup>No token nodes to display</sup>")
        return fig

    n_count = len(nodes)
    pos: dict[str, tuple[float, float]] = {}
    for idx, node in enumerate(nodes):
        angle = (2.0 * math.pi * idx) / max(1, n_count)
        pos[str(node["id"])] = (math.cos(angle), math.sin(angle))

    # Draw edges with midpoint hover markers for coarse time & amount-bucket tooltips
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    mid_x: list[float] = []
    mid_y: list[float] = []
    mid_hover: list[str] = []

    for edge in edges:
        src = str(edge.get("src", ""))
        dst = str(edge.get("dst", ""))
        if src not in pos or dst not in pos:
            continue
        x0, y0 = pos[src]
        x1, y1 = pos[dst]
        edge_x.extend([x0, x1, None])
        edge_y.extend([y0, y1, None])
        mid_x.append((x0 + x1) / 2.0)
        mid_y.append((y0 + y1) / 2.0)
        mid_hover.append(
            f"{src} -> {dst}<br>"
            f"Coarse time: {edge.get('time_bucket', edge.get('coarse_time_bucket', 'N/A'))}<br>"
            f"Amount bucket: {edge.get('amount_bucket', edge.get('currency_aware_amount_bucket', 'N/A'))}<br>"
            f"Aggregate count: {edge.get('count', edge.get('aggregate_count', 'N/A'))}"
        )

    if edge_x:
        fig.add_trace(
            go.Scatter(
                x=edge_x,
                y=edge_y,
                mode="lines",
                line={"width": 1.8, "color": "#888"},
                hoverinfo="none",
                showlegend=False,
            )
        )
    if mid_x:
        fig.add_trace(
            go.Scatter(
                x=mid_x,
                y=mid_y,
                mode="markers",
                marker={"size": 7, "color": "#555", "symbol": "triangle-right"},
                hovertext=mid_hover,
                hoverinfo="text",
                name="Coarse Edges",
            )
        )

    # Separate node traces by namespace badge ("acct" vs "entity")
    for ns, symbol, color in (
        ("acct", "circle", "#1f77b4"),
        ("entity", "diamond", "#d62728"),
    ):
        ns_nodes = [n for n in nodes if str(n.get("namespace", "acct")) == ns]
        if not ns_nodes:
            continue
        xs = [pos[str(n["id"])][0] for n in ns_nodes]
        ys = [pos[str(n["id"])][1] for n in ns_nodes]
        labels = [f"[{ns.upper()}] {str(n['id'])[:14]}" for n in ns_nodes]
        hovers = [
            f"Token: {n['id']}<br>"
            f"Namespace badge: [{ns.upper()}]<br>"
            f"Risk band: {n.get('risk_band', 'N/A')}<br>"
            f"Banks band: {n.get('seen_at_n_banks_band', 'N/A')}"
            for n in ns_nodes
        ]
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="markers+text",
                text=labels,
                textposition="top center",
                hovertext=hovers,
                hoverinfo="text",
                marker={"size": 18, "symbol": symbol, "color": color},
                name=f"Node [{ns.upper()}]",
            )
        )

    fig.update_layout(
        title=f"{title}<br><sup>Tokenised IDs only — zero raw account or entity IDs</sup>",
        xaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
        yaxis={"showgrid": False, "zeroline": False, "showticklabels": False},
        hovermode="closest",
        height=460,
    )
    return fig


def build_pyvis_inline_html(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
) -> str:
    """Optional PyVis HTML generator with cdn_resources='in_line' for offline rendering."""
    _assert_token_only(nodes, edges)
    from pyvis.network import Network

    net = Network(height="450px", width="100%", directed=True, cdn_resources="in_line")
    for n in nodes:
        ns = str(n.get("namespace", "acct")).upper()
        net.add_node(
            str(n["id"]),
            label=f"[{ns}] {str(n['id'])[:12]}",
            title=f"Namespace: {ns} | Risk: {n.get('risk_band', 'N/A')}",
            shape="diamond" if ns == "ENTITY" else "dot",
        )
    for e in edges:
        net.add_edge(
            str(e["src"]),
            str(e["dst"]),
            title=f"Time: {e.get('time_bucket', 'N/A')} | Amt: {e.get('amount_bucket', 'N/A')}",
        )
    return net.generate_html()
