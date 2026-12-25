"""Unit tests for strict HI-Small_Patterns.txt state-machine parser and lossless joiner."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from ml.data.entity_index import enrich_transactions_with_keys
from ml.data.parse_patterns import (
    ALLOWED_TYPOLOGIES,
    PatternParseError,
    parse_patterns_file,
    reconcile_patterns_with_transactions,
)
from ml.data.partition import attach_partition_ownership, compute_lpt_mapping
from ml.data.profile_hi_small import load_raw_transactions_strict

TX_HEADER = (
    "Timestamp,From Bank,Account,To Bank,Account,Amount Received,"
    "Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering"
)


def _sample_row(
    ts: str = "2022/09/02 10:00",
    from_bank: str = "001",
    src: str = "A1",
    to_bank: str = "002",
    dst: str = "B1",
    amt_recv: str = "0.00012345",
    recv_ccy: str = "Bitcoin",
    amt_paid: str = "0.00012345",
    paid_ccy: str = "Bitcoin",
    fmt: str = "Bitcoin",
    label: str = "1",
) -> str:
    return ",".join([ts, from_bank, src, to_bank, dst, amt_recv, recv_ccy, amt_paid, paid_ccy, fmt, label])


def test_parse_all_eight_typologies_and_positions(tmp_path: Path) -> None:
    lines: list[str] = []
    for i, typology in enumerate(sorted(ALLOWED_TYPOLOGIES)):
        lines.append(f"BEGIN LAUNDERING ATTEMPT - {typology}: test detail {i}")
        lines.append(_sample_row(ts=f"2022/09/0{i + 1} 10:00"))
        lines.append(_sample_row(ts=f"2022/09/0{i + 1} 10:05"))
        lines.append(f"END LAUNDERING ATTEMPT - {typology}")
        lines.append("")

    pat_file = tmp_path / "patterns.txt"
    pat_file.write_text("\n".join(lines), encoding="utf-8")

    df, summary = parse_patterns_file(pat_file)
    assert summary["total_attempts"] == 8
    assert summary["total_transaction_entries"] == 16
    assert set(summary["attempts_by_typology"].keys()) == ALLOWED_TYPOLOGIES
    assert df.filter(pl.col("pattern_id") == 1)["tx_position"].to_list() == [0, 1]


@pytest.mark.parametrize(
    "bad_content,match",
    [
        (
            "BEGIN LAUNDERING ATTEMPT - FAN-IN\n"
            + _sample_row()
            + "\nBEGIN LAUNDERING ATTEMPT - CYCLE\n"
            + _sample_row()
            + "\nEND LAUNDERING ATTEMPT - CYCLE\nEND LAUNDERING ATTEMPT - FAN-IN\n",
            "Nested BEGIN",
        ),
        (
            "END LAUNDERING ATTEMPT - FAN-IN\n",
            "Unmatched END",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - FAN-IN\n" + _sample_row() + "\nEND LAUNDERING ATTEMPT - CYCLE\n",
            "Mismatched END",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - STACK\nEND LAUNDERING ATTEMPT - STACK\n",
            "Empty laundering attempt",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - UNKNOWN-TYPE\n" + _sample_row() + "\nEND LAUNDERING ATTEMPT - UNKNOWN-TYPE\n",
            "Unknown laundering typology",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - CYCLE\n2022/09/01 10:00,bad,row\nEND LAUNDERING ATTEMPT - CYCLE\n",
            "Malformed pattern transaction row",
        ),
        (
            "stray line outside block\n",
            "outside BEGIN/END block",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - CYCLE\n" + _sample_row() + "\n\nEND LAUNDERING ATTEMPT - CYCLE\n",
            "Unexpected blank line",
        ),
        (
            "BEGIN LAUNDERING ATTEMPT - CYCLE\n" + _sample_row() + "\n",
            "Unexpected EOF",
        ),
    ],
)
def test_strict_state_machine_rejections(tmp_path: Path, bad_content: str, match: str) -> None:
    pat_file = tmp_path / "bad_patterns.txt"
    pat_file.write_text(bad_content, encoding="utf-8")
    with pytest.raises(PatternParseError, match=match):
        parse_patterns_file(pat_file)


def test_lossless_join_multi_membership_and_unmatched_positive(tmp_path: Path) -> None:
    row_btc = _sample_row(amt_recv="0.00012345", amt_paid="0.00012345")
    row_btc_nearby = _sample_row(amt_recv="0.00012349", amt_paid="0.00012349")  # Differs only at 8th decimal!
    row_pos_no_pattern = _sample_row(ts="2022/09/04 12:00", src="X1", dst="Y1", amt_recv="50.00", amt_paid="50.00")
    row_ghost = _sample_row(ts="2022/09/05 12:00", src="GHOST", dst="GHOST2", amt_recv="99.00", amt_paid="99.00")

    tx_file = tmp_path / "tx.csv"
    tx_file.write_text(
        TX_HEADER + "\n" + "\n".join([row_btc, row_btc_nearby, row_pos_no_pattern]) + "\n",
        encoding="utf-8",
    )

    # row_btc appears in TWO attempts (multi-membership); row_ghost does not exist in tx.csv.
    pat_file = tmp_path / "patterns.txt"
    pat_file.write_text(
        "\n".join(
            [
                "BEGIN LAUNDERING ATTEMPT - CYCLE",
                row_btc,
                "END LAUNDERING ATTEMPT - CYCLE",
                "BEGIN LAUNDERING ATTEMPT - STACK",
                row_btc,
                row_ghost,
                "END LAUNDERING ATTEMPT - STACK",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    tx_raw, _ = load_raw_transactions_strict(tx_file)
    tx_keyed = enrich_transactions_with_keys(tx_raw)
    mapping_df = compute_lpt_mapping(tx_keyed)
    tx_owned = attach_partition_ownership(tx_keyed, mapping_df)

    patterns_df, parse_summary = parse_patterns_file(pat_file)
    memberships, report = reconcile_patterns_with_transactions(
        patterns_df=patterns_df,
        parse_summary=parse_summary,
        tx_owned=tx_owned,
        tail_start_utc=dt.datetime(2022, 9, 11, tzinfo=dt.timezone.utc),
        output_parquet=tmp_path / "pattern_memberships.parquet",
        report_out_json=tmp_path / "pattern_report.json",
    )

    # Both memberships for row_btc must be preserved.
    assert memberships.height == 3
    btc_matches = memberships.filter(pl.col("raw_row_id") == 0)
    assert btc_matches.height == 2
    assert set(btc_matches["typology"].to_list()) == {"CYCLE", "STACK"}

    # row_btc_nearby must NOT collide with row_btc (no float truncation).
    assert memberships.filter(pl.col("raw_row_id") == 1).height == 0

    # row_ghost reported explicitly as unmatched.
    assert report["join_reconciliation"]["matched_entries"] == 2
    assert report["join_reconciliation"]["unmatched_entries"] == 1

    # Positive laundering rows without pattern remain counted as positive labels (2 of 3).
    pos_rec = report["positive_label_reconciliation"]
    assert pos_rec["total_is_laundering_1_rows"] == 3
    assert pos_rec["positive_rows_with_pattern_membership"] == 1
    assert pos_rec["positive_rows_without_pattern_membership"] == 2
