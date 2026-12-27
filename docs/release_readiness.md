# FinShield Release Readiness Report

> **Date:** 2026-12-27 | **Scope:** BE-1, BE-2, BE-3 (Day 1–Day 4) | **Branch:** `local-integration` (assembled locally from `origin/backend`, `origin/frontend`, `origin/ml`)  
> **Doc-location note:** `AGENTS.md` §3 reserves root-level `docs/` for source-of-truth docs and `GETTING_STARTED.md`; placed at `docs/release_readiness.md` per explicit user instruction.  
> **Test run:** `.\.venv\Scripts\python.exe -m pytest --cov=backend --cov=frontend --cov=shared -q -rs` → **`81 passed, 1 skipped, 16 warnings in 53.31s`** (`TOTAL` coverage: **81%**, 3906 stmts / 723 missed).  
> **Skipped:** `tests/integration/test_redpanda_bus.py:54` (no local Redpanda/Kafka broker). Warnings are `PydanticDeprecatedSince20` from `mlflow`/`pydantic` in `.venv`.  
> **Machine:** `Windows-11-10.0.26300-SP0 | Intel64 Family 6 Model 140 Stepping 1, GenuineIntel | CPUs: 8 | Python: 3.12.3`  
> **Secret & raw-data scan:** Zero `.pem`, `.key`, `hmac_*.json`, `.env`, `HI-Small_*`, `data/raw/` files and zero `BEGIN .* PRIVATE KEY` matches in both working tree and `git log --all`.

---

## Coverage Snapshot (Measured)

| Package | Coverage Notes |
|---|---|
| `shared/` | **100%** across all 11 files (`interfaces/` + `schemas/`). |
| `backend/` | Strong across core modules (`demo_trigger.py` 100%, `detectors.py` 98%, `pipeline.py` 97%, `client_node.py` 95%, `auditor.py` 95%, `eval_e6.py` 92%, `monitoring.py` 92%, `candidate_evaluation.py` 92%, `scheduler.py` 91%, `inprocess_bus.py` 91%, `envelope_signer.py` 91%, `deployment.py` 90%, `graph_store.py` 90%, `model_service.py` 90%, `rollback.py` 88%, `release_gate.py` 88%, `fl_coordinator.py` 88%, `model_registry.py` 86%, `data_validation.py` 86%, `tokenizer.py` 83%, `keys.py` 81%, `promotion_gates.py` 79%, `egress_firewall.py` 78%, `ingress_validator.py` 77%, `replay_cache.py` 75%, `event_counters.py` 73%, `adapter.py` 69%, `redpanda_bus.py` 56%). |
| `frontend/` | `rbac.py` **72%**, `artifact_loader.py` **42%**, `app.py` / `components/*.py` **0%** (no Streamlit AppTest unit tests; `pages/*.py` are not imported by pytest). |

---

## Release Readiness Table

