"""Unit tests for E6 local-only vs. Channel B evaluation and artifact export."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ed25519

from backend.graph.eval_e6 import evaluate_e6, export_e6_artifacts
from backend.security.tokenizer import HmacTokenizer
from shared.schemas.artifacts import CrossBankArtifact


def test_eval_e6_uses_all_window_txs_excludes_partial_and_tail_and_scores_random_coverage(tmp_path: Path) -> None:
    tok = HmacTokenizer(secrets.token_bytes(32), "v1")
    signing_keys = {f"bank_{c}": ed25519.Ed25519PrivateKey.generate() for c in "ABCD"}
    bank_map = {"1": "bank_A", "2": "bank_B", "3": "bank_C", "4": "bank_D"}

    # Cross-bank 3-hop CYCLE spanning Banks A -> B -> C -> A (invisible to any single bank locally!)
    cycle_txs = [
        {
            "timestamp": datetime(2022, 9, 7, 1, 0, tzinfo=timezone.utc),
            "from_bank": "1",
            "src_account": "A1",
            "to_bank": "2",
            "dst_account": "B1",
            "amount_paid": 20000.0,
            "payment_currency": "US Dollar",
            "is_laundering": 1,
        },
        {
            "timestamp": datetime(2022, 9, 7, 7, 0, tzinfo=timezone.utc),
            "from_bank": "2",
            "src_account": "B1",
            "to_bank": "3",
            "dst_account": "C1",
            "amount_paid": 20000.0,
            "payment_currency": "US Dollar",
            "is_laundering": 1,
        },
        {
            "timestamp": datetime(2022, 9, 7, 13, 0, tzinfo=timezone.utc),
            "from_bank": "3",
            "src_account": "C1",
            "to_bank": "1",
            "dst_account": "A1",
            "amount_paid": 20000.0,
            "payment_currency": "US Dollar",
            "is_laundering": 1,
        },
    ]

    # Background non-pattern transactions (including a false-positive local fan-out/background flow)
    bg_txs = [
        {
            "timestamp": datetime(2022, 9, 7, 2, 0, tzinfo=timezone.utc),
            "from_bank": "4",
            "src_account": "D_BG",
            "to_bank": "1",
            "dst_account": f"A_BG_{i}",
            "amount_paid": 500.0,
            "payment_currency": "US Dollar",
            "is_laundering": 0,
        }
        for i in range(4)
    ]

    # Tail transaction (11-18 Sep) that MUST be excluded
    tail_tx = {
        "timestamp": datetime(2022, 9, 12, 1, 0, tzinfo=timezone.utc),
        "from_bank": "1",
        "src_account": "TAIL1",
        "to_bank": "2",
        "dst_account": "TAIL2",
        "amount_paid": 1000.0,
        "payment_currency": "US Dollar",
        "is_laundering": 1,
    }

    # Partial-window attempt (starts in val window, ends after val window)
    partial_txs = [
        cycle_txs[0],
        {
            "timestamp": datetime(2022, 9, 9, 2, 0, tzinfo=timezone.utc),
            "from_bank": "2",
            "src_account": "B1",
            "to_bank": "1",
            "dst_account": "A1",
            "amount_paid": 20000.0,
            "payment_currency": "US Dollar",
            "is_laundering": 1,
        },
    ]

    # RANDOM attempt (evaluation-only coverage)
    random_tx = {
        "timestamp": datetime(2022, 9, 7, 1, 0, tzinfo=timezone.utc),
        "from_bank": "1",
        "src_account": "A1",
        "to_bank": "2",
        "dst_account": "B1",
        "amount_paid": 20000.0,
        "payment_currency": "US Dollar",
        "is_laundering": 1,
    }

    patterns = [
        {"pattern_id": "pat-cycle-1", "typology": "CYCLE", "transactions": cycle_txs},
        {"pattern_id": "pat-partial", "typology": "CYCLE", "transactions": partial_txs},
        {"pattern_id": "pat-random-1", "typology": "RANDOM", "transactions": [random_tx]},
    ]

    e6_report, cb_artifact = evaluate_e6(
        transactions=cycle_txs + bg_txs + [tail_tx],
        pattern_attempts=patterns,
        source_bank_to_client=bank_map,
        tokenizer=tok,
        signing_keys=signing_keys,
        window_start="2022-09-07T00:00:00Z",
        window_end="2022-09-09T00:00:00Z",
        split_name="val",
        data_release_hash="test_hash",
        code_commit="test_commit",
    )

    assert e6_report["tail_rows_excluded"] == 1
    assert e6_report["total_window_transactions"] == 7  # 3 cycle + 4 bg (tail excluded)
    assert e6_report["valid_attempts"] == 2
    assert len(e6_report["excluded_or_partial_attempts"]) == 1
    assert e6_report["excluded_or_partial_attempts"][0]["reason"] == "partial_window_attempt"

    # Cross-bank CYCLE is invisible to local-only, detected by Channel B!
    assert e6_report["local_only"]["per_typology"]["CYCLE"]["recall"] == 0.0
    assert e6_report["channel_b"]["per_typology"]["CYCLE"]["recall"] == 1.0
    assert e6_report["channel_b"]["per_typology"]["CYCLE"]["precision"] == 1.0

    # RANDOM is coverage-only
    rnd = e6_report["channel_b"]["per_typology"]["RANDOM"]
    assert rnd["evaluation_only"] is True
    assert rnd["precision"] is None and rnd["recall"] is None
    assert rnd["coverage"] == 1.0

    e6_path, cb_path = export_e6_artifacts(e6_report, cb_artifact, output_dir=tmp_path)
    CrossBankArtifact.model_validate(json.loads(cb_path.read_text(encoding="utf-8")))
    assert e6_path.is_file()
