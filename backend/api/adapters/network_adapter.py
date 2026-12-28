"""Adapters for GET /api/network, /api/network/patterns, and /api/network/evaluation."""

from __future__ import annotations

from collections import deque
from typing import Any, Mapping, Optional

from backend.api.adapters.common import bank_count_from_band, normalize_risk_band, opt_float, opt_int, opt_str
from backend.api.deps import Scope
from backend.api.models.responses import (
    GraphEdge,
    GraphNode,
    NetworkEvaluationData,
    NetworkGraphData,
    NetworkReleaseSummary,
    Pattern,
    PatternsListData,
    TypologyEvalRow,
)


def adapt_network_graph(
    raw_cross_bank: Mapping[str, Any],
    scope: Scope,
    *,
    known_bank_tokens: Optional[set[str]] = None,
    pattern_id: Optional[str] = None,
    token: Optional[str] = None,
    depth: int = 1,
    limit: int = 300,
) -> NetworkGraphData:
    raw_nodes = raw_cross_bank.get("nodes") or []
    raw_edges = raw_cross_bank.get("edges") or []
    raw_patterns = raw_cross_bank.get("detected_patterns") or []

    # Determine tokens submitted by the caller's bank when scope.is_bank_role
    node_map: dict[str, GraphNode] = {}
    bank_submitted_tokens: set[str] = set()
    for n in raw_nodes:
        if not isinstance(n, Mapping):
            continue
        tok = opt_str(n.get("id") or n.get("token"))
        if tok is None:
            continue
        ns = str(n.get("namespace") or n.get("kind") or ("entity" if "_ent_" in tok else "account"))
        kind = "entity" if ns in ("entity", "ent") else "account"
        sub_by = n.get("submitted_by")
        is_submitted_by_bank = True
        if scope.is_bank_role:
            if isinstance(sub_by, list):
                is_submitted_by_bank = scope.bank_id in sub_by
            elif known_bank_tokens is not None:
                is_submitted_by_bank = tok in known_bank_tokens
            else:
                is_submitted_by_bank = False

        raw_bc = opt_int(n.get("bank_count"))
        if raw_bc is None:
            raw_bc = bank_count_from_band(n.get("seen_at_n_banks_band"))
        # Bank role only sees bank_count if >= 2 (released M6 hint) and token was submitted by that bank
        scoped_bc = raw_bc if (not scope.is_bank_role or (raw_bc is not None and raw_bc >= 2)) else None

        if is_submitted_by_bank:
            bank_submitted_tokens.add(tok)
            node_map[tok] = GraphNode(
                token=tok,
                kind=kind,  # type: ignore[arg-type]
                risk_band=normalize_risk_band(n.get("risk_band")),
                bank_count=scoped_bc,
                is_subject=bool(token and tok == token),
            )

    # Filter edges BEFORE counting total_nodes / total_edges
    scoped_edges: list[GraphEdge] = []
    for e in raw_edges:
        if not isinstance(e, Mapping):
            continue
        src = opt_str(e.get("source") or e.get("src"))
        dst = opt_str(e.get("target") or e.get("dst"))
        if not src or not dst:
            continue
        if scope.is_bank_role:
            sub_by = e.get("submitted_by")
            if isinstance(sub_by, list) and scope.bank_id not in sub_by:
                continue
            if src not in bank_submitted_tokens or dst not in bank_submitted_tokens:
                continue
        scoped_edges.append(
            GraphEdge(
                source=src,
                target=dst,
                amount_bucket=str(e.get("amount_bucket", "unknown")),
                time_bucket=str(e.get("time_bucket", "unknown")),
                count=int(e.get("count", 1)),
            )
        )

    # Optional pattern / token subgraph focus
    seed_tokens: set[str] = set()
    if pattern_id:
        for p in raw_patterns:
            if isinstance(p, Mapping) and opt_str(p.get("id") or p.get("pattern_id")) == pattern_id:
                if "tokens" not in p:
                    # Summary-only mock pattern without per-pattern token list: fall back to scoped nodes for non-bank roles
                    if not scope.is_bank_role:
                        seed_tokens.update(node_map.keys())
                else:
                    ptoks = [str(t) for t in p.get("tokens") or [] if isinstance(t, str)]
                    seed_tokens.update(t for t in ptoks if t in node_map)
    if token and token in node_map:
        seed_tokens.add(token)

    if pattern_id or token:
        if not seed_tokens:
            selected_tokens: set[str] = set()
        else:
            adj: dict[str, set[str]] = {}
            for edge in scoped_edges:
                adj.setdefault(edge.source, set()).add(edge.target)
                adj.setdefault(edge.target, set()).add(edge.source)
            selected_tokens = set(seed_tokens)
            queue: deque[tuple[str, int]] = deque((t, 0) for t in seed_tokens)
            while queue:
                cur, d = queue.popleft()
                if d >= depth:
                    continue
                for nxt in adj.get(cur, set()):
                    if nxt in node_map and nxt not in selected_tokens:
                        selected_tokens.add(nxt)
                        queue.append((nxt, d + 1))
        filtered_nodes = [node_map[t] for t in sorted(selected_tokens) if t in node_map]
        filtered_edges = [
            e for e in scoped_edges if e.source in selected_tokens and e.target in selected_tokens
        ]
    else:
        filtered_nodes = [node_map[t] for t in sorted(node_map.keys())]
        filtered_edges = scoped_edges

    total_nodes = len(filtered_nodes)
    total_edges = len(filtered_edges)
    shown_nodes_list = filtered_nodes[:limit]
    shown_set = {n.token for n in shown_nodes_list}
    shown_edges_list = [
        e for e in filtered_edges if e.source in shown_set and e.target in shown_set
    ][:limit]

    raw_rel = raw_cross_bank.get("release_gate_summary") or {}
    release_summary = NetworkReleaseSummary(
        k_threshold=int(raw_rel.get("k_threshold", 2)),
        hints_released=int(raw_rel.get("hints_released", 0)),
        hints_held_k_lt_2=int(raw_rel.get("hints_suppressed_k_lt_2", 0)),
        rate_limit_blocks=int(raw_rel.get("rate_limit_blocks", 0)),
    )

    return NetworkGraphData(
        nodes=shown_nodes_list,
        edges=shown_edges_list,
        shown_nodes=len(shown_nodes_list),
        total_nodes=total_nodes,
        shown_edges=len(shown_edges_list),
        total_edges=total_edges,
        release_summary=release_summary,
    )


