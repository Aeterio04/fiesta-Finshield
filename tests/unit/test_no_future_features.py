"""Unit tests for causal no-future-leakage features, currency scaling, calibration guards, and SHAP."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ml.explain.shap_explainer import EXPLANATION_SOURCE, explain_top_k_alerts
from ml.features.currency import fit_currency_scaling_constants
from ml.features.local_graph_features import compute_local_graph_features
from ml.features.schema import (
    SHARED_CORE_COLUMNS,
    assert_no_forbidden_columns,
    compute_feature_schema_hash,
    validate_shared_core_df,
)
from ml.features.transaction_features import TRANSACTION_FEATURE_COLUMNS, compute_transaction_features
from ml.features.windows import ALL_WINDOW_COLUMNS, compute_rolling_and_flow_features
from ml.models.calibration import apply_calibrator, fit_calibrator, select_operating_thresholds
from ml.models.local_xgboost import LocalXGBoostModel


def _make_toy_events(include_future_spike: bool = False, flip_val_label: bool = False) -> pl.DataFrame:
    rows = [
        # t = 10:00 (two same-minute rows from A->B and C->A)
        ("2022-09-02T10:00:00Z", "10::A", "10::B", 100.0, "US Dollar", 100.0, "US Dollar", "ACH", 0),
        ("2022-09-02T10:00:00Z", "10::C", "10::A", 50.0, "Euro", 55.0, "US Dollar", "Wire", 1),
        # t = 10:30 (within 1h of 10:00; query target!)
        ("2022-09-02T10:30:00Z", "10::A", "10::D", 75.0, "US Dollar", 75.0, "US Dollar", "ACH", 0),
        # t = 10:30 (same minute as query target!)
        ("2022-09-02T10:30:00Z", "10::A", "10::E", 5000.0, "US Dollar", 5000.0, "US Dollar", "Wire", 0),
        # Val period row (2022-09-07 12:00)
        ("2022-09-07T12:00:00Z", "10::D", "10::A", 200.0, "US Dollar", 200.0, "US Dollar", "ACH", 1 if flip_val_label else 0),
        # Test period row querying C's neighbor A (after val)
        ("2022-09-09T09:00:00Z", "10::D", "10::B", 120.0, "US Dollar", 120.0, "US Dollar", "ACH", 0),
    ]
    if include_future_spike:
        rows.append(("2022-09-02T10:31:00Z", "10::A", "10::Z", 9_999_999.0, "US Dollar", 9_999_999.0, "US Dollar", "Wire", 1))
        rows.append(("2022-09-02T10:30:00Z", "10::F", "10::A", 8_888_888.0, "US Dollar", 8_888_888.0, "US Dollar", "Wire", 1))

    recs = []
    for idx, (ts_s, src_k, dst_k, ar, rc, ap, pc, fmt, lbl) in enumerate(rows):
        recs.append(
            {
                "raw_row_id": idx,
                "timestamp_utc": dt.datetime.fromisoformat(ts_s.replace("Z", "+00:00")),
                "src_entity_key": src_k,
                "dst_entity_key": dst_k,
                "amount_received": ar,
                "receiving_currency": rc,
                "amount_paid": ap,
                "payment_currency": pc,
                "payment_format": fmt,
                "is_laundering": lbl,
            }
        )
    return pl.DataFrame(recs).with_columns(pl.col("timestamp_utc").dt.cast_time_unit("ms"))


def test_currency_scaling_rejects_non_train_and_no_usd(tmp_path: Path) -> None:
    df = _make_toy_events()
    with pytest.raises(ValueError, match="train"):
        fit_currency_scaling_constants([df], output_path=None, fit_split_name="val")

    consts = fit_currency_scaling_constants([df], output_path=tmp_path / "ccy.json", fit_split_name="train")
    assert consts["allow_silent_usd_conversion"] is False
    tx_feats = compute_transaction_features(df, consts)
    assert tx_feats.columns == TRANSACTION_FEATURE_COLUMNS
    assert not any(c.endswith("_usd") for c in tx_feats.columns)


def test_rolling_windows_strictly_earlier_and_same_minute_shuffle_invariant() -> None:
    df1 = _make_toy_events(include_future_spike=False)
    consts = fit_currency_scaling_constants([df1], output_path=None, fit_split_name="train")

    def _run_pipeline(df_in: pl.DataFrame) -> pl.DataFrame:
        tx_plus = compute_transaction_features(df_in, consts, keep_volume_units=True)
        full_vol = pl.concat([df_in, tx_plus.select(["_paid_vol_unit", "_recv_vol_unit"])], how="horizontal")
        win = compute_rolling_and_flow_features(full_vol)
        lg = compute_local_graph_features(
            full_vol, train_end_utc=dt.datetime(2022, 9, 7, 0, 0, tzinfo=dt.timezone.utc)
        )
        return pl.concat([df_in.select(["raw_row_id"]), win, lg], how="horizontal").sort("raw_row_id")

    base = _run_pipeline(df1)

    # 1. Row at t=10:00 (raw_row_id=0) has NO strictly-earlier history -> counts == 0.
    r0 = base.filter(pl.col("raw_row_id") == 0)
    assert r0["src_1h_tx_count"][0] == 0.0
    assert r0["local_in_degree"][0] == 0.0

    # 2. Row at t=10:30 (raw_row_id=2, src=10::A) sees 10:00 out-tx (1) and 10:00 in-tx (1),
    #    and strictly EXCLUDES the same-minute 10:30 sibling (raw_row_id=3).
    r2 = base.filter(pl.col("raw_row_id") == 2)
    assert r2["src_1h_tx_count"][0] == 1.0
    assert r2["out_to_in_tx_count_ratio"][0] == pytest.approx(1.0)
    assert r2["time_since_prev_incoming_sec"][0] == pytest.approx(1800.0)
    assert r2["local_relay_indicator"][0] == 1.0
    # At 10:00, 10::C -> 10::A had label=1 in train, so at 10:30 A's neighbor C is flagged!
    assert r2["local_flagged_neighbour_band_count"][0] == 1.0

    # 3. Same-minute row shuffling must produce IDENTICAL features for every raw_row_id!
    df_shuffled = df1.sort("src_entity_key", descending=True)
    shuffled_res = _run_pipeline(df_shuffled)
    for col in ALL_WINDOW_COLUMNS:
        assert np.allclose(base[col].to_numpy(), shuffled_res[col].to_numpy(), atol=1e-6)

    # 4. Injecting massive future & same-minute spikes must NOT change features for rows 0..3.
    df_spike = _make_toy_events(include_future_spike=True)
    spike_res = _run_pipeline(df_spike).filter(pl.col("raw_row_id") <= 3)
    base_early = base.filter(pl.col("raw_row_id") <= 3)
    for col in ALL_WINDOW_COLUMNS + ["local_in_degree", "local_out_degree", "local_component_size"]:
        assert np.allclose(base_early[col].to_numpy(), spike_res[col].to_numpy(), atol=1e-6)


def test_val_label_flip_causes_zero_change_in_flagged_neighbor_features() -> None:
    df_orig = _make_toy_events(flip_val_label=False)
    df_flip = _make_toy_events(flip_val_label=True)
    consts = fit_currency_scaling_constants([df_orig], output_path=None, fit_split_name="train")
    train_end = dt.datetime(2022, 9, 7, 0, 0, tzinfo=dt.timezone.utc)

    def _lg(df_in: pl.DataFrame) -> np.ndarray:
        tx_plus = compute_transaction_features(df_in, consts, keep_volume_units=True)
        full_vol = pl.concat([df_in, tx_plus.select(["_paid_vol_unit", "_recv_vol_unit"])], how="horizontal")
        return compute_local_graph_features(full_vol, train_end_utc=train_end)["local_flagged_neighbour_band_count"].to_numpy()

    assert np.array_equal(_lg(df_orig), _lg(df_flip))


def test_schema_validator_forbidden_fields_and_hash_parity() -> None:
    with pytest.raises(ValueError, match="Forbidden/leakage"):
        assert_no_forbidden_columns(SHARED_CORE_COLUMNS + ["Is Laundering"])
    with pytest.raises(ValueError, match="USD-named"):
        assert_no_forbidden_columns(SHARED_CORE_COLUMNS + ["amount_paid_usd"])

    df = _make_toy_events()
    consts = fit_currency_scaling_constants([df], output_path=None, fit_split_name="train")
    tx_plus = compute_transaction_features(df, consts, keep_volume_units=True)
    full_vol = pl.concat([df, tx_plus.select(["_paid_vol_unit", "_recv_vol_unit"])], how="horizontal")
    win = compute_rolling_and_flow_features(full_vol)
    shared_df = pl.concat([tx_plus.select(TRANSACTION_FEATURE_COLUMNS), win], how="horizontal")

    assert len(SHARED_CORE_COLUMNS) == 55
    h1 = validate_shared_core_df(shared_df, consts["constants_sha256"])
    h2 = compute_feature_schema_hash(
        SHARED_CORE_COLUMNS,
        {c: str(shared_df[c].dtype) for c in SHARED_CORE_COLUMNS},
        consts["constants_sha256"],
    )
    assert h1 == h2


def test_calibration_guards_and_honest_shap() -> None:
    rng = np.random.default_rng(42)
    X = rng.normal(size=(120, 6)).astype(np.float32)
    y = (rng.random(120) < 0.15).astype(np.int32)
    y[:5] = 1
    X[:5, 0] += 2.5

    xgb_m = LocalXGBoostModel("bank_A", [f"f{i}" for i in range(6)], n_estimators=10, early_stopping_rounds=5)
    xgb_m.fit(X, y)
    probs = xgb_m.predict_proba(X)

    with pytest.raises(ValueError, match="validation"):
        fit_calibrator(probs, y, fit_split_name="test")
    with pytest.raises(ValueError, match="validation"):
        select_operating_thresholds(y, probs, fit_split_name="test")

    cal = fit_calibrator(probs, y, fit_split_name="val", method="auto")
    cal_p = apply_calibrator(cal, probs)
    assert np.all((cal_p >= 0.0) & (cal_p <= 1.0))

    thrs = select_operating_thresholds(y, cal_p, fit_split_name="val")
    assert "fpr_0.050" in thrs

    shap_out = explain_top_k_alerts(
        xgb_m.model, X, [f"f{i}" for i in range(6)], scores=cal_p, top_k_alerts=5, top_k_features=5
    )
    assert shap_out["explanation_source"] == EXPLANATION_SOURCE
    assert "local XGBoost score only" in shap_out["disclaimer"]
    assert len(shap_out["rows"]) == 5
    assert len(shap_out["rows"][0]["top_reasons"]) == 5
