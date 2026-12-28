# FinShield Repository Audit (Pre-React Rewrite)

Audit date: 2026-12-27 | Branch: `final_backend` (`4c7fda8`)

## 1. Real Folder Tree
Excludes `.git/`, `.venv/`, `node_modules/`, `__pycache__/`, `.pytest_cache/`, and `data/raw/`. Files of 0 bytes are marked `(0 B)`.

```text
├── artifacts
│   └── mock
│       ├── cross_bank.json
│       ├── federated_training.json
│       ├── investigation.json
│       ├── overview.json
│       ├── privacy.json
│       └── typology_demo.json
├── backend
│   ├── bank_runtime
│   │   ├── __init__.py
│   │   ├── adapter.py
│   │   ├── client_node.py
│   │   ├── event_counters.py
│   │   └── model_service.py
│   ├── graph
│   │   ├── __init__.py
│   │   ├── detectors.py
│   │   ├── eval_e6.py
│   │   ├── graph_store.py
│   │   └── release_gate.py
│   ├── mlops
│   │   ├── __init__.py
│   │   ├── candidate_evaluation.py
│   │   ├── data_validation.py
│   │   ├── deployment.py
│   │   ├── model_registry.py
│   │   ├── monitoring.py
│   │   ├── promotion_gates.py
│   │   ├── rollback.py
│   │   └── scheduler.py
│   ├── orchestrator
│   │   ├── __init__.py
│   │   ├── demo_trigger.py
│   │   ├── fl_coordinator.py
│   │   └── pipeline.py
│   ├── security
│   │   ├── __init__.py
│   │   ├── auditor.py
│   │   ├── egress_firewall.py
│   │   ├── envelope_signer.py
│   │   ├── ingress_validator.py
│   │   ├── keys.py
│   │   ├── replay_cache.py
│   │   └── tokenizer.py
│   ├── transport
│   │   ├── __init__.py
│   │   ├── inprocess_bus.py
│   │   └── redpanda_bus.py
│   └── __init__.py
├── configs
│   ├── bank_adapters
│   │   └── hi_small_default.yaml
│   ├── dataset_pin.yaml (0 B)
│   ├── feature_schema_v1.yaml
│   ├── mlops_schedule.yaml
│   ├── privacy_modes.yaml
│   └── seeds.yaml
├── docs
│   ├── frontend
│   │   └── SPEC.md
│   ├── logs
│   │   ├── backend.md
│   │   ├── frontend.md (0 B)
│   │   └── ml.md (0 B)
│   ├── demo_runbook.md
│   ├── finshield_4_day_engineering_sprint_plan.md
│   ├── FinShield_architecture_decision.md
│   ├── FinShield_PRD_IBM_AML_HI_Small_Cybersecurity_Data_Partitioning.md
│   ├── GETTING_STARTED.md
│   └── release_readiness.md
├── frontend
│   ├── components
│   │   ├── __init__.py
│   │   ├── charts.py
│   │   ├── graph_viz.py
│   │   └── live_demo.py
│   ├── pages
│   │   ├── 1_overview.py
│   │   ├── 2_federated_training.py
│   │   ├── 3_privacy.py
│   │   ├── 4_cross_bank_intelligence.py
│   │   ├── 5_investigation.py
│   │   └── 6_typology_demo.py
│   ├── state
│   │   ├── __init__.py
│   │   ├── artifact_loader.py
│   │   └── rbac.py
│   ├── __init__.py
│   └── app.py
├── ml
│   ├── data
│   │   ├── download_manifest.py (0 B)
│   │   ├── entity_index.py (0 B)
│   │   ├── parse_patterns.py (0 B)
│   │   ├── partition.py (0 B)
│   │   ├── prepare_aml.py (0 B)
│   │   ├── profile_hi_small.py (0 B)
│   │   └── split.py (0 B)
│   ├── experiments
│   │   ├── e1_baselines.py (0 B)
│   │   ├── e2_federated_uplift.py (0 B)
│   │   ├── e3_privacy_utility.py (0 B)
│   │   ├── e4_trust_robustness.py (0 B)
│   │   ├── e5_membership_inference.py (0 B)
│   │   ├── e7_heldout_typology.py (0 B)
│   │   ├── e8_ablations.py (0 B)
│   │   └── runner.py (0 B)
│   ├── explain
│   │   └── shap_explainer.py (0 B)
│   ├── features
│   │   ├── cross_bank_features.py (0 B)
│   │   ├── currency.py (0 B)
│   │   ├── local_graph_features.py (0 B)
│   │   ├── schema.py (0 B)
│   │   ├── transaction_features.py (0 B)
│   │   └── windows.py (0 B)
│   ├── federated
│   │   ├── client_mlp.py (0 B)
│   │   ├── fedavg.py (0 B)
│   │   ├── secagg_sim.py (0 B)
│   │   └── trust.py (0 B)
│   ├── models
│   │   ├── calibration.py (0 B)
│   │   ├── fusion.py (0 B)
│   │   ├── global_mlp.py (0 B)
│   │   ├── local_mlp.py (0 B)
│   │   └── local_xgboost.py (0 B)
│   └── privacy
│       ├── dp_training.py (0 B)
│       ├── membership_inference.py (0 B)
│       ├── privacy_accounting.py (0 B)
│       ├── token_linkage.py (0 B)
│       └── update_clipping.py (0 B)
├── shared
│   ├── interfaces
│   │   ├── aggregator.py
│   │   ├── bank_adapter.py
│   │   ├── bank_client.py
│   │   ├── graph_store.py
│   │   ├── tokenizer.py
│   │   └── transport.py
│   ├── schemas
│   │   ├── artifacts.py
│   │   ├── envelopes.py
│   │   ├── messages.py
│   │   └── registry_models.py
│   └── __init__.py
├── tests
│   ├── integration
│   │   ├── .gitkeep
│   │   ├── test_demo_trigger.py
│   │   ├── test_mlops_drills_and_export.py
│   │   ├── test_mlops_fault_drills.py
│   │   ├── test_no_raw_id_leakage_end_to_end.py
│   │   ├── test_pipeline_three_cycles.py
│   │   ├── test_redpanda_bus.py
│   │   ├── test_release_security.py
│   │   └── test_replay_parity.py
│   └── unit
│       ├── .gitkeep
│       ├── test_bank_adapter.py
│       ├── test_candidate_evaluation.py
│       ├── test_deployment.py
│       ├── test_detectors.py
│       ├── test_eval_e6.py
│       ├── test_event_counters.py
│       ├── test_fl_coordinator.py
│       ├── test_k_threshold_release.py
│       ├── test_model_registry.py
│       ├── test_monitoring.py
│       ├── test_promotion_gates.py
│       ├── test_rbac.py
│       ├── test_rollback.py
│       ├── test_scheduler.py
│       └── test_security_gates.py
├── .env.example (0 B)
├── .gitignore
├── AGENTS.md
├── docker-compose.yml (0 B)
├── pyproject.toml (0 B)
└── requirements.txt
```

