# ML-2 Day 2 Handoff — Trust, P3 SecAgg Sim, E2 Uplift & E3 Privacy-Utility Ready

- **Date:** 2026-12-25
- **From:** `ML-2` (`ml` branch)
- **To:** `ML-1`, `BE-2`, `BE-3`
- **Status:** Complete & verified (`36 / 36` unit tests passing across `ML-1` & `ML-2`). Run report: `docs/runs/2026-12-25_e2_e3_fl_privacy_run.md`.

## Implemented Modules & Generated Artifacts

- `ml/federated/trust.py` — `TrustAwareAggregator(AggregatorStrategy)` (clipped-delta coordinate-wise median/MAD + cosine dual-trigger, `honest_false_penalty_rate`, hard rejection of `P3`-masked updates).
- `ml/federated/secagg_sim.py` — `SecAggSimAggregator(AggregatorStrategy)`, `generate_pairwise_masks`, `mask_client_delta`, `verify_masked_sum_invariant` (strict all-clients-present abort on dropout; per-client trust scoring disabled).
- `ml/experiments/e2_federated_uplift.py` → `artifacts/experiments/e2_federated_uplift.json`, `artifacts/models/global_mlp_e2_fedavg.pt`, `artifacts/models/global_mlp_e2_calibration_{bank_A..D}.json`, `artifacts/data/predictions/bank_{A..D}_{val,test}_global_preds.parquet`.
- `ml/experiments/e3_privacy_utility.py` → `artifacts/experiments/e3_privacy_utility.json`, `artifacts/models/privacy_accountant_e3_*.json`.
- `tests/unit/test_trust_and_secagg.py` (`4 / 4` passed).

## Consumer Integration Notes

### For `ML-1` (Day 3 `ml/models/fusion.py` & `ml/experiments/e8_ablations.py`)
- Join `artifacts/data/predictions/bank_{A..D}_{val,test}_global_preds.parquet` (`raw_row_id`, `s_global_raw`, `s_global_cal`) with `bank_{A..D}_{val,test}_e1_preds.parquet` (`s_local_xgb_cal`, `s_local_xgb_shared_cal`, `s_local_mlp_cal`).
- `E2` Global MLP (`best_round=6`, `P0`) Test PR-AUC: `bank_A=0.0318`, `bank_B=0.1046` (`+0.0323` vs local), `bank_C=0.1859`, `bank_D=0.1111`; pooled `0.0899` (`+0.0215` vs local `0.0684`).

### For `BE-2` (`backend/orchestrator/fl_coordinator.py`)
- Both `TrustAwareAggregator` and `SecAggSimAggregator` subclass frozen `shared.interfaces.aggregator.AggregatorStrategy` and share identical `client_updates` dict contracts with `FedAvgAggregator`.
- Enforce routing rule: never pass `is_masked_p3=True` updates to `TrustAwareAggregator` or `FedAvgAggregator`; abort cleanly on dropout in `P3`.

### For `BE-3` (`frontend/pages/{2_federated_training,3_privacy}.py`)
- `artifacts/experiments/e2_federated_uplift.json` has round curves, per-bank `LocalOnlyMLP` vs `GlobalMLP` deltas (reporting both gains and regressions verbatim), and bootstrap CIs.
- `artifacts/experiments/e3_privacy_utility.json` has `privacy_utility_curve` with full PRD §8.10 privacy context (`privacy_unit`, `delta`, `sample_rate`, `noise_multiplier`, `accountant`, `within_budget`, `limitations_note`) and zero bare epsilon fields.

## Day 3 `ML-2` Queue
- `ml/experiments/e4_trust_robustness.py` (poisoning vs. `TrustAwareAggregator` + honest false-penalty rate)
- `ml/privacy/membership_inference.py` & `ml/experiments/e5_membership_inference.py` (MIA + overfit stress test)
- `ml/experiments/e7_heldout_typology.py` (held-out typology transfer)
