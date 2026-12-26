"""Unit tests for all 11 NetworkX Channel B graph detectors (positive + near-miss each)."""

from __future__ import annotations

from backend.graph.detectors import EVALUATION_ONLY_TYPOLOGIES, GraphPatternDetector
from backend.graph.graph_store import NetworkXGraphStore
from shared.schemas.messages import M3AggregatedEdgeSketch


def _tok(label: str) -> str:
    return f"tok_{label}_0000000000000000"


def _add_edge(
    store: NetworkXGraphStore,
    src: str,
    dst: str,
    bucket: str,
    amt: str = "USD:10k_to_50k",
    bank: str = "bank_A",
    count: int = 1,
) -> None:
    store.ingest_edge(
        bank,
        M3AggregatedEdgeSketch(
            src_token=_tok(src),
            dst_token=_tok(dst),
            currency_aware_amount_bucket=amt,
            coarse_time_bucket=bucket,
            aggregate_count=count,
            key_version="v1",
            token_period_id="2022-09-P1",
        ),
    )


def test_fan_in_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    for s in ("s1", "s2", "s3"):
        _add_edge(pos, s, "hub", "2022-09-01T00_to_06")
    assert len(det.detect_fan_in(pos)) == 1

    near = NetworkXGraphStore()
    _add_edge(near, "s1", "hub", "2022-09-01T00_to_06")
    _add_edge(near, "s2", "hub", "2022-09-01T00_to_06")
    _add_edge(near, "s3", "hub", "2022-09-04T00_to_06")  # Outside 24h window
    assert det.detect_fan_in(near) == []


def test_fan_out_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    for d in ("d1", "d2", "d3"):
        _add_edge(pos, "src", d, "2022-09-01T00_to_06")
    assert len(det.detect_fan_out(pos)) == 1

    near = NetworkXGraphStore()
    _add_edge(near, "src", "d1", "2022-09-01T00_to_06")
    _add_edge(near, "src", "d2", "2022-09-01T00_to_06")
    assert det.detect_fan_out(near) == []


def test_pass_through_positive_and_near_miss_same_bucket() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "a", "mid", "2022-09-01T00_to_06", "USD:10k_to_50k")
    _add_edge(pos, "mid", "b", "2022-09-01T06_to_12", "USD:10k_to_50k")
    assert len(det.detect_pass_through(pos)) == 1

    # Near-miss: edges share the exact same coarse bucket (cannot infer order)
    near = NetworkXGraphStore()
    _add_edge(near, "a", "mid", "2022-09-01T00_to_06", "USD:10k_to_50k")
    _add_edge(near, "mid", "b", "2022-09-01T00_to_06", "USD:10k_to_50k")
    assert det.detect_pass_through(near) == []


def test_chain_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "n1", "n2", "2022-09-01T00_to_06")
    _add_edge(pos, "n2", "n3", "2022-09-01T06_to_12")
    _add_edge(pos, "n3", "n4", "2022-09-01T12_to_18")
    assert len(det.detect_chain(pos)) >= 1

    # Near-miss: only 2 hops (< min_chain_hops=3)
    near = NetworkXGraphStore()
    _add_edge(near, "n1", "n2", "2022-09-01T00_to_06")
    _add_edge(near, "n2", "n3", "2022-09-01T06_to_12")
    assert det.detect_chain(near) == []


def test_cycle_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "a", "b", "2022-09-01T00_to_06")
    _add_edge(pos, "b", "c", "2022-09-01T06_to_12")
    _add_edge(pos, "c", "a", "2022-09-01T12_to_18")
    hits = det.detect_cycle(pos)
    assert len(hits) == 1 and hits[0]["cycle_length"] == 3

    # Near-miss: edges span beyond 24h window (or share same bucket without strict order)
    near = NetworkXGraphStore()
    _add_edge(near, "a", "b", "2022-09-01T00_to_06")
    _add_edge(near, "b", "c", "2022-09-01T06_to_12")
    _add_edge(near, "c", "a", "2022-09-03T00_to_06")
    assert det.detect_cycle(near) == []


def test_structuring_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "s", "d", "2022-09-01T00_to_06", amt="USD:1k_to_10k", count=3)
    assert len(det.detect_structuring(pos)) == 2  # both endpoints hit count 3

    near = NetworkXGraphStore()
    _add_edge(near, "s", "d", "2022-09-01T00_to_06", amt="USD:1k_to_10k", count=2)
    assert det.detect_structuring(near) == []