Notes:
- No `dashboard/` directory exists.
- `.streamlit/` does not exist in the repository.
- All 36 files in `ml/` are 0 bytes (`ml/` has not been merged/implemented on `final_backend`).

---

## 2. Files Importing `streamlit`

Every Python file in the workspace that imports `streamlit` (directly or lazily):

| File | What it shows | Data it reads | Logic worth keeping |
|---|---|---|---|
| `frontend/app.py` (77 lines) | Entry shell (`set_page_config`), navigation guide across 6 pages, active role summary, honest-claims disclaimer footer | None (reads role state via `rbac.enforce_page_rbac`) | Explicit "Demo role switch (not authentication)" labelling; honest-claims footer wording |
| `frontend/pages/1_overview.py` (114 lines) | Dataset split summary (`train`/`val`/`test`), active global MLP version, alert counts, per-bank partition status (`rows`, `unique_entities`, `prevalence`, `local_alert_count`), optional E1 baseline section | `overview.json` (`OverviewArtifact`), optional `e1_baselines.json` | Bank-scoped row filtering (`filter_bank_records`), `can_resolve_bank_raw_ids` distinction, prevalence display alongside split counts |
| `frontend/pages/2_federated_training.py` (136 lines) | Outer cycle schedule table, inner FedAvg round PR-AUC curves, per-bank PR-AUC comparison bars, Vanilla vs Trust-Aware FedAvg comparison, MLflow model registry lineage/alias/rollback status, optional E2 uplift table, live cycle widget | `federated_training.json` (`mlops_lifecycle.json` real mapping), `overview.json`, optional `e2_federated_uplift.json` | Prevalence annotation on PR-AUC charts, bank-scoped `per_bank_metrics`, Vanilla vs Trust-Aware toggle, registry alias & rollback status semantics |
| `frontend/pages/3_privacy.py` (149 lines) | Active privacy mode (`P0`–`P3`), separate record-level DP (`epsilon`, `delta`, `accountant`) vs client-level DP panels, MIA AUC & token-linkage metrics, egress rejection breakdown bar chart, Channel A/B payload byte metrics, privacy-utility tradeoff curve, optional E3 summary | `privacy.json`, `overview.json`, optional `e3_privacy_utility.json` | Strict separation of record-level DP and client-level DP displays (never summed/merged), P3 explicitly labelled simulation, PR-AUC prevalence subtitle |
| `frontend/pages/4_cross_bank_intelligence.py` (88 lines) | Cross-bank token graph (`tok_acct_*` / `tok_ent_*`), detected AML pattern table, `k >= 2` release gate counts, E6 visibility/precision/recall summary, live cycle widget | `cross_bank.json` (`e6_graph_patterns.json` / `cross_bank_intelligence.json` real mapping) | Token-only rendering invariant (`_assert_token_only` in `graph_viz.py`), coarse time/amount bucket tooltips, E6 precision/recall table (`RANDOM` excluded from precision) |
| `frontend/pages/5_investigation.py` (109 lines) | Bank investigator alert selector, fused/local XGBoost/global MLP/graph feature/ring scores, Top-5 SHAP horizontal bar chart, 1-2 hop token neighbourhood table, model/schema/calibration/threshold versions | `investigation.json` (`investigation_alerts.json` real mapping) | Mandatory "XGBoost only" SHAP scope label, per-bank filtering (`filter_bank_records` so Bank X investigator sees only `bank_X` alerts) |
| `frontend/pages/6_typology_demo.py` (88 lines) | Held-out typology name, seeding bank, outer cycle, separate round recall curves (`MLP-only`, `Graph-only`, `Fusion`), comparison summary metrics | `typology_demo.json` (`e7_heldout_typology.json` real mapping) | Strict separation of `mlp_only_recall`, `graph_only_recall`, and `fusion_recall` curves on held-out typology |
| `frontend/components/live_demo.py` (68 lines) | Live Federated & Graph Cycle button (`Consortium Operator` only) + stub warning in standalone frontend (`Live cycle trigger unavailable until the backend branch is merged with frontend`) | None (UI placeholder widget calling no backend in current code) | Operator-only gating, metadata-only output rule (no raw payloads), double-click guard intent (needs real `backend.orchestrator.demo_trigger.run_demo_cycle` wiring via FastAPI) |
| `frontend/state/rbac.py` (196 lines; lazy `import streamlit as st` in `enforce_page_rbac`) | 7 role policies (`Bank A/B/C/D Investigator`, `Consortium Operator`, `Security Operator`, `Evaluator`), page ACLs, raw-identifier stripping filter | None | `RolePolicy`, `RAW_IDENTIFIER_KEYS` safeguard, `filter_bank_records()`, `check_page_access()` — note: imported by `tests/unit/test_rbac.py` |
| `frontend/state/artifact_loader.py` (330 lines; lazy `import streamlit as st` in `render_*`) | Explicit `REAL_TO_MOCK_FILENAMES` mapping, Pydantic validation against `shared/schemas/artifacts.py`, strict error on malformed real files, E1/E2/E3 adapters | `artifacts/experiments/*.json` with fallback to `artifacts/mock/*.json` | Strict fail-on-malformed real artifact (never silent mock fallback), explicit real vs mock flag, E1/E2/E3 schema adapters — note: imported by `tests/unit/test_rbac.py` |

