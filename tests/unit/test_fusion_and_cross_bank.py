"""Unit tests for ML-1 Day 3: cross_bank_features.py & fusion.py (Graph XGB + LR stacker)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ml.features.cross_bank_features import (
    CROSS_BANK_FEATURE_COLUMNS,
    empty_cross_bank_features,
    encode_m6_hint_to_features,
    join_m6_hints_locally,
)
from ml.models.fusion import (
    FUSION_INPUT_COLUMNS,
    GraphXGBoostModel,
    LocalFusionStacker,
    build_fusion_matrix,
    compute_ring_score,
)
from shared.schemas.messages import CorroborationBand, M6CrossBankHint


def _make_hint(
    token: str,
    corroboration: CorroborationBand = CorroborationBand.TWO_BANKS,
    seen_band: str = "2_banks",
    comp_bucket: str = "6_to_15",
    in_ring: bool = True,
    score_band: str = "high",
) -> M6CrossBankHint:
    return M6CrossBankHint(
        token=token,
        hint_version="v1",
        corroboration_band=corroboration,
        seen_at_n_banks_band=seen_band,
        component_size_bucket=comp_bucket,
        in_known_ring=in_ring,
        graph_detector_score_band=score_band,
        pattern_types=["CYCLE"],
        expiry_bucket="2022-09-10T00",
    )


def test_encode_m6_hint_produces_approved_features() -> None:
    hint = _make_hint("tok_acct_000000000001", CorroborationBand.THREE_PLUS_BANKS, "3_plus_banks")
    feats = encode_m6_hint_to_features(hint)
    assert list(feats.keys()) == CROSS_BANK_FEATURE_COLUMNS
    assert feats["seen_at_n_banks"] == 3.0
    assert feats["component_bank_count"] == 3.0
    assert feats["in_known_ring"] == 1.0
    assert feats["graph_detector_score"] == pytest.approx(0.80)
    assert 0.0 <= feats["neighbour_risk_global"] <= 1.0


def test_join_m6_hints_scopes_locally_and_drops_raw_ids() -> None:
    tx_df = pl.DataFrame(
        {
            "raw_row_id": [1, 2, 3],
            "src_entity_key": ["bank0|acct1", "bank0|acct2", "bank0|acct3"],
            "dst_entity_key": ["bank0|acct2", "bank0|acct3", "bank0|acct4"],
        }
    )
    local_token_map = {
        "bank0|acct1": "tok_acct_111111111111",
        "bank0|acct2": "tok_acct_222222222222",
        "bank0|acct3": "tok_acct_333333333333",
        "bank0|acct4": "tok_acct_444444444444",
    }
    hints = [
        _make_hint("tok_acct_111111111111", score_band="medium", in_ring=False),
        _make_hint("tok_acct_222222222222", score_band="critical", in_ring=True),
        _make_hint("tok_acct_999999999999", score_band="critical", in_ring=True),  # out of scope
    ]
    out_df, meta = join_m6_hints_locally(tx_df, hints, local_token_map=local_token_map)
    assert out_df.columns == ["raw_row_id", *CROSS_BANK_FEATURE_COLUMNS]
    assert meta["hints_in_scope"] == 2
    assert meta["hints_ignored_out_of_scope"] == 1
    assert meta["rows_matched"] == 2
    assert meta["raw_ids_emitted"] is False
    # Row 0 has both acct1 (medium) and acct2 (critical) -> element-wise max picks critical
    assert out_df["graph_detector_score"][0] == pytest.approx(0.95)
    assert out_df["in_known_ring"][0] == pytest.approx(1.0)
    # Row 2 has no matched tokens -> neutral zero
    assert out_df["seen_at_n_banks"][2] == pytest.approx(0.0)


def test_empty_hints_returns_zeros() -> None:
    df = empty_cross_bank_features([10, 20, 30])
    assert df.columns == ["raw_row_id", *CROSS_BANK_FEATURE_COLUMNS]
    assert df.shape == (3, 7)
    for col in CROSS_BANK_FEATURE_COLUMNS:
        assert float(df[col].sum()) == 0.0


def test_graph_xgboost_and_lr_stacker_roundtrip(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    n_tr, n_va, n_te = 200, 120, 80
    n_graph = 12

    X_tr = rng.normal(size=(n_tr, n_graph)).astype(np.float32)
    y_tr = (X_tr[:, 0] + X_tr[:, 1] > 1.2).astype(np.int32)
    X_va = rng.normal(size=(n_va, n_graph)).astype(np.float32)
    y_va = (X_va[:, 0] + X_va[:, 1] > 1.2).astype(np.int32)
    X_te = rng.normal(size=(n_te, n_graph)).astype(np.float32)

    g_names = [f"g_{i}" for i in range(n_graph)]
    gxgb = GraphXGBoostModel("bank_A", g_names, seed=42, n_estimators=25, max_depth=3)

    # Forbid calibrating on test split
    with pytest.raises(ValueError):
        gxgb.fit(X_tr, y_tr, X_val=X_va, y_val=y_va, val_split_name="test")

    gxgb.fit(X_tr, y_tr, X_val=X_va, y_val=y_va, val_split_name="val")
    s_graph_va = gxgb.predict_proba(X_va)
    s_graph_te = gxgb.predict_proba(X_te)
    assert s_graph_va.shape == (n_va,)
    assert np.all((s_graph_va >= 0.0) & (s_graph_va <= 1.0))

    g_path = tmp_path / "graph_xgb_bank_A.json"
    gxgb.save(g_path)
    gxgb_loaded = GraphXGBoostModel.load(g_path)
    assert np.allclose(gxgb_loaded.predict_proba(X_te), s_graph_te, atol=1e-6)

    # LR fusion stacker
    s_local_va = np.clip(0.3 + 0.5 * y_va + rng.normal(0, 0.15, size=n_va), 0.0, 1.0)
    s_global_va = np.clip(0.25 + 0.45 * y_va + rng.normal(0, 0.15, size=n_va), 0.0, 1.0)
    cb_va = np.abs(rng.normal(size=(n_va, len(CROSS_BANK_FEATURE_COLUMNS))))
    X_fus_va = build_fusion_matrix(s_local_va, s_global_va, s_graph_va, cb_va)

    s_local_te = np.clip(rng.uniform(size=n_te), 0.0, 1.0)
    s_global_te = np.clip(rng.uniform(size=n_te), 0.0, 1.0)
    cb_te = np.abs(rng.normal(size=(n_te, len(CROSS_BANK_FEATURE_COLUMNS))))
    X_fus_te = build_fusion_matrix(s_local_te, s_global_te, s_graph_te, cb_te)

    stacker = LocalFusionStacker("bank_A", feature_names=FUSION_INPUT_COLUMNS, seed=42)
    with pytest.raises(ValueError):
        stacker.fit(X_fus_va, y_va, fit_split_name="test")

    meta = stacker.fit(X_fus_va, y_va, fit_split_name="val")
    assert meta["oof_folds"] >= 2
    assert "fpr_0.050" in stacker.thresholds

    preds_te = stacker.predict_proba(X_fus_te)
    assert preds_te.shape == (n_te,)
    assert np.all((preds_te >= 0.0) & (preds_te <= 1.0))

    s_path = tmp_path / "fusion_lr_bank_A.json"
    stacker.save(s_path)
    stacker_loaded = LocalFusionStacker.load(s_path)
    assert np.allclose(stacker_loaded.predict_proba(X_fus_te), preds_te, atol=1e-9)


def test_compute_ring_score_bounds() -> None:
    low = compute_ring_score(0.0, 0.0, 0.0, 0.0, 0.0)
    high = compute_ring_score(1.0, 1.0, 4.0, 50.0, 1.0)
    assert float(low) == 0.0
    assert float(high) == 100.0
