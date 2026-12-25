# ML-2 Day 1 Handoff — Global MLP, FedAvg/FedProx, P0–P2 & Privacy Accountant Ready

- **Date:** 2026-12-25
- **From:** `ML-2` (`ml` branch)
- **To:** `BE-2`, `ML-1`
- **Status:** Implemented and unit-tested on synthetic `(N, 55)` tensors matching `configs/feature_schema_v1.yaml` (`27 / 27` unit tests green across `ML-1` + `ML-2`).

## Implemented Modules & Public Contracts

| Module | Key Exports |
|---|---|
| `ml/models/global_mlp.py` | `ARCHITECTURE_ID` (`finshield_mlp_128_64_32_ln_v1`), `GlobalMLP`, `build_global_mlp_from_config`, `build_loss_fn`, `compute_shared_core_dim` (`55`), `get_clean_state_dict`, `load_clean_state_dict`, `validate_state_dict_compatible`, `compute_state_dict_sha256` |
| `ml/federated/client_mlp.py` | `FederatedClientMLP` (`load_global_weights`, `train_local`, `evaluate_local`), `compute_delta`, `compute_effective_sample_weight` |
| `ml/federated/fedavg.py` | `FedAvgAggregator(AggregatorStrategy)`, `fedavg_aggregate_weights` |
| `ml/privacy/update_clipping.py` | `compute_global_l2_norm`, `clip_update_l2`, `add_gaussian_noise_p1`, `apply_channel_a_protection` |
| `ml/privacy/dp_training.py` | `validate_opacus_compatibility`, `train_client_dp` (`P2` Opacus `PrivacyEngine` + Poisson sampling + `_module.` stripping) |
| `ml/privacy/privacy_accounting.py` | `CumulativePrivacyAccountant` (`record_p2_cycle`, `record_p1_round`, `get_record_level_summary`, `get_client_level_summary`, `get_summary`, `save_state`, `load_state`) |

## Consumer Integration Notes

### For `BE-2` (`backend/orchestrator/fl_coordinator.py` & `backend/mlops/`)
- `FedAvgAggregator` subclasses frozen `shared.interfaces.aggregator.AggregatorStrategy`.
- Expected `client_updates` entry dict: `{"bank_id": str, "delta": dict[str, Tensor|ndarray], "feature_schema_version": str, "model_version": str, "round_id": str, "privacy_mode": str, "sample_weight_policy": str, "is_masked_p3": bool}`.
- Delta convention: `delta_k = local_weights_k - global_weights_t`; aggregation computes `global_(t+1) = global_t + sum_k(alpha_k * delta_k)`.
- `compute_state_dict_sha256(weights)` produces canonical SHA-256 digests suitable for `M1GlobalModelPackage.checksum_sha256` and MLflow lineage metadata.
- `FederatedClientMLP.train_local(...)` metadata maps directly onto frozen `M2ProtectedModelUpdate` (keeping `client_dp_epsilon` and `record_dp_epsilon` strictly separate).
- `CumulativePrivacyAccountant.save_state()/load_state()` persists exact `RDPAccountant.history` lists across outer MLOps Cycles 1–3.

### For `ML-1` (Day 2 `ml/features/*` & `ml/models/local_mlp.py`)
- Reuse `GlobalMLP` / `build_global_mlp_from_config(input_dim=...)` for `local_mlp.py` so the local-only MLP baseline matches the federated architecture identically.
- Pass the actual runtime `input_dim` explicitly (default `compute_shared_core_dim()` is `55`; adjust if categorical features are one-hot encoded).
- Expected training input: `X` float32 `(N, input_dim)` finite tensor/ndarray; `y` binary `{0, 1}` float32 `(N,)` or `(N, 1)`.

## Scope & Honest-Claims Notes

- **`P0`**: No formal DP guarantee — never label as privacy-preserving.
- **`P1`**: Client-level DP enforces `sample_rate == 1.0` (no subsampling amplification for 4/4 synchronous clients).
- **`P2`**: Record-level transaction DP protects individual transaction rows — NOT automatically account-level or entity-level DP.
- **`P3`**: Explicitly raises `NotImplementedError` until Day 2 (`ml/federated/secagg_sim.py`).
- **Day 2 `ML-2` targets:** `trust.py`, `secagg_sim.py`, `e2_federated_uplift.py`, `e3_privacy_utility.py`.