Note on other visualization libraries in `frontend/`:
- `plotly` is imported only in `frontend/components/charts.py`, `frontend/components/graph_viz.py`, `frontend/pages/3_privacy.py`, `frontend/pages/5_investigation.py`, and `frontend/pages/6_typology_demo.py`.
- `pyvis` is lazily imported only in `frontend/components/graph_viz.py` (`build_pyvis_inline_html`).
- Neither `streamlit`, `plotly`, nor `pyvis` is imported anywhere in `backend/`, `shared/`, or `ml/`.

---

## 3. Artifacts Inventory (`artifacts/`)

Only `artifacts/mock/` exists on disk (`artifacts/experiments/`, `artifacts/models/`, `artifacts/data/`, and `artifacts/audit/` are not generated yet).

| Path | Size | Real / Mock | Keys & Top-level Types | Truncated Sample | Raw Identifier Check |
|---|---|---|---|---|---|
| `artifacts/mock/overview.json` | 1,782 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `dataset_name` (`str`), `split_summary` (`dict`), `active_global_model_version` (`str`), `latest_federated_job_id` (`str`), `alert_counts` (`dict`), `banks` (`list`) | `{"is_mock": true, "dataset_name": "IBM AML-Data HI-Small (MOCK PLACEHOLDER)", "split_summary": {"train": {"window": "2022-09-01 to 2022-09-06", "rows": 3100000, "prevalence": 0.001}, ...` | Clean. Contains aggregate bank rows/unique entity counts only (`bank_id`: `bank_A`..`bank_D`). |
| `artifacts/mock/federated_training.json` | 2,473 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `outer_cycles` (`list`), `round_metrics` (`list`), `per_bank_metrics` (`list`), `aggregation_comparison` (`dict`), `registry_versions` (`list`), `active_alias` (`str`), `active_version` (`str`), `rollback_candidate_version` (`str`) | `{"is_mock": true, "outer_cycles": [{"cycle_id": 1, "train_window": "2022-09-01..2022-09-03", "eval_window": "2022-09-03..2022-09-05", "rounds_completed": 5, "status": "completed", "candidate_version": "v0.1.0-mock"}, ...` | Clean. Aggregate metrics and version metadata only. |
| `artifacts/mock/privacy.json` | 1,479 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `active_mode` (`str`), `record_level_dp` (`dict`), `client_level_dp` (`dict`), `mia_results` (`dict`), `token_linkage_results` (`dict`), `egress_rejections` (`dict`), `channel_traffic` (`dict`), `privacy_utility_curve` (`list`) | `{"is_mock": true, "active_mode": "P2", "record_level_dp": {"mechanism": "Opacus DP-SGD", "privacy_unit": "transaction_record", "epsilon": 6.42, "delta": 1e-05, "accountant": "rdp", "noise_multiplier": 1.1, ...` | Clean. Aggregate counts and DP metrics only. |
| `artifacts/mock/cross_bank.json` | 1,924 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `nodes` (`list`), `edges` (`list`), `detected_patterns` (`list`), `release_gate_summary` (`dict`), `e6_evaluation_summary` (`dict`) | `{"is_mock": true, "nodes": [{"id": "tok_acct_a1b2c3d4", "namespace": "acct", "risk_band": "high", "seen_at_n_banks_band": "2_banks"}, ...` | Clean. Uses pseudonymous tokens (`tok_acct_*`, `tok_ent_*`), bucketed bands, and `component_id` strings (`cmp-mock-001`). No raw account/entity IDs. |
| `artifacts/mock/investigation.json` | 1,166 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `alerts` (`list`) | `{"is_mock": true, "alerts": [{"alert_id": "alert-mock-001", "bank_id": "bank_A", "token": "tok_acct_a1b2c3d4", "fused_risk_score": 0.89, "local_xgboost_score": 0.76, "global_mlp_score": 0.72, "graph_feature_score": 0.84, "ring_score": 86, ...` | Clean. Uses token (`tok_acct_*`), coarse `time_bucket`, SHAP feature names, and 1-2 hop neighbour tokens. No raw account/entity IDs or exact timestamps/amounts. |
| `artifacts/mock/typology_demo.json` | 694 B | Mock (`is_mock: true`) | `is_mock` (`bool`), `held_out_typology` (`str`), `seeding_bank_id` (`str`), `outer_cycle` (`int`), `round_results` (`list`), `comparison_summary` (`dict`) | `{"is_mock": true, "held_out_typology": "CYCLE", "seeding_bank_id": "bank_C", "outer_cycle": 2, "round_results": [{"round": 1, "mlp_only_recall": 0.12, ...` | Clean. Typology recall curves and `seeding_bank_id` only. |

