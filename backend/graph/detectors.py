"""Rule-based NetworkX Channel B graph-pattern detectors (PRD 9.5).

Baseline graph detectors are deterministic heuristics, NOT a trained GNN.
`RANDOM` is explicitly marked evaluation-only with no deterministic detector.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import networkx as nx

from backend.graph.graph_store import NetworkXGraphStore

# Untuned defaults; tune only on train/validation data.
UNTUNED_DEFAULT_DETECTOR_CONFIG: dict[str, Any] = {
    "_comment": "untuned defaults - tune only on train/validation data",
    "window_hours": 24,
    "min_fan_in_sources": 3,
    "min_fan_out_targets": 3,
    "pass_through_min_ratio": 0.5,
    "min_chain_hops": 3,
    "max_path_length": 5,
    "min_cycle_length": 3,
    "max_cycle_length": 5,
    "near_threshold_buckets": ["1k_to_10k", "10k_to_50k"],
    "min_structuring_count": 3,
    "min_component_size": 3,
    "min_component_banks": 2,
    "min_bipartite_side_size": 2,
    "min_bipartite_edges": 4,
    "min_stack_layers": 3,
    "min_stack_nodes_per_mid_layer": 2,
}

EVALUATION_ONLY_TYPOLOGIES: frozenset[str] = frozenset({"RANDOM"})


def _parse_currency_and_band(currency_aware_bucket: str) -> tuple[str, str]:
    if ":" in currency_aware_bucket:
        cur, band = currency_aware_bucket.split(":", 1)
        return cur, band
    return "UNKNOWN", currency_aware_bucket


def _band_rank(band: str) -> int:
    order = {"lt_1k": 1, "1k_to_10k": 2, "10k_to_50k": 3, "ge_50k": 4}
    return order.get(band, 0)


def _compatible_buckets(b1: str, b2: str) -> bool:
    cur1, band1 = _parse_currency_and_band(b1)
    cur2, band2 = _parse_currency_and_band(b2)
    if cur1 != cur2:
        return False
    return abs(_band_rank(band1) - _band_rank(band2)) <= 1


@dataclass(frozen=True)
class EdgeView:
    src: str
    dst: str
    currency_bucket: str
    time_bucket: str
    bucket_dt: Any
    count: int
    submitting_banks: frozenset[str]


def _extract_edges(graph: nx.MultiDiGraph) -> list[EdgeView]:
    edges: list[EdgeView] = []
    for u, v, _, data in graph.edges(keys=True, data=True):
        edges.append(
            EdgeView(
                src=u,
                dst=v,
                currency_bucket=str(data["currency_aware_amount_bucket"]),
                time_bucket=str(data["coarse_time_bucket"]),
                bucket_dt=data["bucket_start_dt"],
                count=int(data["aggregate_count"]),
                submitting_banks=frozenset(data.get("submitting_banks", set())),
            )
        )
    return edges


class GraphPatternDetector:
    """Runs the 11 deterministic Channel B pattern detectors over NetworkXGraphStore."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = dict(UNTUNED_DEFAULT_DETECTOR_CONFIG)
        if config:
            self.config.update(config)
        self._window = timedelta(hours=int(self.config["window_hours"]))

    def _within_window(self, t_early: Any, t_late: Any) -> bool:
        return timedelta(0) <= (t_late - t_early) <= self._window

    def detect_fan_in(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect destination tokens receiving from >= min_fan_in_sources distinct senders."""
        min_sources = int(self.config["min_fan_in_sources"])
        edges = _extract_edges(store.graph)
        by_dst: dict[str, list[EdgeView]] = {}
        for e in edges:
            by_dst.setdefault(e.dst, []).append(e)

        hits: list[dict[str, Any]] = []
        for dst, incoming in by_dst.items():
            best_sources: set[str] = set()
            for anchor in incoming:
                win_sources = {
                    e.src
                    for e in incoming
                    if abs((e.bucket_dt - anchor.bucket_dt).total_seconds()) <= self._window.total_seconds()
                }
                if len(win_sources) > len(best_sources):
                    best_sources = win_sources
            if len(best_sources) >= min_sources:
                hits.append(
                    {
                        "pattern_type": "FAN-IN",
                        "target_token": store.graph.nodes[dst]["token"],
                        "distinct_sources": len(best_sources),
                        "fan_in_z": round(len(best_sources) / float(min_sources), 4),
                    }
                )
        return hits

    def detect_fan_out(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect source tokens sending to >= min_fan_out_targets distinct destinations."""
        min_targets = int(self.config["min_fan_out_targets"])
        edges = _extract_edges(store.graph)
        by_src: dict[str, list[EdgeView]] = {}
        for e in edges:
            by_src.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        for src, outgoing in by_src.items():
            best_targets: set[str] = set()
            for anchor in outgoing:
                win_targets = {
                    e.dst
                    for e in outgoing
                    if abs((e.bucket_dt - anchor.bucket_dt).total_seconds()) <= self._window.total_seconds()
                }
                if len(win_targets) > len(best_targets):
                    best_targets = win_targets
            if len(best_targets) >= min_targets:
                hits.append(
                    {
                        "pattern_type": "FAN-OUT",
                        "source_token": store.graph.nodes[src]["token"],
                        "distinct_targets": len(best_targets),
                        "fan_out_z": round(len(best_targets) / float(min_targets), 4),
                    }
                )
        return hits

    def detect_pass_through(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect relay tokens with incoming & strictly-later (or window-matched) compatible outgoing flow."""
        min_ratio = float(self.config["pass_through_min_ratio"])
        edges = _extract_edges(store.graph)
        in_map: dict[str, list[EdgeView]] = {}
        out_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            in_map.setdefault(e.dst, []).append(e)
            out_map.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        for node in set(in_map) & set(out_map):
            matched_in = 0
            for ein in in_map[node]:
                for eout in out_map[node]:
                    # Require strict bucket progression so same-bucket order is never assumed
                    if ein.bucket_dt < eout.bucket_dt and self._within_window(ein.bucket_dt, eout.bucket_dt):
                        if _compatible_buckets(ein.currency_bucket, eout.currency_bucket):
                            matched_in += 1
                            break
            total_in = len(in_map[node])
            ratio = matched_in / float(total_in) if total_in else 0.0
            if matched_in > 0 and ratio >= min_ratio:
                hits.append(
                    {
                        "pattern_type": "PASS-THROUGH",
                        "token": store.graph.nodes[node]["token"],
                        "pass_through_ratio": round(ratio, 4),
                    }
                )
        return hits

    def detect_chain(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect bounded directed chains with strictly increasing coarse time buckets."""
        min_hops = int(self.config["min_chain_hops"])
        max_hops = int(self.config["max_path_length"])
        edges = _extract_edges(store.graph)
        out_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            out_map.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        seen_chains: set[tuple[str, ...]] = set()

        def _dfs(curr: str, path_nodes: list[str], prev_edge: EdgeView) -> None:
            hops = len(path_nodes) - 1
            if hops >= min_hops:
                sig = tuple(path_nodes)
                if sig not in seen_chains:
                    seen_chains.add(sig)
                    hits.append(
                        {
                            "pattern_type": "CHAIN",
                            "tokens": [store.graph.nodes[n]["token"] for n in path_nodes],
                            "hops": hops,
                        }
                    )
            if hops >= max_hops:
                return
            for nxt in out_map.get(curr, []):
                if nxt.dst in path_nodes:
                    continue
                # Strictly increasing time bucket: never infer order inside the same bucket
                if prev_edge.bucket_dt < nxt.bucket_dt and self._within_window(prev_edge.bucket_dt, nxt.bucket_dt):
                    if _compatible_buckets(prev_edge.currency_bucket, nxt.currency_bucket):
                        _dfs(nxt.dst, path_nodes + [nxt.dst], nxt)

        for e in edges:
            _dfs(e.dst, [e.src, e.dst], e)
        return hits

    def detect_cycle(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect bounded simple cycles within time window (terminates via max_cycle_length)."""
        min_len = int(self.config["min_cycle_length"])
        max_len = int(self.config["max_cycle_length"])
        edges = _extract_edges(store.graph)
        out_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            out_map.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        seen_cycles: set[frozenset[str]] = set()

        def _dfs(start: str, curr: str, path: list[str], first_dt: Any, prev_dt: Any, prev_bucket: str) -> None:
            depth = len(path)
            for nxt in out_map.get(curr, []):
                # Require strictly increasing coarse time buckets along cycle traversal
                if not (prev_dt < nxt.bucket_dt and self._within_window(first_dt, nxt.bucket_dt)):
                    continue
                if not _compatible_buckets(prev_bucket, nxt.currency_bucket):
                    continue
                if nxt.dst == start and depth >= min_len:
                    key = frozenset(path)
                    if key not in seen_cycles:
                        seen_cycles.add(key)
                        hits.append(
                            {
                                "pattern_type": "CYCLE",
                                "tokens": [store.graph.nodes[n]["token"] for n in path],
                                "cycle_length": depth,
                            }
                        )
                elif nxt.dst not in path and depth < max_len:
                    _dfs(start, nxt.dst, path + [nxt.dst], first_dt, nxt.bucket_dt, nxt.currency_bucket)

        for e in edges:
            _dfs(e.src, e.dst, [e.src, e.dst], e.bucket_dt, e.bucket_dt, e.currency_bucket)
        return hits

    def detect_structuring(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect repeated near-threshold transfers clustered in configured currency-aware bands."""
        near_bands = set(self.config["near_threshold_buckets"])
        min_cnt = int(self.config["min_structuring_count"])
        edges = _extract_edges(store.graph)
        counts_by_node: dict[str, int] = {}
        for e in edges:
            _, band = _parse_currency_and_band(e.currency_bucket)
            if band in near_bands:
                counts_by_node[e.src] = counts_by_node.get(e.src, 0) + e.count
                counts_by_node[e.dst] = counts_by_node.get(e.dst, 0) + e.count

        hits: list[dict[str, Any]] = []
        for node, cnt in counts_by_node.items():
            if cnt >= min_cnt:
                hits.append(
                    {
                        "pattern_type": "STRUCTURING",
                        "token": store.graph.nodes[node]["token"],
                        "near_threshold_count": cnt,
                    }
                )
        return hits

    def detect_linked_component(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect weakly connected components spanning >= min_component_size and >= min_component_banks."""
        min_size = int(self.config["min_component_size"])
        min_banks = int(self.config["min_component_banks"])
        undirected = store.graph.to_undirected()
        hits: list[dict[str, Any]] = []
        for comp in nx.connected_components(undirected):
            if len(comp) < min_size:
                continue
            sub = store.graph.subgraph(comp)
            banks: set[str] = set()
            for _, _, data in sub.edges(data=True):
                banks.update(data.get("submitting_banks", set()))
            if len(banks) >= min_banks:
                hits.append(
                    {
                        "pattern_type": "LINKED-COMPONENT",
                        "component_size": len(comp),
                        "component_bank_count": len(banks),
                        "tokens": sorted(store.graph.nodes[n]["token"] for n in comp),
                    }
                )
        return hits

    def detect_scatter_gather(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect fan-out (s -> M) strictly followed by fan-in (M -> d) within window."""
        edges = _extract_edges(store.graph)
        out_map: dict[str, list[EdgeView]] = {}
        in_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            out_map.setdefault(e.src, []).append(e)
            in_map.setdefault(e.dst, []).append(e)

        hits: list[dict[str, Any]] = []
        for origin, out_edges in out_map.items():
            for collector, in_edges in in_map.items():
                if origin == collector:
                    continue
                intermediaries: set[str] = set()
                for e1 in out_edges:
                    for e2 in in_edges:
                        if e1.dst == e2.src and e1.dst not in (origin, collector):
                            if e1.bucket_dt < e2.bucket_dt and self._within_window(e1.bucket_dt, e2.bucket_dt):
                                if _compatible_buckets(e1.currency_bucket, e2.currency_bucket):
                                    intermediaries.add(e1.dst)
                if len(intermediaries) >= 2:
                    hits.append(
                        {
                            "pattern_type": "SCATTER-GATHER",
                            "origin_token": store.graph.nodes[origin]["token"],
                            "collector_token": store.graph.nodes[collector]["token"],
                            "intermediary_count": len(intermediaries),
                            "scatter_gather_score": min(1.0, len(intermediaries) / 4.0),
                        }
                    )
        return hits

    def detect_gather_scatter(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect fan-in (S -> hub) strictly followed by fan-out (hub -> D) within window."""
        edges = _extract_edges(store.graph)
        in_map: dict[str, list[EdgeView]] = {}
        out_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            in_map.setdefault(e.dst, []).append(e)
            out_map.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        for hub in set(in_map) & set(out_map):
            sources_before: set[str] = set()
            targets_after: set[str] = set()
            for ein in in_map[hub]:
                for eout in out_map[hub]:
                    if ein.src != eout.dst and ein.bucket_dt < eout.bucket_dt and self._within_window(ein.bucket_dt, eout.bucket_dt):
                        if _compatible_buckets(ein.currency_bucket, eout.currency_bucket):
                            sources_before.add(ein.src)
                            targets_after.add(eout.dst)
            if len(sources_before) >= 2 and len(targets_after) >= 2:
                hits.append(
                    {
                        "pattern_type": "GATHER-SCATTER",
                        "hub_token": store.graph.nodes[hub]["token"],
                        "source_count": len(sources_before),
                        "target_count": len(targets_after),
                        "gather_scatter_score": min(1.0, (len(sources_before) + len(targets_after)) / 8.0),
                    }
                )
        return hits

    def detect_bipartite(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect dense directed transfers between two disjoint token sets U -> V within window."""
        min_side = int(self.config["min_bipartite_side_size"])
        min_edges = int(self.config["min_bipartite_edges"])
        undirected = store.graph.to_undirected()
        hits: list[dict[str, Any]] = []
        for comp in nx.connected_components(undirected):
            sub = store.graph.subgraph(comp)
            u_nodes = {u for u, _ in sub.edges()}
            v_nodes = {v for _, v in sub.edges()}
            # Require disjoint sender set U and receiver set V (true bipartite flow)
            if not u_nodes or not v_nodes or (u_nodes & v_nodes):
                continue
            if len(u_nodes) >= min_side and len(v_nodes) >= min_side and sub.number_of_edges() >= min_edges:
                dts = [d["bucket_start_dt"] for _, _, d in sub.edges(data=True)]
                if dts and (max(dts) - min(dts)) <= self._window:
                    hits.append(
                        {
                            "pattern_type": "BIPARTITE",
                            "left_size": len(u_nodes),
                            "right_size": len(v_nodes),
                            "edge_count": sub.number_of_edges(),
                            "bipartite_score": round(sub.number_of_edges() / float(len(u_nodes) * len(v_nodes)), 4),
                        }
                    )
        return hits

    def detect_stack(self, store: NetworkXGraphStore) -> list[dict[str, Any]]:
        """Detect multi-layer (>= 3 layers) time-ordered layered stack flows."""
        min_layers = int(self.config["min_stack_layers"])
        min_mid = int(self.config["min_stack_nodes_per_mid_layer"])
        edges = _extract_edges(store.graph)
        out_map: dict[str, list[EdgeView]] = {}
        for e in edges:
            out_map.setdefault(e.src, []).append(e)

        hits: list[dict[str, Any]] = []
        for root in out_map:
            layer_nodes: list[set[str]] = [{root}]
            frontier_edges = list(out_map[root])
            curr_layer_dt = min(e.bucket_dt for e in frontier_edges)
            visited = {root}
            while frontier_edges and len(layer_nodes) < int(self.config["max_path_length"]):
                next_nodes: set[str] = set()
                next_dts: list[Any] = []
                for e in frontier_edges:
                    if e.dst not in visited and e.bucket_dt >= curr_layer_dt:
                        next_nodes.add(e.dst)
                        next_dts.append(e.bucket_dt)
                if not next_nodes:
                    break
                layer_nodes.append(next_nodes)
                visited.update(next_nodes)
                min_next_dt = max(next_dts)
                next_frontier: list[EdgeView] = []
                for n in next_nodes:
                    for ne in out_map.get(n, []):
                        if ne.bucket_dt > min_next_dt and self._within_window(curr_layer_dt, ne.bucket_dt):
                            next_frontier.append(ne)
                frontier_edges = next_frontier
                if frontier_edges:
                    curr_layer_dt = min(e.bucket_dt for e in frontier_edges)

            if len(layer_nodes) >= min_layers and all(len(layer) >= min_mid for layer in layer_nodes[1:-1]):
                hits.append(
                    {
                        "pattern_type": "STACK",
                        "root_token": store.graph.nodes[root]["token"],
                        "layers": len(layer_nodes),
                        "layer_sizes": [len(l) for l in layer_nodes],
                        "stack_score": min(1.0, len(layer_nodes) / 4.0),
                    }
                )
        return hits

    def detect_all(self, store: NetworkXGraphStore) -> dict[str, Any]:
        """Run all 11 deterministic detectors and annotate RANDOM as evaluation-only."""
        return {
            "fan_in": self.detect_fan_in(store),
            "fan_out": self.detect_fan_out(store),
            "pass_through": self.detect_pass_through(store),
            "chain": self.detect_chain(store),
            "cycle": self.detect_cycle(store),
            "structuring": self.detect_structuring(store),
            "linked_component": self.detect_linked_component(store),
            "scatter_gather": self.detect_scatter_gather(store),
            "gather_scatter": self.detect_gather_scatter(store),
            "bipartite": self.detect_bipartite(store),
            "stack": self.detect_stack(store),
            "RANDOM": {"status": "evaluation_only", "detector_implemented": False},
        }
