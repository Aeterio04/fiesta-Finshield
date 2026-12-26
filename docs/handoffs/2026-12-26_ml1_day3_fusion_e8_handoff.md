# ML-1 Day 3 Handoff — Cross-Bank M6 Join, Graph XGBoost (`s_graph`) + LR Fusion & E8 Ready

- **Date:** 2026-12-26
- **From:** `ML-1` (`ml` branch)
- **To:** `BE-1`, `BE-3`, `ML-2`
- **Status:** Implemented & verified on synthetic fixtures (awaiting local `.venv` + `HI-Small` artifacts and `BE-1` `M6` hints to run `e8_ablations.py` on full data).

## Implemented Modules

- `ml/features/cross_bank_features.py` — Validates `M6CrossBankHint` payloads, encodes the 6 approved cross-bank features (`seen_at_n_banks`, `neighbour_risk_global`, `component_size`, `component_bank_count`, `in_known_ring`, `graph_detector_score`), enforces bank-local token scoping, takes element-wise max across src/dst, returns zero raw IDs, and falls back to neutral zeros when hints are absent.
- `ml/models/fusion.py` —
  - `GraphXGBoostModel`: dedicated per-bank XGBoost classifier over `[local_graph, cross_bank_m6]` calibrated strictly on `val` to produce `s_graph`.
  - `LocalFusionStacker`: per-bank Logistic Regression stacking head combining `[s_local, s_global, s_graph, *CROSS_BANK_FEATURE_COLUMNS]`, fit strictly on `val` (7–8 Sep) with stratified OOF CV diagnostics and frozen validation-only operating thresholds. Pure JSON save/load.
  - `compute_ring_score`: normalized `0–100` ring severity score.
- `ml/experiments/e8_ablations.py` — 4-stage ablation (`txn_only`, `plus_local_graph`, `plus_cross_bank_graph`, `full_fusion`) on untouched 9–10 Sep Test set; exports `artifacts/experiments/e8_ablations.json` and `artifacts/experiments/investigation_alerts.json` (token-only IDs, XGBoost-only top-5 SHAP disclaimer).
- `tests/unit/test_fusion_and_cross_bank.py` — Unit tests for M6 encoding/scoping, zero-hint fallback, `GraphXGBoostModel`, `LocalFusionStacker`, leakage guards, and `compute_ring_score`.

## Consumer Notes

### For `BE-1`
- Drop per-bank `M6` hint JSON files at `artifacts/data/m6_hints/m6_hints_{bank_id}_{split}.json` (or `m6_hints_{bank_id}.json`) matching `shared.schemas.messages.M6CrossBankHint`, and per-bank local token maps at `artifacts/models/token_map_{bank_id}.json`.

### For `BE-3`
- Run `python -m ml.experiments.e8_ablations` (once data/features/E1/E2 artifacts exist locally) to generate `artifacts/experiments/e8_ablations.json` and `artifacts/experiments/investigation_alerts.json` for Pages 5 & 6.

## Verification Notes
- AST syntax verified for all 4 new files.
- Runtime verified on Python 3.13 (`numpy`, `scikit-learn`, `xgboost`, `pydantic`): M6 encoding, `GraphXGBoostModel` + `val` calibration + JSON round-trip, `LocalFusionStacker` OOF LR + `val`-only guard + JSON round-trip, and `compute_ring_score` bounds (`OOF PR-AUC: 1.0`, `Brier: 0.0032` on synthetic data).
- Full `pytest` suite (including `polars` join tests) still needs to be run inside the project's `.venv` with `polars`, `shap`, and `pytest` installed.
