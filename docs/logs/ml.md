2026-12-25 14:58 — Switched to ml branch and set up Python 3.11 .venv with Day 1 pinned deps (polars, pyarrow, pyyaml, pydantic, pytest)
2026-12-25 15:00 — Implemented ml/data/{download_manifest,entity_index,profile_hi_small,partition,parse_patterns,split,prepare_aml}.py
2026-12-25 15:02 — Added unit tests test_partition_invariants.py and test_pattern_parser.py (19/19 passed on synthetic fixtures)
2026-12-25 15:25 — Pinned HI-Small SHA-256 hashes in configs/dataset_pin.yaml and ran prepare_aml end-to-end (21.85s, 10/10 invariants, 3209/3209 pattern joins)
2026-12-25 15:26 — Added Day 1 run report (docs/runs/2026-12-25_hi_small_data_prep.md) and downstream handoff doc (docs/handoffs/2026-12-25_ml1_day1_data_handoff.md)
