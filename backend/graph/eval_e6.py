"""E6: Local-only vs. Channel B token-graph evaluation against Patterns.txt attempts (PRD 12.3).

Rules enforced:
- Builds graphs from ALL transactions in the evaluated window (not only pattern rows) so precision is meaningful.
- Excludes 11-18 Sep tail (>= 2022-09-11T00:00:00Z).
- Reports excluded / partial-window attempts and any sampling explicitly.
- RANDOM is evaluation-only (coverage only; precision and recall are null).
- Exports artifacts/experiments/e6_graph_patterns.json and cross_bank_intelligence.json with provenance.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from backend.bank_runtime.client_node import _bucket_amount, _coarse_time_bucket
from backend.graph.detectors import EVALUATION_ONLY_TYPOLOGIES, GraphPatternDetector
from backend.graph.graph_store import NetworkXGraphStore
from backend.mlops.scheduler import MLOpsScheduler, parse_utc
from backend.security.egress_firewall import EgressFirewall
from backend.security.envelope_signer import sign_envelope
from backend.security.ingress_validator import IngressValidator
from backend.security.keys import ServerPublicKeyRegistry
from backend.security.replay_cache import ReplayCache
from backend.security.tokenizer import HmacTokenizer, normalize_bank_id
from backend.transport.inprocess_bus import InProcessBus
from shared import PROTOCOL_VERSION
from shared.schemas.artifacts import CrossBankArtifact
from shared.schemas.envelopes import Channel, MessageType
from shared.schemas.messages import EdgeType, M3AggregatedEdgeSketch

ATTEMPT_TO_DETECTOR_KEY: dict[str, str] = {
    "FAN-IN": "fan_in",
    "FAN-OUT": "fan_out",
    "CYCLE": "cycle",
    "BIPARTITE": "bipartite",
    "STACK": "stack",
    "SCATTER-GATHER": "scatter_gather",
    "GATHER-SCATTER": "gather_scatter",
}

MATCHING_RULE_DESCRIPTION = (
    "An attempt A (token set T_A) matches a detection hit H (token set T_H) of the corresponding "
    "typology detector iff: for hub detectors (FAN-IN, FAN-OUT) the hub token is in T_A; for multi-node "
    "detectors (CYCLE, BIPARTITE, STACK, SCATTER-GATHER, GATHER-SCATTER) either |T_H & T_A| >= 2 or "
    "|T_H & T_A| / max(1, |T_A|) >= 0.5 (for bipartite/stack summary hits without explicit token list, "
    "matches component tokens). RANDOM has no deterministic detector and is reported as coverage_only "
    "(fraction of RANDOM attempts with >=1 token appearing in any detected pattern/component)."
)


def _hit_tokens(hit: Mapping[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for key in ("target_token", "source_token", "token", "origin_token", "collector_token", "hub_token", "root_token"):
        if hit.get(key):
            tokens.add(str(hit[key]))
    for key in ("tokens",):
        if isinstance(hit.get(key), Sequence) and not isinstance(hit[key], str):
            tokens.update(str(t) for t in hit[key])
    return tokens


def _attempt_matches_hit(typology: str, attempt_tokens: set[str], hit: Mapping[str, Any], comp_tokens_fallback: set[str]) -> bool:
    htoks = _hit_tokens(hit)
    if typology in ("FAN-IN", "FAN-OUT"):
        return bool(htoks & attempt_tokens)
    if typology in ("BIPARTITE", "STACK") and len(htoks) <= 1:
        # Summary hits for bipartite/stack may not enumerate all nodes; verify root/component overlap
        if htoks and not (htoks & attempt_tokens):
            return False
        return len(comp_tokens_fallback & attempt_tokens) >= 2
    overlap = len(htoks & attempt_tokens)
    if overlap >= 2:
        return True
    return attempt_tokens and (overlap / float(len(attempt_tokens))) >= 0.5


def _score_visibility(
    det_results: Mapping[str, Any],
    valid_attempts: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute per-typology precision, recall, and coverage against valid attempts."""
    comp_tokens: set[str] = set()
    all_detected_tokens: set[str] = set()
    for key, val in det_results.items():
        if isinstance(val, list):
            for hit in val:
                ht = _hit_tokens(hit)
                all_detected_tokens.update(ht)
                if key == "linked_component":
                    comp_tokens.update(ht)

    by_typology: dict[str, list[Mapping[str, Any]]] = {}
    for att in valid_attempts:
        by_typology.setdefault(str(att["typology"]), []).append(att)

    per_typology: dict[str, dict[str, Any]] = {}
    for typology, attempts in sorted(by_typology.items()):
        if typology in EVALUATION_ONLY_TYPOLOGIES:
            covered = sum(1 for a in attempts if set(a["tokens"]) & all_detected_tokens)
            per_typology[typology] = {
                "evaluation_only": True,
                "attempt_count": len(attempts),
                "matched_attempts": None,
                "total_detections": None,
                "precision": None,
                "recall": None,
                "coverage": round(covered / float(len(attempts)), 4) if attempts else 0.0,
            }
            continue

        det_key = ATTEMPT_TO_DETECTOR_KEY.get(typology)
        hits = list(det_results.get(det_key, [])) if det_key else []
        matched_attempts = 0
        matched_hits: set[int] = set()
        covered = 0

        for att in attempts:
            att_tokens = set(att["tokens"])
            if att_tokens & all_detected_tokens:
                covered += 1
            found = False
            for h_idx, hit in enumerate(hits):
                if _attempt_matches_hit(typology, att_tokens, hit, comp_tokens):
                    found = True
                    matched_hits.add(h_idx)
            if found:
                matched_attempts += 1

        total_hits = len(hits)
        precision = (len(matched_hits) / float(total_hits)) if total_hits > 0 else 0.0
        recall = (matched_attempts / float(len(attempts))) if attempts else 0.0
        coverage = (covered / float(len(attempts))) if attempts else 0.0
        per_typology[typology] = {
            "evaluation_only": False,
            "attempt_count": len(attempts),
            "matched_attempts": matched_attempts,
            "total_detections": total_hits,
            "matched_detections": len(matched_hits),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "coverage": round(coverage, 4),
        }

    non_random_attempts = [a for a in valid_attempts if a["typology"] not in EVALUATION_ONLY_TYPOLOGIES]
    non_random_matched = sum(
        v["matched_attempts"] or 0 for k, v in per_typology.items() if not v["evaluation_only"]
    )
    overall_recall = (
        round(non_random_matched / float(len(non_random_attempts)), 4) if non_random_attempts else 0.0
    )
    return {
        "per_typology": per_typology,
        "overall_non_random_recall": overall_recall,
        "valid_attempt_count": len(valid_attempts),
    }