---

## 4. Backend Functions the UI Would Call

Note: `backend/api/` does **not** exist yet (FastAPI endpoints, Pydantic response models for API RBAC, SSE/WebSocket streaming for Live Run, and OpenAPI schema generation are all **not implemented**). Underlying backend domain modules exist as follows:

- **Demo trigger** (`backend/orchestrator/demo_trigger.py`):
  - `run_demo_cycle(audit_dir: Optional[Path | str] = None, production_registry: Optional[ModelRegistry] = None, config_path: Path | str = 'configs/mlops_schedule.yaml') -> DemoCycleResult`
  - Returns `DemoCycleResult(run_id: str, duration_seconds: float, rounds_completed: int, new_weights_checksum: str, egress_block_rule: str, k_release_status: str, corroboration_band: str, gate_decision: str, gate_checks_summary: list[dict[str, Any]], audit_entries: list[dict[str, Any]], firewall_rejections: list[dict[str, Any]], production_alias_untouched: bool)`.
- **Model Registry** (`backend/mlops/model_registry.py`):
  - `ModelRegistry(tracking_uri: Path | str = 'artifacts/models/mlruns', registered_model_name: str = 'finshield_global_mlp', experiment_name: str = 'finshield_mlops')`
  - `.get_deployment_history() -> list[dict[str, Any]]`
  - `.get_lineage(model_version: str) -> Optional[ModelLineageRecord]`
  - `.get_rollback_history() -> list[RollbackEvent]`
  - `.get_version_by_alias(alias: str) -> Optional[ModelLineageRecord]`
  - `.record_deployment(model_version: str, verified_bank_checksums: dict[str, bool], actor: str = 'mlops_pipeline') -> dict[str, Any]`
  - `.record_rollback(event: RollbackEvent) -> RollbackEvent`
  - `.register_candidate(record: ModelLineageRecord, weights: Optional[Mapping[str, Any]] = None) -> dict[str, Any]`
  - `.set_alias(alias: str, model_version: str) -> None`
  - `.update_status(model_version: str, status: ModelStatus, promotion_result: Any = None) -> ModelLineageRecord`