| Requirement ID or task | Day | Role | File | Test or command | Evidence | Status |
|---|---|---|---|---|---|---|
| **PRD 19.4** Data source & partition hashes pinned | D0 | ML-1 | `configs/dataset_pin.yaml` | Manual check | `data/raw/` and `artifacts/data/` absent locally. Step: ML-1 pins raw HI-Small files & runs `prepare_aml.py`. | **BLOCKED** |
| **PRD 19.4** Partition reconciliation & no-duplicate ownership | D1 | ML-1 | `ml/data/partition.py` | Manual check | `artifacts/data/` missing locally. Step: ML-1 runs partition pipeline and `test_partition_invariants.py`. | **BLOCKED** |
| **PRD 19.4** Chronological split & tail-audit counts recorded | D1 | ML-1 | `ml/data/split.py` | Manual check | `artifacts/data/tail_audit.parquet` absent locally. Step: ML-1 runs `prepare_aml.py`. | **BLOCKED** |
| **PRD 19.4** All model feature schemas match | D2 | ML-1/BE-1 | `backend/bank_runtime/adapter.py`, `ml/features/transaction_features.py` | `test_release_security.py::test_heterogeneous_bank_schema_produces_identical_shared_feature_tensor` | Identical 13 `shared_core` txn features (`rtol=1e-6, atol=1e-6`) on synthetic fixture. Full dataset check blocked on `artifacts/data/`. | **PASS** (unit/synthetic) |
| **PRD 19.4** Local baseline & federated roles separated | D1–D2 | ML-1/ML-2 | `ml/models/*` | Manual check | Outside BE ownership; `artifacts/experiments/e1_baselines.json` & `e2_federated_uplift.json` absent. | **BLOCKED** |
| **PRD 19.4** All outbound message types have strict schemas | D1 | BE-1 | `shared/schemas/messages.py`, `backend/security/egress_firewall.py` | `test_security_gates.py`, `test_release_security.py` | M2/M3/M4 allow-listed; M5 rejected (`M5_DISABLED`) at Gate 1 & Gate 2; `shared/` 100% covered. | **PASS** |
| **PRD 19.4** TLS, signature, replay, and egress tests pass | D1/D4 | BE-1 | `backend/transport/*`, `backend/security/*` | `test_release_security.py` | Signature, replay, egress **PASS** (3/3 mutation proofs failed then restored). **TLS/mTLS has zero implementation** in `InProcessBus` or `RedpandaBus`. | **NOT IMPLEMENTED** (TLS) |
| **PRD 19.4** HMAC secrets absent from server runtime & repo | D1/D4 | BE-1 | `backend/security/*`, `backend/transport/*`, `backend/graph/*`, `backend/mlops/*`, `backend/orchestrator/*` | `test_release_security.py::test_server_runtime_filesystem_and_imports_contain_no_hmac_key` + `git log --all` scan | 0 forbidden imports in core server modules; 0 `.pem`/`.key`/`hmac_*.json`/`.env` in tree & git history. Disclosed non-server helpers: `demo_trigger.py` (fixed ephemeral bytes), `eval_e6.py` (arg). | **PASS** |
| **PRD 19.4** Chosen P0–P3 mode accurately described | D2–D3 | ML-2/BE-3 | `frontend/pages/3_privacy.py` | `test_rbac.py` + code inspection | Page 3 separates record-level vs client-level DP; currently displays `MOCK DATA`. Live E3 artifact absent. | **BLOCKED** (live E3) |
| **PRD 19.4** `k`-threshold and query-control tests pass | D2/D4 | BE-1 | `backend/graph/release_gate.py` | `test_k_threshold_release.py`, `test_release_security.py` | `k < 2` denied, `k >= 2` released without exposing `bank_B`, probing block & rate limit verified; mutation proof confirmed. | **PASS** |
| **PRD 19.4** Graph pattern joins & detector eval auditable | D3 | BE-1 | `backend/graph/detectors.py`, `backend/graph/eval_e6.py` | `test_detectors.py`, `test_eval_e6.py` | Synthetic detector & E6 eval tests pass (98% / 92% coverage). Real HI-Small `e6_graph_patterns.json` absent. | **PASS** (synthetic) |
| **PRD 19.4** Model promotion, registry, and rollback tests pass | D1–D4 | BE-2 | `backend/mlops/*` | `test_mlops_fault_drills.py`, `test_mlops_drills_and_export.py` | Checksum rejection, single-bank recall block, atomic rollback of model+schema+cal+thr all pass. | **PASS** |
| **PRD 19.4** Dashboard role scoping verified | D4 | BE-3 | `frontend/state/rbac.py`, `frontend/pages/*.py` | `test_rbac.py` | 6/6 passed after fixing recursive raw-ID stripping in `filter_bank_records`. Sidebar is demo switch (not auth). | **PASS** |
| **FR-GRAPH-01** Tokenized graph nodes, zero raw IDs | D2 | BE-1 | `backend/graph/graph_store.py` | `test_no_raw_id_leakage_end_to_end.py` | Passed in full suite (90% coverage). | **PASS** |
| **FR-GRAPH-02** Directed edges + currency/time buckets | D2 | BE-1 | `backend/bank_runtime/client_node.py`, `backend/graph/graph_store.py` | `test_bank_adapter.py`, `test_k_threshold_release.py` | Passed in full suite (95% / 90% coverage). | **PASS** |
| **FR-GRAPH-03** NetworkX pattern detectors (`RANDOM` eval-only) | D2 | BE-1 | `backend/graph/detectors.py` | `test_detectors.py` | Passed in full suite (98% coverage). | **PASS** |
| **FR-GRAPH-04** `k >= 2` + recipient scope + audit | D2 | BE-1 | `backend/graph/release_gate.py` | `test_k_threshold_release.py`, `test_release_security.py` | Passed; mutation check confirmed `k=1` fails test. | **PASS** |
| **FR-SEC-01** Bank-to-server auth & integrity | D1 | BE-1 | `backend/security/envelope_signer.py`, `ingress_validator.py` | `test_security_gates.py`, `test_release_security.py` | Forged signature rejected (`INVALID_SIGNATURE`). | **PASS** |
| **FR-SEC-02** Freshness & replay checks | D1 | BE-1 | `backend/security/replay_cache.py`, `ingress_validator.py` | `test_security_gates.py`, `test_release_security.py` | Stale timestamp & replayed nonce rejected; mutation check confirmed. | **PASS** |
| **FR-SEC-03** Strict message-type allow-list (Gate 1) | D1 | BE-1 | `backend/security/egress_firewall.py` | `test_security_gates.py`, `test_release_security.py` | Raw fields, M5, unknown fields blocked fail-closed. | **PASS** |
| **FR-SEC-04** HMAC secret absent from central server | D1/D4 | BE-1 | `backend/security/tokenizer.py`, server modules | `test_release_security.py` | Passed AST + filesystem scan (2 disclosed non-server helpers). | **PASS** |
| **FR-SEC-05** Domain-separated, versioned token namespaces | D1 | BE-1 | `backend/security/tokenizer.py` | `test_security_gates.py` | `acct\|` and `entity\|` separation verified (83% coverage). | **PASS** |
| **FR-SEC-06** Hint release: `k>=2`, scope, expiry, query limits | D2 | BE-1 | `backend/graph/release_gate.py` | `test_k_threshold_release.py`, `test_release_security.py` | All 4 controls verified. | **PASS** |
| **FR-MLOPS-01** 2-sim-day outer scheduler | D1 | BE-2 | `backend/mlops/scheduler.py` | `test_scheduler.py` | Passed in full suite (91% coverage). | **PASS** |
| **FR-MLOPS-02** Promotion gates block regressed candidates | D1 | BE-2 | `backend/mlops/promotion_gates.py` | `test_promotion_gates.py`, `test_mlops_fault_drills.py` | Single-bank recall regression (`bank_D`) blocked; `production` unchanged. | **PASS** |
| **FR-MLOPS-03** Registry stores full lineage | D1 | BE-2 | `backend/mlops/model_registry.py` | `test_model_registry.py`, `test_mlops_drills_and_export.py` | Passed in full suite (86% coverage). | **PASS** |
| **FR-MLOPS-04** Atomic rollback restores bundle + checksums | D2/D4 | BE-2 | `backend/mlops/rollback.py` | `test_rollback.py`, `test_mlops_fault_drills.py` | Model + schema + calibration + threshold restored across all 4 banks. | **PASS** |
| **FR-UI-01** Dashboard exposes only role-authorized data | D1–D4 | BE-3 | `frontend/state/rbac.py`, `frontend/pages/*.py` | `test_rbac.py` | Recursive raw-ID stripping fixed; 6/6 passed. Note: UI role switcher is demo-only, not real auth. | **PASS** (demo scoping) |
| **FR-UI-02** Distinguishes txn, graph & fusion scores | D2–D3 | BE-3 | `frontend/pages/5_investigation.py` | `test_rbac.py` + code inspection | Separate metrics + XGBoost-only SHAP caption; live data missing (`MOCK DATA`). | **PASS** (UI copy) |
| **NFR-SEC-01** Authenticated encrypted transport (TLS/mTLS) | D1–D4 | BE-1 | `backend/transport/inprocess_bus.py`, `redpanda_bus.py` | Code scan | Zero TLS/mTLS/SSL code exists in either bus adapter. | **NOT IMPLEMENTED** |
| **NFR-SEC-02** Per-bank asymmetric signing identities | D1 | BE-1 | `backend/security/keys.py`, `envelope_signer.py` | `test_security_gates.py`, `test_release_security.py` | Ed25519 pubkey registry & signature checks pass. | **PASS** |
| **NFR-SEC-03** Secrets not committed or logged | D1/D4 | BE-1 | repo + `backend/security/auditor.py` | Secret scan + `test_release_security.py` | Zero secrets in tree/git history; canary absent from `audit.log`. | **PASS** |
| **NFR-SEC-04** Egress layer fails closed | D1 | BE-1 | `backend/security/egress_firewall.py` | `test_security_gates.py`, `test_release_security.py` | Unknown/raw/M5 payloads raise `EgressViolationError`. | **PASS** |
| **NFR-SEC-05** Attributable metadata-only audit events | D1 | BE-1 | `backend/security/auditor.py` | `test_security_gates.py`, `test_release_security.py` | Unique `event_id`, sender, rule, hash, zero PII (95% coverage). | **PASS** |
| **NFR-PRIV-01** Claims state mechanism, unit & limitations | D3–D4 | BE-3 | `frontend/state/artifact_loader.py`, `pages/3_privacy.py` | Code audit + `test_rbac.py` | Fixed seed/mock footer & Page 2 strategy toggle caveat; Page 3 on mock data. | **PASS** (UI copy) |
| **NFR-PRIV-02** Server has no bank dataframe / ID-map dependency | D1–D2 | BE-1 | `shared/interfaces/bank_client.py`, `backend/orchestrator/*` | `test_no_raw_id_leakage_end_to_end.py` | Narrow `BankClient` RPCs verified; server uses envelopes only. | **PASS** |
| **NFR-OPS-01** Every training/deploy action traceable | D1–D2 | BE-2 | `backend/mlops/model_registry.py`, `deployment.py` | `test_deployment.py`, `test_mlops_drills_and_export.py` | Job IDs, checksums, hashes, deployment & rollback history verified. | **PASS** |
| **NFR-OPS-02** Failed candidate cannot replace known-good | D1–D4 | BE-2 | `backend/mlops/promotion_gates.py`, `deployment.py` | `test_mlops_fault_drills.py` | Verified for recall regression & tampered checksum. | **PASS** |
| **NFR-OPS-03** Dashboard usable with precomputed results | D1–D3 | BE-3 | `frontend/state/artifact_loader.py` | `test_rbac.py` + Streamlit probe (`8501`/`8502` → `200 ok`) | Clean fallback to `artifacts/mock/` when `artifacts/experiments/` absent. | **PASS** |
| **FR-EXT-01** Two-gate firewall + metadata-only `quarantine` | D1 | BE-1 | `egress_firewall.py`, `ingress_validator.py` | `test_release_security.py` | Verified canary raw ID absent from `QuarantineRecord` & `audit.log`. | **PASS** |
| **FR-EXT-02** Event-time counters match batch no-future-leakage | D2/D4 | BE-1 | `backend/bank_runtime/event_counters.py` | `test_event_counters.py`, `test_replay_parity.py` | Matches `ml/features/windows.py:compute_rolling_and_flow_features` (`rel=1e-5, abs=1e-5`). | **PASS** |
| **FR-EXT-03** Swappable `send`/`receive` bus (in-proc & Redpanda) | D1/D3 | BE-1 | `inprocess_bus.py`, `redpanda_bus.py` | `test_redpanda_bus.py` (skipped) | `InProcessBus` passes; Redpanda broker absent locally. Step: start Redpanda broker, run `pytest tests/integration/test_redpanda_bus.py`. | **BLOCKED** (broker) |
| **FR-EXT-04** Declarative `BankAdapter` heterogeneous schema | D2/D4 | BE-1 | `backend/bank_runtime/adapter.py` | `test_bank_adapter.py`, `test_release_security.py` | Renamed + extra local columns produce identical 13-col tensor. | **PASS** |
| **FR-EXT-05** Swappable interfaces (`Aggregator`/`GraphStore`/`Tokenizer`) | D0 | Shared | `shared/interfaces/*.py` | Full suite | 100% covered across all interface files. | **PASS** |
| **NFR-EXT-01** Per-bank ACLs block `hints.<other_bank>` | D1/D4 | BE-1 | `backend/transport/inprocess_bus.py` | `test_release_security.py` | `bank_A` blocked reading/writing `hints.bank_B`; mutation check confirmed. | **PASS** |
| **NFR-EXT-02** Append-only audit sink without raw IDs | D1 | BE-1 | `backend/security/auditor.py` | `test_security_gates.py`, `test_release_security.py` | Forbidden PII keys raise `ValueError`; JSONL append-only. | **PASS** |
| **BE-1 D1** Security layer, Gate 1/2, auditor, in-process bus | D1 | BE-1 | `backend/security/*.py`, `inprocess_bus.py` | `test_security_gates.py`, `test_release_security.py` | All tests pass; 3 mutation proofs confirmed. | **PASS** |
| **BE-1 D2** Bank runtime, GraphStore, 11 detectors, release gate | D2 | BE-1 | `backend/bank_runtime/*.py`, `backend/graph/{graph_store,detectors,release_gate}.py` | `test_bank_adapter.py`, `test_event_counters.py`, `test_detectors.py`, `test_k_threshold_release.py` | All tests pass. | **PASS** |
| **BE-1 D3** `eval_e6.py`, replay parity, `redpanda_bus.py` | D3 | BE-1 | `eval_e6.py`, `event_counters.py`, `redpanda_bus.py` | `test_eval_e6.py`, `test_replay_parity.py`, `test_redpanda_bus.py` | `eval_e6` & replay parity pass; Redpanda skipped (no broker). | **BLOCKED** (broker only) |
| **BE-1 D4** Release security tests, hetero schema, replay timings | D4 | BE-1 | `test_release_security.py` | `pytest tests/integration/test_release_security.py` + inline stress test | 11 passed; scoring med `0.938 ms`/p95 `1.802 ms` (200 txns stub), flag-to-hint med `4.864 ms`/p95 `8.466 ms` (50 pairs). | **PASS** |
| **BE-2 D1** Registry, gates, FL coordinator, scheduler, data validation | D1 | BE-2 | `backend/mlops/*.py`, `fl_coordinator.py` | Unit tests | All pass (79–92% coverage). | **PASS** |
| **BE-2 D2** Candidate eval, deployment, monitoring, rollback, pipeline | D2 | BE-2 | `backend/mlops/*.py`, `pipeline.py` | Unit tests + `test_pipeline_three_cycles.py` | All pass (88–97% coverage). | **PASS** |
| **BE-2 D3** 3-cycle drills, `demo_trigger.py`, lineage export | D3 | BE-2 | `demo_trigger.py`, `pipeline.py` | `test_mlops_drills_and_export.py`, `test_demo_trigger.py` | Passed (100% coverage on `demo_trigger.py`). | **PASS** |
| **BE-2 D4** Fault drills (a–d), 20-run determinism, full suite | D4 | BE-2 | `test_mlops_fault_drills.py`, `demo_trigger.py` | `test_mlops_fault_drills.py` + 20-run loop | Drills (a–c) **PASS**; 20/20 identical (`0.0280s`–`0.0825s`, med `0.0321s`). Drill (d) backend-native P3 SecAgg lives in `ml/federated/secagg_sim.py`. | **BLOCKED** (drill d P3) |
| **BE-3 D1** App shell, RBAC, loader, charts, Pages 1–3 | D1 | BE-3 | `frontend/app.py`, `state/*.py`, `charts.py`, `pages/{1..3}_*.py` | `test_rbac.py` + Streamlit probe | Healthy (`200 ok`); mock fallback active. | **PASS** (mock UI) |
| **BE-3 D2** `graph_viz.py`, Pages 4–6 | D2 | BE-3 | `graph_viz.py`, `pages/{4..6}_*.py` | `test_rbac.py` + Streamlit probe | Healthy (`200 ok`); mock fallback active. | **PASS** (mock UI) |
| **BE-3 D3** Live artifact binding + demo trigger widget | D3 | BE-3 | `live_demo.py`, `pages/{1..6}_*.py` | `test_rbac.py` + CLI trigger | Live trigger wired on Pages 2 & 4. **Live `artifacts/experiments/` absent.** Step: ML-1/ML-2/BE-2 export E1–E8 & MLOps JSONs to `artifacts/experiments/`. | **BLOCKED** (live artifacts) |
| **BE-3 D4** RBAC audit, copy audit, `docs/demo_runbook.md` | D4 | BE-3 | `test_rbac.py`, `rbac.py`, `docs/demo_runbook.md` | `test_rbac.py` + all runbook commands | Recursive raw-ID fix + copy fixes + all runbook commands (incl. 8501/8502 probes) passed. | **PASS** |
| **Clean-environment run** (fresh machine/venv, `requirements.txt`) | D4 | Team | `requirements.txt` | Not run here | `requirements.txt` pins `pyarrow==19.0.0`, which conflicts with `mlflow==2.20.1` (used `requirements.local.txt` with `pyarrow==18.1.0`). Step: resolve pin in `requirements.txt` & re-test in clean Python 3.11 venv. | **BLOCKED** |
| **Offline run with no broker** (full E2E UI + real data, zero network) | D4 | Team | `frontend/`, `backend/`, `artifacts/` | Partial (CLI + probes passed) | Code runs offline on `InProcessBus` + `fakeredis`, but `artifacts/experiments/` is absent. Step: populate `artifacts/experiments/`, disable network, run `docs/demo_runbook.md`. | **BLOCKED** |

