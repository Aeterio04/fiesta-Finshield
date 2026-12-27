# Backend Work Log

- 2026-12-26 20:50 — Implemented Day 1-3 BE-1 security/transport/bank_runtime/graph and BE-2 MLOps/orchestration lifecycle.
- 2026-12-27 12:16 — Fixed test_replay_parity.py to compare EventTimeCounters vs ml/features/windows.py compute_rolling_and_flow_features.
- 2026-12-27 12:16 — Added tests/integration/test_mlops_fault_drills.py (drills a-d; noted backend-native P3 SecAgg BLOCKED in ml/) and verified 20 deterministic demo_trigger runs.
- 2026-12-27 12:22 — Added tests/integration/test_release_security.py (11 security/ACL/HMAC/heterogeneous-schema tests), proved 3 mutation failures & restored cleanly, marked NFR-SEC-01 TLS NOT IMPLEMENTED, measured in-process replay latency (200 txns, 50 flag pairs).
- 2026-12-27 12:27 — Added tests/unit/test_rbac.py (fixed recursive raw-ID stripping in frontend/state/rbac.py), tightened honest-claim/seed/strategy-toggle copy in frontend/, wrote and verified docs/demo_runbook.md (all commands including Streamlit 8501/8502 health probes passed).
- 2026-12-27 12:30 — Ran pytest with coverage (81 passed, 1 skipped, 81% total), scanned working tree/git history (zero secrets/raw data), and wrote docs/release_readiness.md (Conditional GO for mock prototype demo; NO-GO for live/prod).