- **Promotion Gates** (`backend/mlops/promotion_gates.py`):
  - `PromotionGateEvaluator(gate_config: Optional[Mapping[str, Any]] = None, config_path: Path | str = 'configs/mlops_schedule.yaml')`
  - `.evaluate(model_version: str, candidate_global_metrics: Mapping[str, float], candidate_per_bank_metrics: Mapping[str, Mapping[str, float]], feature_schema_version: str, expected_feature_schema_version: str = 'v1.0.0', reproducibility_hashes: Optional[Mapping[str, Optional[str]]] = None, privacy_mode: str = 'P2', privacy_state: Optional[Mapping[str, Any]] = None, baseline_global_metrics: Optional[Mapping[str, float]] = None, baseline_per_bank_metrics: Optional[Mapping[str, Mapping[str, float]]] = None, weights: Optional[Mapping[str, Any]] = None, metrics_split: str = 'val', is_initial_baseline: bool = False) -> GateEvaluationOutcome`
- **Deployment & Rollback** (`backend/mlops/deployment.py`, `backend/mlops/rollback.py`):
  - `ModelDeployer(registry: ModelRegistry, bus: TransportBus, auditor: Optional[SecurityAuditor] = None, expected_clients: Sequence[str] = ('bank_A', 'bank_B', 'bank_C', 'bank_D'))`
  - `.deploy(candidate: DeploymentBundle, clients: Sequence[Any], previous_bundle: Optional[DeploymentBundle] = None, job_id: str = 'deploy-job') -> DeploymentResult`
  - `RollbackManager(registry: ModelRegistry, auditor: SecurityAuditor, expected_clients: Sequence[str] = ('bank_A', 'bank_B', 'bank_C', 'bank_D'))`
  - `.execute_rollback(from_version: str, target_bundle: DeploymentBundle, clients: Sequence[Any], reason: str) -> RollbackEvent`
