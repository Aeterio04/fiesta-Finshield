# ML-1 Day 1 Handoff — Partitioned & Split HI-Small Data Ready

- **Date:** 2026-12-25
- **From:** `ML-1` (`ml` branch)
- **To:** `ML-2`, `BE-1`, `BE-2`
- **Status:** Complete locally under `artifacts/data/` (git-ignored; regenerate identically via `.venv/bin/python -m ml.data.prepare_aml` once raw `HI-Small` files match `configs/dataset_pin.yaml`).

## Key Hashes & Provenance

- `HI-Small_Trans.csv`: `b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040`
- `HI-Small_accounts.csv`: `786808526e33cfc441212dd6fccda7edfc24172149bed59c6ef59b186836b014`
- `HI-Small_Patterns.txt`: `2c546b5ce6009e73851f0139af053cf845f08bf92f3bc82fe1eb937dec2ef39b`
- `artifacts/data/source_bank_to_client.csv`: `d4b97097e480a8e42ae8eff99888e40bb7f50edd13463ee579c64786135910b6`
- Full run audit: `docs/runs/2026-12-25_hi_small_data_prep.md`

## Canonical Split Artifacts (`artifacts/data/bank_{A..D}_{train,val,test}.parquet`)

- Standardized on `artifacts/data/` (matches Sprint Plan §0.1, `.gitignore`, and `configs/feature_schema_v1.yaml`).
- Sorted deterministically by `(timestamp_utc, raw_row_id)`; natural class balance preserved; zero leakage columns (`pattern_id`, `typology`, `attempt_detail`, `entity_id`, `entity_name` excluded).
- Columns (20): `raw_row_id` (`UInt64`), `timestamp_utc` (`Datetime[ms, UTC]`), `raw_timestamp`, `raw_from_bank`, `src_bank_norm`, `src_account`, `src_entity_key`, `raw_to_bank`, `dst_bank_norm`, `dst_account`, `dst_entity_key`, `owner_client`, `dst_client`, `is_cross_consortium` (`Bool`), `amount_received` (`Float64`), `receiving_currency`, `amount_paid` (`Float64`), `payment_currency`, `payment_format`, `is_laundering` (`Int8`).
- All observed currencies and payment formats match `configs/feature_schema_v1.yaml` with **zero unknown tokens**.

## Consumer Notes

### For `ML-2`
- Per-bank splits ready (`bank_A..D` × `train/val/test`). Note natural prevalence is close across clients (`0.095%`–`0.119%` overall; train `0.068%`–`0.097%`).
- Do **not** use `raw_row_id`, bank/account strings, `is_cross_consortium`, or `dst_client` as model features.
- Shared feature tensors (`ml/features/*`) land Day 2 Morning.

### For `BE-1`
- Local-only account partitions: `artifacts/data/bank_{A..D}_accounts.parquet` (contain `Entity ID` / `Entity Name` — keep strictly local; never send raw IDs across Channel B).
- Unified composite entity index: `artifacts/data/entity_index.parquet` (`518,581` rows; `515,088` seen in txns with `0` unresolved metadata matches; `58,473` cross-consortium `Entity ID`s).
- Pattern sidecar for E6 graph evaluation: `artifacts/data/pattern_memberships.parquet` (`370` attempts, `3,209` matched entries, `0` unmatched; `109` attempts touch `tail_audit` window — filter `is_in_tail == False` for primary 1–10 Sep evaluation).
- Cross-consortium pattern attempts under this persisted LPT mapping: `321 / 370` (`86.76%`).

### For `BE-2`
- `artifacts/data/split_manifest.json` includes `outer_cycles` (Cycles 1–3 boundaries from `configs/mlops_schedule.yaml`), per-file SHA-256 checksums, and `promotion_gate_val_support_check`.
- Every bank exceeds `min_val_positives_per_bank = 20` (`bank_A=333`, `bank_B=223`, `bank_C=249`, `bank_D=231`).
- Use `timestamp_utc` half-open intervals `[start, end)` when slicing `bank_{A..D}_train.parquet` for Cycles 1–2.

## Open Coordination Items

1. `configs/dataset_pin.yaml` was populated locally with the verified SHA-256 hashes above — confirm before committing/pushing `configs/` on `ml` per `AGENTS.md` §2 & §4.
2. Confirm `tests/unit/test_partition_invariants.py` and `tests/unit/test_pattern_parser.py` stay on the `ml` branch.
