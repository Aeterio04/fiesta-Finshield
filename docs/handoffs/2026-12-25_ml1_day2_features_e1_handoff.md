# ML-1 Day 2 Handoff — Frozen Shared Features, Scalers, Calibrated Baselines & E1 Ready

- **Date:** 2026-12-25
- **From:** `ML-1` (`ml` branch)
- **To:** `ML-2`, `BE-1`, `BE-3`
- **Status:** Complete locally under `artifacts/` (git-ignored). Regenerate deterministically via `.venv/bin/python -m ml.features.schema` followed by `.venv/bin/python -m ml.experiments.e1_baselines`.

## Key Artifact Locations & Hashes

- `artifacts/data/currency_scaling_constants.json` (`sha256`: `f6b790be8ed06286d51c5e584e6e541abe14951fe6060650669b9291fbbf0654`, train-only, `allow_silent_usd_conversion=false`)
- `artifacts/data/mlp_feature_scaler.json` (`sha256`: `a6f048d86b009f990c40b82af74ed01a02e728da46e8776ccb0af8d8c208ae3c`, train-only log1p + z-score clipped `[-10, 10]`)
- `artifacts/data/feature_schema_manifest.json` (`schema_sha256`: `cd154ec5dac8f90b49afcaee35593a3c9351f5586c988968e6be909e6083089b`, verified identical across `bank_A`–`bank_D`)
- `artifacts/data/features/bank_{A..D}_{train,val,test}_shared.parquet` (`raw_row_id`, 55 `SHARED_CORE_COLUMNS`, `is_laundering`)
- `artifacts/data/features/bank_{A..D}_{train,val,test}_local_graph.parquet` (`raw_row_id`, 6 `LOCAL_GRAPH_COLUMNS`)
- `artifacts/data/predictions/bank_{A..D}_{val,test}_e1_preds.parquet` (calibrated & raw `LocalXGBoost` + `LocalOnlyMLP` scores for Day 3 `fusion.py`)
- `artifacts/models/local_xgb_{bank_A..D}.json`, `local_xgb_shared_{bank_A..D}.json`, `local_mlp_{bank_A..D}.pt`, `calibration_{bank_A..D}.json`
- `artifacts/experiments/e1_baselines.json` (run report: `docs/runs/2026-12-25_e1_baselines_run.md`)

## Consumer Notes

### For `ML-2` (Experiments `E2` & `E3`)
- Load `artifacts/data/features/{bank_id}_{split}_shared.parquet`, select `SHARED_CORE_COLUMNS` (`55` cols), and apply `transform_for_mlp(df, load_mlp_scaler())` from `ml.features.schema` to obtain the exact normalized `float32` `(N, 55)` tensor matching `LocalOnlyMLPModel`.
- `LocalOnlyMLP` (`seed=42`) test PR-AUC baselines to compare against in `E2`:
  - `bank_A`: `0.0376` (`prev=0.00119`)
  - `bank_B`: `0.0722` (`prev=0.00116`)
  - `bank_C`: `0.1985` (`prev=0.00101`)
  - `bank_D`: `0.1551` (`prev=0.00107`)
  - Mean per-bank `0.1158`, pooled `0.0684` (`ROC-AUC = 0.9660`).

### For `BE-1` (`backend/bank_runtime/event_counters.py` & `model_service.py`)
- Live/replay event counters (`1h`/`6h`/`24h`) must use strictly earlier minute timestamps (`t' < t`) and `_paid_vol_unit` / `_recv_vol_unit` from `ml.features.currency.compute_scaled_amount_columns` to match batch features cleanly.
- `model_service.py` can load `local_xgb_{bank_id}.json` + `calibration_{bank_id}.json` (pure JSON calibrator via `ml.models.calibration.apply_calibrator`) without pickle deserialization.

### For `BE-3` (`frontend/pages/{1_overview,2_federated_training,5_investigation}.py`)
- `artifacts/experiments/e1_baselines.json` contains per-bank prevalence, PR-AUC (with 200-sample stratified bootstrap CIs), ROC-AUC, Brier score, recall@FPR (`0.005`, `0.010`, `0.050`), and top-25 test alert SHAP examples (`local_xgboost_only`, `raw_row_id` only — zero raw account/entity IDs).

## Open Coordination Items

- Day 3 `ML-1` will implement `ml/features/cross_bank_features.py`, `ml/models/fusion.py`, and `ml/experiments/e8_ablations.py` once `BE-1` produces Channel B `M6` hints and `ML-2` produces `GlobalMLP` test/val predictions.
