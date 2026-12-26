"""Unit tests for Channel B k >= 2 release gate, destination-token flagging, expiry, budgets & probing."""

from __future__ import annotations

import secrets

import pytest

from backend.graph.graph_store import NetworkXGraphStore
from backend.graph.release_gate import ChannelBReleaseGate, ReleaseGateDeniedError
from backend.security.tokenizer import HmacTokenizer
from shared.schemas.messages import CorroborationBand, EdgeType, M3AggregatedEdgeSketch, M4FlagReport, RiskBand


def _flag(token: str, ns: str = "acct", expiry: str = "2022-09-08T00_to_06") -> M4FlagReport:
    return M4FlagReport(
        token=token,
        token_namespace=ns,
        risk_band=RiskBand.HIGH,
        typology_category="CYCLE",
        coarse_reporting_period="2022-09-01",
        expiry_bucket=expiry,
        key_version="v1",
        token_period_id="2022-09-P1",
    )


def test_k_threshold_and_sending_bank_destination_flagging() -> None:
    tok = HmacTokenizer(hmac_key=secrets.token_bytes(32), key_version="v1")
    store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")
    gate = ChannelBReleaseGate(graph_store=store)

    # Destination account owned by bank_B, flagged by sending bank_A from its own transaction row
    dst_acct_token = tok.tokenize_account("2", "00099999", "2022-09-P1")
    src_acct_token = tok.tokenize_account("1", "00011111", "2022-09-P1")

    # Bank A sends an edge and flags the destination token from its transaction row
    store.ingest_edge(
        "bank_A",
        M3AggregatedEdgeSketch(
            src_token=src_acct_token,
            dst_token=dst_acct_token,
            currency_aware_amount_bucket="USD:10k_to_50k",
            coarse_time_bucket="2022-09-01T00_to_06",
            aggregate_count=2,
            edge_type=EdgeType.ACCOUNT_TO_ACCOUNT,
            key_version="v1",
            token_period_id="2022-09-P1",
        ),
    )
    store.ingest_flag("bank_A", _flag(dst_acct_token))
    # Repeated flag from the SAME bank_A must still count as k=1
    store.ingest_flag("bank_A", _flag(dst_acct_token))

    dec_k1 = gate.request_hints("bank_A", [dst_acct_token], current_bucket="2022-09-01T06_to_12")
    assert dec_k1[0].released is False
    assert dec_k1[0].reason_code == "INSUFFICIENT_CORROBORATION_K_LT_2"

    # Now destination bank_B independently flags its own account token -> k=2!
    store.ingest_flag("bank_B", _flag(dst_acct_token))

    dec_a = gate.request_hints("bank_A", [dst_acct_token], current_bucket="2022-09-01T06_to_12")
    dec_b = gate.request_hints("bank_B", [dst_acct_token], current_bucket="2022-09-01T06_to_12")
    assert dec_a[0].released is True and dec_a[0].hint is not None
    assert dec_b[0].released is True and dec_b[0].hint is not None
    assert dec_a[0].hint.corroboration_band == CorroborationBand.TWO_BANKS
    # Never exposes bank_A or bank_B identities in M6 payload
    hint_json = dec_a[0].hint.model_dump_json()
    assert "bank_A" not in hint_json and "bank_B" not in hint_json

    # Stable cached answer: if bank_C later flags the same token in the same period,
    # cached release remains TWO_BANKS (prevents exact count differencing)
    store.ingest_flag("bank_C", _flag(dst_acct_token))
    dec_cached = gate.request_hints("bank_A", [dst_acct_token], current_bucket="2022-09-01T12_to_18")
    assert dec_cached[0].reason_code == "RELEASED_CACHED"
    assert dec_cached[0].hint.corroboration_band == CorroborationBand.TWO_BANKS


def test_recipient_scope_probing_budget_rate_limit_and_expiry() -> None:
    store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")
    gate = ChannelBReleaseGate(
        graph_store=store,
        max_queries_per_period=10,
        max_queries_per_window=8,
        probing_threshold=2,
    )
    tok = "tok_target_0000000000000001"
    store.ingest_flag("bank_A", _flag(tok, expiry="2022-09-02T00_to_06"))
    store.ingest_flag("bank_B", _flag(tok, expiry="2022-09-02T00_to_06"))

    # bank_C never submitted tok -> denied and increments probing counter
    d1 = gate.request_hints("bank_C", [tok], current_bucket="2022-09-01T06_to_12")
    assert d1[0].released is False and d1[0].reason_code == "TOKEN_NOT_IN_SUBMITTED_SCOPE"

    # 2nd out-of-scope query trips probing_threshold=2; 3rd query is blocked upfront
    gate.request_hints("bank_C", [tok], current_bucket="2022-09-01T06_to_12")
    with pytest.raises(ReleaseGateDeniedError, match="PROBING_DETECTED_BLOCKED"):
        gate.request_hints("bank_C", [tok], current_bucket="2022-09-01T06_to_12")

    # Expiry at 2022-09-02T00_to_06 evicts the flags -> bank_A gets NO_ACTIVE_FLAGS
    d_exp = gate.request_hints("bank_A", [tok], current_bucket="2022-09-02T00_to_06")
    assert d_exp[0].released is False and d_exp[0].reason_code == "NO_ACTIVE_FLAGS"

    # Rate limit enforced for bank_A (max_queries_per_window=8)
    for _ in range(7):
        gate.request_hints("bank_A", [tok], current_bucket="2022-09-02T00_to_06")
    with pytest.raises(ReleaseGateDeniedError, match="RATE_LIMIT_EXCEEDED"):
        gate.request_hints("bank_A", [tok], current_bucket="2022-09-02T00_to_06")


def test_graph_store_namespace_and_version_isolation() -> None:
    store = NetworkXGraphStore(active_key_version="v1", active_token_period_id="2022-09-P1")
    shared_hex = "a" * 64
    store.ingest_flag("bank_A", _flag(shared_hex, ns="acct"))
    store.ingest_flag("bank_B", _flag(shared_hex, ns="entity"))

    # Separate namespaces never corroborate each other
    assert store.get_token_corroboration(shared_hex, namespace="acct")["distinct_bank_count"] == 1
    assert store.get_token_corroboration(shared_hex, namespace="entity")["distinct_bank_count"] == 1

    with pytest.raises(ValueError, match="Mismatched key_version"):
        store.ingest_flag(
            "bank_A",
            M4FlagReport(
                token=shared_hex,
                token_namespace="acct",
                risk_band=RiskBand.HIGH,
                typology_category="CYCLE",
                coarse_reporting_period="2022-09-01",
                expiry_bucket="2022-09-08T00_to_06",
                key_version="v2",
                token_period_id="2022-09-P1",
            ),
        )