---

## Go / No-Go Verdict

- **GO (Conditional — Prototype / Security & MLOps Demo Only):** All **81** unit & integration tests pass (`81%` total coverage; `shared/` 100%), all 3 security mutation proofs failed then restored cleanly, `demo_trigger` is 20/20 deterministic (`0.0280s–0.0825s`), recursive RBAC raw-ID stripping is fixed, all `docs/demo_runbook.md` commands pass, and zero secrets or raw data appear in the working tree or git history.
- **NO-GO (Full Live-Data Release / Production):** Cannot ship as a live-data or production release until `artifacts/experiments/*.json` exist, TLS/mTLS (`NFR-SEC-01`) is implemented, backend-native P3 SecAgg is integrated, `pyarrow` / `mlflow` pin conflict in `requirements.txt` is resolved, and Redpanda broker tests pass.

---

## Limitations to State Aloud in the Demo

1. **Mock data on Pages 1–6:** `artifacts/experiments/` is absent locally, so all 6 dashboard pages currently display `artifacts/mock/*.json` (clearly flagged with `MOCK DATA` banners). Only the live demo trigger runs real backend code in-memory.
2. **Synthetic dataset & simulated banks:** HI-Small is synthetic IBM AML-Data partitioned into 4 simulated consortium banks — not real bank customer records.
3. **No TLS/mTLS (`NFR-SEC-01`):** Transport security uses Ed25519 message signatures, replay protection, Gate 1/2 firewalls, and per-bank topic ACLs over an in-process bus, **not** TLS 1.2/1.3 or mTLS.
4. **Demo Role Switch ≠ Auth:** The sidebar role selector switches UI scoping for demonstration only; it does not perform real user authentication.
5. **Privacy & explainability limits:** `k >= 2` is corroboration (not k-anonymity); record-level DP (Opacus) is not account/entity-level DP; HMAC tokens are pseudonyms (not encryption); Channel B is NetworkX rules (not a GNN); Top-5 SHAP explains **local XGBoost only** (not full fusion).
6. **P3 SecAgg simulation:** Pairwise-mask SecAgg lives in `ml/federated/secagg_sim.py` and is not integrated into `backend/` (`backend/` aborts rounds generically on dropout).
7. **Unverified multi-seed / clean Python 3.11 / Redpanda runs:** Only single-environment Windows Python 3.12.3 with `requirements.local.txt` (`pyarrow==18.1.0`) was verified; no broker tests ran.

