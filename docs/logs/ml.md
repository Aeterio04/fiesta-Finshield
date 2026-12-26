2026-12-25 14:58 — Switched to ml branch and set up Python 3.11 .venv with Day 1 pinned deps (polars, pyarrow, pyyaml, pydantic, pytest)
2026-12-25 15:00 — Implemented ml/data/{download_manifest,entity_index,profile_hi_small,partition,parse_patterns,split,prepare_aml}.py
2026-12-25 15:02 — Added unit tests test_partition_invariants.py and test_pattern_parser.py (19/19 passed on synthetic fixtures)
2026-12-25 15:25 — Pinned HI-Small SHA-256 hashes in configs/dataset_pin.yaml and ran prepare_aml end-to-end (21.85s, 10/10 invariants, 3209/3209 pattern joins)
2026-12-25 15:26 — Added Day 1 run report (docs/runs/2026-12-25_hi_small_data_prep.md) and downstream handoff doc (docs/handoffs/2026-12-25_ml1_day1_data_handoff.md)
2026-12-25 15:37 — Installed torch==2.5.1, opacus==1.5.2, numpy==1.26.4, scipy==1.15.1, scikit-learn==1.6.1 into .venv
2026-12-25 15:38 — Implemented ML-2 Day 1 modules: global_mlp.py, client_mlp.py, fedavg.py, update_clipping.py, dp_training.py, privacy_accounting.py
2026-12-25 15:39 — Added test_fl_and_privacy_day1.py (27/27 tests passed across ML-1 & ML-2) and docs/handoffs/2026-12-25_ml2_day1_fl_privacy_handoff.md
2026-12-25 16:07 — Installed xgboost==2.1.3, shap==0.46.0, pandas==2.2.3, duckdb==1.2.0 into .venv
2026-12-25 16:12 — Implemented ML-1 Day 2 features, local baselines, calibration, SHAP, runner, and E1 (11 modules + test_no_future_features.py, 32/32 tests green)
2026-12-25 16:15 — Built 4-bank causal features (106.1s, schema_sha256 match) and ran E1 baselines (272.2s); added E1 run report and Day 2 handoff doc
2026-12-25 16:59 — Implemented ML-2 Day 2 trust.py (dual-trigger median/MAD+cosine) and secagg_sim.py (P3 pairwise masks) + test_trust_and_secagg.py (36/36 tests green)
2026-12-25 17:05 — Ran E2 (341.6s, best_round=6, pooled PR-AUC 0.0899 vs 0.0684 local) and E3 (242.5s, P0/P1/P2 RDP curves); added run report and Day 2 handoff doc

2026-12-26 11:21 — Implemented ML-1 Day 3: cross_bank_features.py (local M6 join), fusion.py (Graph XGBoost s_graph + val-only LR stacker + ring_score), e8_ablations.py, and test_fusion_and_cross_bank.py
2026-12-26 12:20 — Fixed xgboost+sklearn load_model compat, ran real HI-Small E8 ablations (pooled full_fusion PR-AUC 0.1208 vs 0.0781 txn_only), and passed 41/41 pytest unit tests
2026-12-26 13:44 — Completed ML-2 Day 3 (E4, MIA/E5, token_linkage, E7 + real-data tests 45/45 green), documented designs in docs/general/ and results in docs/runs/
2026-12-26 15:15 — Refined E8 (pooled full_fusion PR-AUC 0.1208->0.1446, bank_B 0.1162->0.2087 via val-only selection), E5 (P2 eps=4.362 + low-drift val check), and E7 CYCLE (combined_fusion blind rec@1%=91.89%, PR-AUC=0.1186)
2026-12-27 01:36 — Completed ML-1 Day 4: fixed E8 threshold keys, added real-data test_leakage_and_chronology.py (51/51 green), ran 3-seed E1/E8 verification (full_fusion 0.1197±0.0250 vs txn_only 0.0686±0.0091), and signed off report/handoff
2026-12-27 01:43 — Documented bank_A recall diagnostic in docs/general/bank_a_recall_diagnostic.md (95.6% of misses from synthetic HI-Small Bank 70; 98.0% recall on named patterns)
2026-12-27 02:25 — Completed ML-2 Day 4: test_privacy_invariants.py + claims audit (55/55 green), 3-seed E2/E3 verification (local e3_privacy_utility.json generated), 3-cycle cumulative RDP check, and final ML sign-off