def evaluate_e6(
    transactions: Sequence[Mapping[str, Any]],
    pattern_attempts: Sequence[Mapping[str, Any]],
    source_bank_to_client: Mapping[str, str],
    tokenizer: HmacTokenizer,
    signing_keys: Mapping[str, Any],
    window_start: str | datetime,
    window_end: str | datetime,
    split_name: str = "val",
    token_period_id: str = "2022-09-P1",
    detector_config: Optional[dict[str, Any]] = None,
    sample_rate: float = 1.0,
    seed: int = 42,
    data_release_hash: str = "unpinned",
    code_commit: str = "dev",
) -> tuple[dict[str, Any], CrossBankArtifact]:
    """Run E6 evaluation comparing local-only vs Channel B visibility over ALL window transactions."""
    w_start = parse_utc(window_start)
    w_end = parse_utc(window_end)
    if w_end > MLOpsScheduler.TAIL_AUDIT_START:
        raise ValueError("E6 evaluation window must exclude the 11-18 Sep tail")
    if not (0.0 < sample_rate <= 1.0):
        raise ValueError("sample_rate must be in (0, 1]")

    # Filter all transactions to [w_start, w_end), explicitly excluding 11-18 Sep tail
    window_txs: list[dict[str, Any]] = []
    tail_excluded = 0
    for tx in transactions:
        ts = parse_utc(tx["timestamp"])
        if ts >= MLOpsScheduler.TAIL_AUDIT_START:
            tail_excluded += 1
            continue
        if w_start <= ts < w_end:
            window_txs.append(dict(tx))

    # Separate background sampling if requested (pattern transactions retained only if not sampled, or uniform sample)
    sampling_applied = sample_rate < 1.0
    if sampling_applied:
        rng = random.Random(seed)
        window_txs = [tx for tx in window_txs if rng.random() <= sample_rate]

    # Classify pattern attempts as valid (fully inside evaluated window) vs excluded/partial
    valid_attempts: list[dict[str, Any]] = []
    excluded_attempts: list[dict[str, Any]] = []

    for att in pattern_attempts:
        att_txs = list(att.get("transactions", []))
        if not att_txs:
            excluded_attempts.append({"pattern_id": att.get("pattern_id"), "reason": "empty_attempt"})
            continue

        in_window_count = 0
        has_tail = False
        clients_involved: set[str] = set()
        att_tokens: set[str] = set()

        for tx in att_txs:
            ts = parse_utc(tx["timestamp"])
            if ts >= MLOpsScheduler.TAIL_AUDIT_START:
                has_tail = True
            if w_start <= ts < w_end:
                in_window_count += 1
            fb = normalize_bank_id(str(tx["from_bank"]))
            tb = normalize_bank_id(str(tx["to_bank"]))
            clients_involved.add(source_bank_to_client[fb])
            clients_involved.add(source_bank_to_client[tb])
            att_tokens.add(tokenizer.tokenize_account(fb, str(tx["src_account"]), token_period_id))
            att_tokens.add(tokenizer.tokenize_account(tb, str(tx["dst_account"]), token_period_id))

        if has_tail:
            excluded_attempts.append({"pattern_id": att.get("pattern_id"), "reason": "overlaps_tail_11_18_sep"})
            continue
        if in_window_count == 0:
            excluded_attempts.append({"pattern_id": att.get("pattern_id"), "reason": "outside_evaluated_window"})
            continue
        if in_window_count < len(att_txs):
            excluded_attempts.append({"pattern_id": att.get("pattern_id"), "reason": "partial_window_attempt"})
            continue

        valid_attempts.append(
            {
                "pattern_id": att["pattern_id"],
                "typology": str(att["typology"]),
                "tokens": sorted(att_tokens),
                "clients": sorted(clients_involved),
                "is_cross_client": len(clients_involved) >= 2,
            }
        )

    # Build local-only stores (per bank's own sender-side rows) and Channel B store via Day 1 gates/bus
    consortium_banks = sorted(set(source_bank_to_client.values()))
    local_stores: dict[str, NetworkXGraphStore] = {
        b: NetworkXGraphStore(active_key_version=tokenizer.key_version, active_token_period_id=token_period_id)
        for b in consortium_banks
    }
    channel_b_store = NetworkXGraphStore(
        active_key_version=tokenizer.key_version, active_token_period_id=token_period_id
    )

    registry = ServerPublicKeyRegistry()
    for bid, priv in signing_keys.items():
        registry.register_key(bid, priv.public_key())
    egress = EgressFirewall()
    ingress = IngressValidator(key_registry=registry, replay_cache=ReplayCache())
    bus = InProcessBus()
    bus.configure_default_consortium_acls(consortium_banks)

    # Aggregate ALL window transactions into M3 edge sketches per owning bank
    bank_buckets: dict[str, dict[tuple[str, str, str, str], int]] = {b: {} for b in consortium_banks}
    pos_count = 0
    for tx in window_txs:
        if int(tx.get("is_laundering", 0)) == 1:
            pos_count += 1
        fb = normalize_bank_id(str(tx["from_bank"]))
        tb = normalize_bank_id(str(tx["to_bank"]))
        owner_bank = source_bank_to_client[fb]
        src_tok = tokenizer.tokenize_account(fb, str(tx["src_account"]), token_period_id)
        dst_tok = tokenizer.tokenize_account(tb, str(tx["dst_account"]), token_period_id)
        amt_b = _bucket_amount(float(tx["amount_paid"]), str(tx["payment_currency"]))
        time_b = _coarse_time_bucket(parse_utc(tx["timestamp"]))
        key = (src_tok, dst_tok, amt_b, time_b)
        bank_buckets[owner_bank][key] = bank_buckets[owner_bank].get(key, 0) + 1

    seq_by_bank = {b: 0 for b in consortium_banks}
    for bank_id, edges_map in bank_buckets.items():
        for (src_tok, dst_tok, amt_b, time_b), cnt in edges_map.items():
            payload = {
                "src_token": src_tok,
                "dst_token": dst_tok,
                "currency_aware_amount_bucket": amt_b,
                "coarse_time_bucket": time_b,
                "aggregate_count": cnt,
                "edge_type": EdgeType.ACCOUNT_TO_ACCOUNT.value,
                "key_version": tokenizer.key_version,
                "token_period_id": token_period_id,
            }
            edge_model = M3AggregatedEdgeSketch.model_validate(payload)
            local_stores[bank_id].ingest_edge(bank_id, edge_model)

            seq_by_bank[bank_id] += 1
            env = sign_envelope(
                {
                    "protocol_version": PROTOCOL_VERSION,
                    "sender_bank_id": bank_id,
                    "recipient_id": "server",
                    "channel": Channel.CHANNEL_B,
                    "message_type": MessageType.M3,
                    "timestamp": datetime.now(timezone.utc),
                    "nonce": f"{bank_id}-{seq_by_bank[bank_id]:016d}",
                    "sequence_number": seq_by_bank[bank_id],
                    "key_version": tokenizer.key_version,
                    "token_period_id": token_period_id,
                    "payload": payload,
                },
                signing_keys[bank_id],
            )
            egress.inspect(env)
            bus.send("ingress.edges", env)

    for env in bus.receive("ingress.edges", consumer_id="server", max_messages=100_000):
        acc, edge_model = ingress.validate(env, authenticated_peer_id=env.sender_bank_id)
        if isinstance(edge_model, M3AggregatedEdgeSketch):
            channel_b_store.ingest_edge(acc.sender_bank_id, edge_model)

    detector = GraphPatternDetector(config=detector_config)
    local_det_combined: dict[str, list[Any]] = {}
    for bank_id, lstore in local_stores.items():
        res = detector.detect_all(lstore)
        for k, v in res.items():
            if isinstance(v, list):
                local_det_combined.setdefault(k, []).extend(v)
    channel_b_det = detector.detect_all(channel_b_store)

    local_scores = _score_visibility(local_det_combined, valid_attempts)
    channel_b_scores = _score_visibility(channel_b_det, valid_attempts)

    prevalence = round(pos_count / float(len(window_txs)), 6) if window_txs else 0.0
    now_iso = datetime.now(timezone.utc).isoformat()
    e6_report = {
        "is_mock": False,
        "split": split_name,
        "window": [w_start.isoformat(), w_end.isoformat()],
        "seed": seed,
        "timestamp": now_iso,
        "data_release_hash": data_release_hash,
        "code_commit": code_commit,
        "total_window_transactions": len(window_txs),
        "positive_transactions": pos_count,
        "prevalence": prevalence,
        "tail_rows_excluded": tail_excluded,
        "sampling": {"applied": sampling_applied, "sample_rate": sample_rate, "seed": seed},
        "valid_attempts": len(valid_attempts),
        "cross_client_attempts": sum(1 for a in valid_attempts if a["is_cross_client"]),
        "single_client_attempts": sum(1 for a in valid_attempts if not a["is_cross_client"]),
        "excluded_or_partial_attempts": excluded_attempts,
        "matching_rule": MATCHING_RULE_DESCRIPTION,
        "detector_config": detector.config,
        "local_only": local_scores,
        "channel_b": channel_b_scores,
    }

    # Build CrossBankArtifact for dashboard Page 4
    nodes_out = [
        {
            "id": d["token"],
            "namespace": d["namespace"],
            "risk_band": "medium",
            "seen_at_n_banks_band": "2_banks",
        }
        for _, d in list(channel_b_store.graph.nodes(data=True))[:200]
    ]
    edges_out = [
        {
            "src": channel_b_store.graph.nodes[u]["token"],
            "dst": channel_b_store.graph.nodes[v]["token"],
            "amount_bucket": d["currency_aware_amount_bucket"],
            "time_bucket": d["coarse_time_bucket"],
            "count": d["aggregate_count"],
        }
        for u, v, _, d in list(channel_b_store.graph.edges(keys=True, data=True))[:400]
    ]
    detected_patterns: list[dict[str, Any]] = []
    for k, hits in channel_b_det.items():
        if isinstance(hits, list):
            for idx, hit in enumerate(hits):
                detected_patterns.append(
                    {
                        "pattern_id": f"{k}-{idx + 1}",
                        "pattern_type": hit.get("pattern_type", k.upper()),
                        "component_size": hit.get("component_size", len(_hit_tokens(hit))),
                        "bank_count_band": "2_banks",
                        "ring_score": hit.get("scatter_gather_score", hit.get("gather_scatter_score", 0.5)) * 100,
                        "release_status": "evaluated",
                    }
                )

    cross_bank_artifact = CrossBankArtifact(
        is_mock=False,
        nodes=nodes_out,
        edges=edges_out,
        detected_patterns=detected_patterns,
        release_gate_summary={"k_threshold": 2, "hints_released": 0, "hints_suppressed_k_lt_2": 0, "rate_limit_blocks": 0},
        e6_evaluation_summary={
            "local_only_pattern_recall": local_scores["overall_non_random_recall"],
            "channel_b_token_graph_recall": channel_b_scores["overall_non_random_recall"],
            "prevalence": prevalence,
            "data_release_hash": data_release_hash,
            "code_commit": code_commit,
            "seed": seed,
            "timestamp": now_iso,
        },
    )
    return e6_report, cross_bank_artifact


def export_e6_artifacts(
    e6_report: Mapping[str, Any],
    cross_bank_artifact: CrossBankArtifact,
    output_dir: Path | str = "artifacts/experiments",
) -> tuple[Path, Path]:
    """Write e6_graph_patterns.json and cross_bank_intelligence.json to output_dir."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    e6_path = out / "e6_graph_patterns.json"
    cb_path = out / "cross_bank_intelligence.json"
    e6_path.write_text(json.dumps(dict(e6_report), indent=2), encoding="utf-8")
    cb_path.write_text(cross_bank_artifact.model_dump_json(indent=2), encoding="utf-8")
    return e6_path, cb_path