---

## Manual Checks the Team Must Still Do

1. **Fix `requirements.txt` pin:** Resolve `pyarrow==19.0.0` vs `mlflow==2.20.1` (e.g., `pyarrow==18.1.0`) and test from scratch in a clean Python 3.11 virtual environment.
2. **Generate real ML & MLOps artifacts:** Run `ML-1`/`ML-2`/`BE-2` pipelines on pinned HI-Small to populate `artifacts/{data,models,experiments}/` (`e1`–`e8`, `overview.json`, `mlops_lifecycle.json`, `privacy.json`, `cross_bank_intelligence.json`, `investigation_alerts.json`).
3. **Browser visual walkthrough (outside sandbox):** Run `.\.venv\Scripts\streamlit.exe run frontend/app.py --server.headless true --server.port 8501`, click **Run Live Federated & Graph Cycle** on Page 2, and cycle through `Bank A Investigator`, `Bank B Investigator`, `Consortium Operator`, `Security Operator`, and `Evaluator` confirming no broken charts or cross-bank leakage.
4. **Redpanda broker test (if shipping Kafka adapter):** Start local Redpanda and run `.\.venv\Scripts\python.exe -m pytest tests/integration/test_redpanda_bus.py -v`.
5. **Integrate & review branches via PR:** Never push directly to `main`; coordinate separate PRs for `backend`, `frontend`, and `ml` per `AGENTS.md` §2.
6. **TLS/mTLS (`NFR-SEC-01`) & backend P3 SecAgg:** Implement TLS 1.3 / mTLS transport before any non-local deployment and wire `SecAggSimAggregator` into `FLCoordinator` if demonstrating P3 end-to-end.