def test_linked_component_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "a", "b", "2022-09-01T00_to_06", bank="bank_A")
    _add_edge(pos, "b", "c", "2022-09-01T06_to_12", bank="bank_B")
    hits = det.detect_linked_component(pos)
    assert len(hits) == 1 and hits[0]["component_bank_count"] == 2

    # Near-miss: only 1 bank contributed edges
    near = NetworkXGraphStore()
    _add_edge(near, "a", "b", "2022-09-01T00_to_06", bank="bank_A")
    _add_edge(near, "b", "c", "2022-09-01T06_to_12", bank="bank_A")
    assert det.detect_linked_component(near) == []


def test_scatter_gather_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "orig", "m1", "2022-09-01T00_to_06")
    _add_edge(pos, "orig", "m2", "2022-09-01T00_to_06")
    _add_edge(pos, "m1", "coll", "2022-09-01T06_to_12")
    _add_edge(pos, "m2", "coll", "2022-09-01T06_to_12")
    assert len(det.detect_scatter_gather(pos)) == 1

    # Near-miss: same coarse bucket (cannot infer scatter preceded gather)
    near = NetworkXGraphStore()
    _add_edge(near, "orig", "m1", "2022-09-01T00_to_06")
    _add_edge(near, "orig", "m2", "2022-09-01T00_to_06")
    _add_edge(near, "m1", "coll", "2022-09-01T00_to_06")
    _add_edge(near, "m2", "coll", "2022-09-01T00_to_06")
    assert det.detect_scatter_gather(near) == []


def test_gather_scatter_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "s1", "hub", "2022-09-01T00_to_06")
    _add_edge(pos, "s2", "hub", "2022-09-01T00_to_06")
    _add_edge(pos, "hub", "d1", "2022-09-01T06_to_12")
    _add_edge(pos, "hub", "d2", "2022-09-01T06_to_12")
    assert len(det.detect_gather_scatter(pos)) == 1

    # Near-miss: only 1 outgoing target
    near = NetworkXGraphStore()
    _add_edge(near, "s1", "hub", "2022-09-01T00_to_06")
    _add_edge(near, "s2", "hub", "2022-09-01T00_to_06")
    _add_edge(near, "hub", "d1", "2022-09-01T06_to_12")
    assert det.detect_gather_scatter(near) == []


def test_bipartite_positive_and_near_miss() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "u1", "v1", "2022-09-01T00_to_06")
    _add_edge(pos, "u1", "v2", "2022-09-01T00_to_06")
    _add_edge(pos, "u2", "v1", "2022-09-01T00_to_06")
    _add_edge(pos, "u2", "v2", "2022-09-01T00_to_06")
    assert len(det.detect_bipartite(pos)) == 1

    # Near-miss: only 3 edges (< min_bipartite_edges=4)
    near = NetworkXGraphStore()
    _add_edge(near, "u1", "v1", "2022-09-01T00_to_06")
    _add_edge(near, "u1", "v2", "2022-09-01T00_to_06")
    _add_edge(near, "u2", "v1", "2022-09-01T00_to_06")
    assert det.detect_bipartite(near) == []


def test_stack_positive_and_near_miss_and_random_evaluation_only() -> None:
    det = GraphPatternDetector()
    pos = NetworkXGraphStore()
    _add_edge(pos, "root", "l1_a", "2022-09-01T00_to_06")
    _add_edge(pos, "root", "l1_b", "2022-09-01T00_to_06")
    _add_edge(pos, "l1_a", "leaf", "2022-09-01T06_to_12")
    _add_edge(pos, "l1_b", "leaf", "2022-09-01T06_to_12")
    assert len(det.detect_stack(pos)) == 1

    # Near-miss: only 1 node in intermediate layer
    near = NetworkXGraphStore()
    _add_edge(near, "root", "l1_a", "2022-09-01T00_to_06")
    _add_edge(near, "l1_a", "leaf", "2022-09-01T06_to_12")
    assert det.detect_stack(near) == []

    assert "RANDOM" in EVALUATION_ONLY_TYPOLOGIES
    all_res = det.detect_all(pos)
    assert all_res["RANDOM"]["status"] == "evaluation_only"
    assert all_res["RANDOM"]["detector_implemented"] is False