- **Monitoring & Pipeline** (`backend/mlops/monitoring.py`, `backend/orchestrator/pipeline.py`):
  - `DriftMonitor(config: Optional[Mapping[str, Any]] = None, config_path: Path | str = 'configs/mlops_schedule.yaml')` -> `.evaluate(...) -> MonitoringReport`
  - `MLOpsPipeline.run_three_cycles(...) -> list[CycleExecutionResult]`
  - `MLOpsPipeline.execute_injected_drills(...) -> dict[str, Any]`
  - `export_mlops_and_overview_artifacts(...) -> tuple[Path, Path]`
- **Security Auditor** (`backend/security/auditor.py`):
  - `SecurityAuditor(log_path: Optional[Path | str] = None)`
  - `.log_accepted(gate: str, envelope: MessageEnvelope, payload_bytes: int, envelope_hash: str) -> dict[str, Any]`
  - `.log_quarantine(record: QuarantineRecord) -> dict[str, Any]`
  - `.log_rejected(gate: str, sender_bank_id: str, message_type: Optional[str], rule_violated: str, reason: str, payload_bytes: int, envelope_hash: str, ...) -> dict[str, Any]`
  - `.read_events() -> list[dict[str, Any]]`
- **Quarantine & Egress Firewall** (`backend/security/ingress_validator.py`, `backend/security/egress_firewall.py`):
  - `IngressValidator(...).validate(raw_or_envelope: MessageEnvelope | Mapping[str, Any], authenticated_peer_id: str, now: Optional[datetime] = None) -> tuple[MessageEnvelope, BaseModel]`
  - `EgressFirewall(...).inspect(envelope: MessageEnvelope) -> BaseModel`
  - **Quarantine API**: There is **no** standalone `quarantine.py` or persistent quarantine reader API. `IngressValidator` appends `QuarantineRecord` entries to an in-memory `_quarantine` list and emits metadata-only events via `SecurityAuditor.log_quarantine(record)` (readable via `SecurityAuditor.read_events()` filtering `event_type == 'quarantine'`).
- **Graph Store** (`backend/graph/graph_store.py`):
  - `NetworkXGraphStore(active_key_version: str = 'v1', active_token_period_id: str = '2022-09-P1', edge_ttl_hours: int = 168)`
  - `.ingest_edge(bank_id: str, edge: M3AggregatedEdgeSketch) -> None`
  - `.ingest_flag(bank_id: str, flag: M4FlagReport) -> None`
  - `.get_token_corroboration(token: str, namespace: Optional[str] = None) -> dict[str, Any]`
  - `.get_component_summary(token: str) -> dict[str, Any]`
  - `.get_subgraph_for_tokens(tokens: set[str], max_hops: int = 2) -> dict[str, Any]`
  - `.has_submitted_token(bank_id: str, token: str) -> bool`
  - `.expire_stale(current_bucket: str) -> int`
- **Release Gate** (`backend/graph/release_gate.py`):
  - `ChannelBReleaseGate(graph_store: NetworkXGraphStore, detector: Optional[GraphPatternDetector] = None, k_threshold: int = 2, hint_version: str = 'v1.0.0', max_queries_per_period: int = 100, max_queries_per_window: int = 20, rate_window_seconds: int = 60, probing_threshold: int = 3, redis_client: Optional[Any] = None, redis_url: Optional[str] = None, namespace: str = 'finshield:release_gate')`
  - `.request_hints(requesting_bank_id: str, tokens: Sequence[str], current_bucket: str) -> list[HintReleaseDecision]`
- **Model Service** (`backend/bank_runtime/model_service.py`):
  - `BankModelService(bank_id: str, local_model: ScorerModel, global_model: ScorerModel, expected_feature_schema_version: str = 'v1.0.0', expected_feature_names: Optional[Sequence[str]] = None, calibration_version: Optional[str] = None, threshold_version: Optional[str] = None)`
  - `.score(feature_rows: Sequence[Sequence[float]], feature_schema_version: str, feature_names: Optional[Sequence[str]] = None) -> ModelScoreResult`
  - `.update_global_model(new_global_model: ScorerModel, expected_checksum_sha256: Optional[str] = None, weights_payload: Optional[Mapping[str, Any]] = None, calibration_version: Optional[str] = None, threshold_version: Optional[str] = None) -> None`