def _normalize_release_status(val: Any) -> str:
    s = str(val or "held").lower()
    if s in ("released", "released_k_ge_2", "evaluated"):
        return "released"
    if s == "expired":
        return "expired"
    return "held"


def adapt_patterns(
    raw_cross_bank: Mapping[str, Any],
    scope: Scope,
    *,
    known_bank_tokens: Optional[set[str]] = None,
) -> PatternsListData:
    raw_patterns = raw_cross_bank.get("detected_patterns") or []
    raw_nodes = raw_cross_bank.get("nodes") or []
    submitted_by_bank: set[str] = set()
    for n in raw_nodes:
        if isinstance(n, Mapping):
            tok = opt_str(n.get("id") or n.get("token"))
            sub = n.get("submitted_by")
            if not tok:
                continue
            if not scope.is_bank_role:
                submitted_by_bank.add(tok)
            elif isinstance(sub, list) and scope.bank_id in sub:
                submitted_by_bank.add(tok)
            elif sub is None and known_bank_tokens is not None and tok in known_bank_tokens:
                submitted_by_bank.add(tok)

    items: list[Pattern] = []
    for p in raw_patterns:
        if not isinstance(p, Mapping):
            continue
        raw_toks = [str(t) for t in p.get("tokens", []) if isinstance(t, str)]
        if scope.is_bank_role:
            # Bank role only sees patterns where it submitted at least one token AND only its submitted tokens
            if not (set(raw_toks) & submitted_by_bank):
                continue
            scoped_toks = [t for t in raw_toks if t in submitted_by_bank]
        elif not scope.can_view_network_pattern_tokens:
            # Evaluator receives aggregate pattern metrics without individual token lists
            scoped_toks = []
        else:
            scoped_toks = raw_toks

        bc = opt_int(p.get("bank_count")) or bank_count_from_band(p.get("bank_count_band"))
        items.append(
            Pattern(
                id=str(p.get("id") or p.get("pattern_id")),
                type=str(p.get("type") or p.get("pattern_type")),
                ring_score=opt_float(p.get("ring_score")),
                component_size=int(p.get("component_size", 0)),
                bank_count=bc,
                release_status=_normalize_release_status(p.get("release_status")),  # type: ignore[arg-type]
                tokens=scoped_toks,
            )
        )

    items.sort(key=lambda item: (item.ring_score is None, -(item.ring_score or 0.0), item.id))

    return PatternsListData(
        items=items,
        total=len(items),
        tokens_redacted=not scope.can_view_network_pattern_tokens,
    )


def adapt_network_evaluation(raw_e6: Mapping[str, Any]) -> NetworkEvaluationData:
    local_only = raw_e6.get("local_only") or {}
    channel_b = raw_e6.get("channel_b") or {}
    local_typ = local_only.get("per_typology") or {}
    cb_typ = channel_b.get("per_typology") or {}
    typologies = sorted(set(local_typ.keys()) | set(cb_typ.keys()))

    rows: list[TypologyEvalRow] = []
    for typ in typologies:
        lo = local_typ.get(typ, {})
        cb = cb_typ.get(typ, {})
        eval_only = bool(cb.get("evaluation_only", lo.get("evaluation_only", typ == "RANDOM")))
        rows.append(
            TypologyEvalRow(
                typology=str(typ),
                evaluation_only=eval_only,
                attempt_count=opt_int(cb.get("attempt_count", lo.get("attempt_count"))),
                local_only_precision=None if eval_only else opt_float(lo.get("precision")),
                local_only_recall=None if eval_only else opt_float(lo.get("recall")),
                local_only_coverage=opt_float(lo.get("coverage")),
                channel_b_precision=None if eval_only else opt_float(cb.get("precision")),
                channel_b_recall=None if eval_only else opt_float(cb.get("recall")),
                channel_b_coverage=opt_float(cb.get("coverage")),
            )
        )

    return NetworkEvaluationData(
        prevalence=opt_float(raw_e6.get("prevalence")),
        local_only_overall_recall=opt_float(local_only.get("overall_non_random_recall")),
        channel_b_overall_recall=opt_float(channel_b.get("overall_non_random_recall")),
        matching_rule=str(
            raw_e6.get("matching_rule")
            or "Matched detections against valid HI-Small Patterns attempts; RANDOM gets coverage only."
        ),
        rows=rows,
    )