- **Backend REST/HTTP API (`backend/api/`)**: **Not implemented**.

---

## 5. Gap Table

| Page | Data needed | Produced by | Status | Owner |
|---|---|---|---|---|
| All pages (API & RBAC boundary) | FastAPI HTTP endpoints enforcing per-role projection, stripping raw IDs, returning typed OpenAPI schemas | `backend/api/` | Missing (not implemented yet) | Frontend / API team (BE-3) |
| Overview | `overview.json` (real bank counts, dataset splits, active Global MLP version, alert counts) + `e1_baselines.json` | `backend.orchestrator.pipeline` + `ml.experiments.e1_baselines` | Mock only (`artifacts/mock/overview.json` exists; `ml/` empty, no real `artifacts/experiments/`) | BE-2 + ML |
| Alerts and investigation | `investigation_alerts.json` (per-bank fused/local/global/graph/ring scores, top-5 XGBoost-only SHAP reasons, 1-2 hop neighbourhood, model/schema/calibration/threshold versions); counts-only projection for non-bank roles | `ml.experiments.runner` / `ml.explain.shap_explainer` + `backend/api/` projection | Mock only (`artifacts/mock/investigation.json` exists; `ml/explain/shap_explainer.py` is 0 B) | ML + API |
| Network | `e6_graph_patterns.json`, `cross_bank_intelligence.json`, plus role-filtered `NetworkXGraphStore` / `ChannelBReleaseGate` view (own submitted tokens + M6 hints for bank roles; full token graph for Consortium Operator; E6 aggregate for Evaluator) | `backend.graph.eval_e6`, `backend.graph.graph_store`, `backend.graph.release_gate` | Code implemented in `backend/graph/`, no generated `artifacts/experiments/e6_*.json` yet (uses `artifacts/mock/cross_bank.json`) | BE-1 + API |
| Models | `mlops_lifecycle.json`, `e2_federated_uplift.json`, live `ModelRegistry` lineage, `PromotionGateEvaluator` checks (per-check status for Checklist card), alias & rollback status | `backend.mlops.model_registry`, `backend.mlops.promotion_gates`, `backend.orchestrator.pipeline`, `ml.experiments.e2_federated_uplift` | Backend MLOps implemented, no real `artifacts/experiments/` or `ml/` uplift runs yet (uses `artifacts/mock/federated_training.json`) | BE-2 + ML |
| Privacy and security | `privacy.json` / `e3_privacy_utility.json`, real `SecurityAuditor.read_events()`, `IngressValidator` quarantine metadata, active privacy mode (`P0`–`P3`), separate record DP (`P2`) & client DP (`P1`), MIA AUC | `ml.privacy.*`, `ml.experiments.e3_privacy_utility`, `ml.experiments.e5_membership_inference`, `backend.security.auditor` | Mock only for `privacy.json` (`ml/` 0 B); `SecurityAuditor` exists (`artifacts/audit/audit.log` not generated) | ML + BE-1 + API |
| Typology lab | `e7_heldout_typology.json` (held-out typology round recall curves: MLP-only vs Graph-only vs Fusion, seeding bank) | `ml.experiments.e7_heldout_typology` | Mock only (`artifacts/mock/typology_demo.json`; `ml/` is 0 B) | ML |
| Live run (Bank Lanes) | Interactive `run_demo_cycle()` step/lane timeline events (M1..M6, Gate 1 block, Gate 2 check, k>=2 hint, promotion gate decision) projected to own lane vs 4 lanes | `backend.orchestrator.demo_trigger` + `backend/api/` | `run_demo_cycle` exists in backend; live API endpoint, per-bank step event stream, and lane-scoped projection missing | BE-2 + API |

---

## 6. Local Toolchain Versions

- **Python**: `3.11.9`
- **Node.js**: `v24.14.0`
- **npm**: `11.9.0`
