# FinShield Frontend & API QA Report (Task 9)

**Date:** 2026-12-28  
**Branch / Commit Target:** `final_backend` (tag `frontend-v1`)  
**Spec Reference:** [SPEC.md](file:///d:/projects/FinShield/fiesta-Finshield/docs/frontend/SPEC.md)

---

## 1. Real Data Binding & Artifact Status

| Item | Status | Evidence & Notes |
|---|---|---|
| Remote sync & `artifacts/experiments/` | **PASS (mock active)** | Fetched all remotes (`git fetch --all --prune`). `origin/ml` contains updated ML scripts only (`ml/`); no `data/` IBM AML CSV or `artifacts/experiments/*.json` artifacts exist locally. |
| Default endpoint provenance table | **PASS** | Probed all 21 GET endpoints via `TestClient(create_app())` under default repo settings (`source=mock` clearly labelled everywhere). |
| Edge values (`NaN`, `Infinity`, unknown enums) | **PASS** | Fixed `backend/api/adapters/common.py:opt_float` to check `math.isfinite()` (preventing JSON 500s on `NaN`/`Infinity`). Verified in `tests/api/test_task9_qa_regressions.py`. |

### Endpoint Data Provenance Table

| Endpoint | Default Source | Artifact / Producer | Owner |
|---|---|---|---|
| `GET /api/health`, `/api/meta` | `mock` | Aggregated readiness & `artifacts/mock/overview.json` | BE-3 / API |
| `GET /api/overview` | `mock` | `artifacts/mock/overview.json` (fallback: `fixture_overview`) | ML / BE-2 -> API |
| `GET /api/alerts`, `/api/alerts/{id}` | `mock` | `artifacts/mock/investigation.json` (fallback: `fixture_investigation`) | ML -> API |
| `PATCH /api/alerts/{id}/triage` | `live` | `artifacts/ui_state/triage.json` + metadata audit sink | BE-3 / API |
| `GET /api/network`, `/patterns` | `mock` | `artifacts/mock/cross_bank.json` (fallback: `fixture_cross_bank`) | BE-1 -> API |
| `GET /api/network/evaluation` | `mock` | `backend/api/fixtures/experiments.py:fixture_e6` (no `e6_graph_patterns.json` on disk) | BE-1 -> API |
| `GET /api/models/lifecycle`, `/training` | `mock` | `artifacts/mock/federated_training.json` (fallback: `fixture_mlops_lifecycle`) | BE-2 -> API |
| `GET /api/experiments/{e1..e5,e8}` | `mock` | `backend/api/fixtures/experiments.py` (waiting for `artifacts/experiments/e*.json`) | ML -> API |
| `GET /api/experiments/e7` | `mock` | `artifacts/mock/typology_demo.json` (fallback: `fixture_experiment("e7")`) | ML -> API |
| `GET /api/privacy`, `/privacy/firewall` | `mock` | `artifacts/mock/privacy.json` + `sample_world` audit events | ML / BE-1 -> API |
| `GET /api/audit`, `/quarantine` | `mock` / `mixed` / `live` | `artifacts/audit/audit.log` (or isolated `demo_runner` via `?run_id=`) | BE-1 / BE-3 |
| `POST /api/demo/runs` + SSE | `live` | Real deterministic `backend/orchestrator/demo_trigger.py` (`FakeRedis`, `InProcessBus`, Gate 1/2) | BE-2 |

---

## 2. Traceability

- **Status:** **PASS** — 25 metrics across Overview, Alerts, Alert Detail, Network, Models, Privacy, Typology Lab, and Live Run traced directly to artifact/fixture/API fields and verified by formula in [TRACEABILITY.md](file:///d:/projects/FinShield/fiesta-Finshield/docs/frontend/TRACEABILITY.md).

---

## 3. Privacy & Security Audit

| Check | Status | Evidence |
|---|---|---|
| Full 7-role response crawl | **PASS** | `task9_qa.spec.ts` visited all permitted routes under `bank_a`..`bank_d`, `consortium`, `security`, `evaluator`; verified zero cross-bank alert IDs in bank roles, `counts_only=true` with `items=[]` for central roles, and zero `DEMO_SYN_SRC` or `"is_laundering"` payloads. |
| URL & `localStorage` audit | **PASS** | `localStorage` contains strictly `finshield.demo_role`, `finshield.sidebar_collapsed`, `finshield.table_density`. Zero tokens (`smpl_*` / `tok_*`) in queue URLs. |
| Path traversal, bad role, oversized query | **PASS** | Verified in `tests/api/test_task9_qa_regressions.py`: invalid roles -> `401`, traversal -> `404` with no traceback/paths, oversized `?q=` (`200` chars) -> `422`. |
| XSS & dangerous DOM sinks | **PASS** | `Select-String` across `frontend/src/` confirmed `0` uses of `dangerouslySetInnerHTML`. CSV export neutralizes `= + - @` prefixes (`csv.test.ts` `2/2` passed). |
| Frontend dependency audit (`npm audit`) | **PASS** | `npm audit --omit=dev` and `npm audit`: `found 0 vulnerabilities`. |
| Python dependency audit (`pip-audit`) | **NOT TESTABLE** | `pip_audit` Python module is not installed in the workspace environment (`No module named pip_audit`). |

---

## 4. Claims Audit

| Term Audited | Status | Result |
|---|---|---|
| `anonymous`, `guaranteed`, `real-time`, `proven`, `detects fraud` | **PASS** | `0` occurrences anywhere in `frontend/src/` (`anonymous` appears only in `"never anonymous"`). |
| `secure` | **PASS** | Used solely to describe `"Pairwise-mask Secure Aggregation (Simulation)"` and explicit limitation wording; never concluded as *"safe"* or *"secure"* in `AttacksTab`. |
| `instant` | **PASS** | Used solely for Stage 1 (*Inside each bank*) in `DataMovesStrip.tsx`; Cross-bank sharing is explicitly `"Seconds to minutes"` and near real time. |
| `production` | **PASS** | Used strictly to denote the MLflow `"production"` alias in `Overview` / `Models` lifecycle headers and `"production alias untouched"` disclosures; no claim of real-world production deployment. |

---

## 5. Accessibility & Design Token Verification

| Check | Status | Evidence |
|---|---|---|
| Axe scans across all routes & roles | **PASS** | `0` serious/critical/minor Axe violations across all 17 Playwright tests (`shell_and_gallery` + Tasks 4–9, 24 screenshot captures). |
| Keyboard-only navigation & focus return | **PASS** | Gallery keyboard pass, `j`/`k`/Enter/`Space`/`x` alert shortcuts, arrow-key step replay on `/live` & `/typology`, `Esc` closing dialogs/drawers/presentation mode. |
| 200% zoom (`640x480` viewport) | **PASS** | `task9_qa.spec.ts` confirmed `scrollWidth - innerWidth <= 20` on Overview at `640px` width. |
| WCAG contrast audit (`tokens.css`) | **PASS** | Verified mathematically across all 16 token pairs (`--ink`/`--surface`: `17.23:1`, `--ink-faint`/`--surface`: `4.77:1`, `--risk-high`/`soft`: `5.40:1`, `--risk-medium`/`soft`: `5.52:1`, `--ok`/`soft`: `5.70:1`, bank accents `>= 5.59:1`). |
| Grayscale / colour-blind redundancy | **PASS** | Bank badges pair color with explicit bank letter (`A`–`D`); risk badges pair color with distinct icons (filled triangle, half circle, hollow circle) and text; live lane blocks pair color with solid vs dashed borders and icons. |
| Reduced motion & chart table views | **PASS** | `base.css` `@media (prefers-reduced-motion: reduce)` forces `0.01ms` transitions/animations; every Recharts/Cytoscape view (`ChartFrame`, `ConnectedTokensGraph`, `NetworkPage`, `TypologyPage`) includes a working table view. |

---

## 6. Performance & Resilience

| Check | Status | Measured Result / Notes |
|---|---|---|
| Offline built bundle & self-hosted fonts | **PASS** | `task9_qa.spec.ts` blocked all non-localhost URLs on `127.0.0.1:8000`: `0` external requests, `document.fonts.status === "loaded"`. |
| Lazy-loaded chart & graph chunks | **PASS** | Built chunks (`vite build`): `index-*.js` (`455.64 kB` / `145.50 kB` gzip), lazy `LineChart` (`413.19 kB` / `116.24 kB` gzip), lazy `BarChart` (`26.18 kB`), lazy `cytoscape-fcose` (`561.60 kB` / `171.16 kB` gzip), lazy route chunks `8–49 kB`. |
| Machine runtime measurements | **PASS** | Measured in `task9_qa.spec.ts` (`test-results/task9-metrics.json`): Overview load `1559 ms`, Alerts table filter `46 ms`, Network Cytoscape graph render `1312 ms`. |
| Failure drills (`503`, latency, corrupt JSON, SSE cut) | **PASS** | `503` renders `ErrorState` + working `Retry`; `1.2s` latency renders skeleton without blank screen; corrupt JSON renders clean error boundary/state; SSE drop recovers via `GET /api/demo/runs/{id}`. |
| 15-minute memory/connection soak | **NOT TESTABLE** | Not executed inside interactive verification due to 15-minute continuous wall-clock constraint; SSE unmount & role-switch cleanup unit-tested and Playwright-verified across 10+ navigation switches (`task5_network_typology`, `task8_live`). |

---

## 7. Design Review (Two Rounds in `docs/frontend/screenshots/`)

- **Round 1 findings fixed:**
  1. `sample_world.py`: aligned generated `fused_score` ranges with `risk_band` (`high >= 0.76`, `medium 0.48–0.72`, `low 0.18–0.42`) so `Medium`/`Low` badges never appeared beside red `>= 0.75` bars.
  2. `OverviewPage.tsx` & `ActiveModelPanel.tsx`: sourced `verifiedBanks` from `overviewData.participants.filter(p => p.verified)` (`4 of 4 verified banks`) instead of bank-scoped lifecycle metadata (`1 of 4`), fixing contradiction with the Consortium table below.
  3. `ConnectedTokensGraph.tsx`: removed `truncate` on the footer hint so `"Select or hover an edge to inspect amount and time buckets."` wraps cleanly without ellipsis cutoff.
  4. `TimelineSection.tsx`: widened axis event cards (`min-w-[148px]`) and prevented bucket clipping (`2022-09-07T06_to_12`).
- **Round 2 re-capture:** Rebuilt `frontend/dist`, captured all 24 screenshots (`bank_a` & `consortium` at `1440x900` and `1280x720`), inspected updated images (`bank_a-overview-1280x720.png`, `bank_a-alerts-1280x720.png`, `bank_a-alert-detail-1440x900.png`, `bank_a-privacy-1440x900.png`, `consortium-typology-1440x900.png`) — all spacing, contrast, wrapping, alignment, and hierarchy checks passed cleanly.

---

## 8. Regression & Bug Hunt Summary (Section 10)

| # | Bug Target | Finding & Resolution | Verification |
|---|---|---|---|
| 1 | Old role's data flashing | Already prevented via synchronous `queryClient.cancelQueries()` + `queryClient.clear()` before `setRoleState`; live SSE closes & resets on role switch. | `Shell.test.tsx`, `task4`, `task8` |
| 2 | Filters lost when going back from an alert | **Fixed:** Passed `returnSearch: window.location.search \|\| location.search` via router state (`AlertsPage` / `AlertPreviewDrawer`) and updated `<Link to={backTo}>` in `AlertDetailPage`; fixed synchronous `window.location.search` base in `AlertsPage:updateParam` so rapid filter+sort actions keep all params. | `task9_qa.spec.ts` |
| 3 | Prev/next ignoring filter and sort | **Fixed:** Preserved `{ alertIds, returnSearch }` across `Prev`/`Next` navigations in `AlertDetailPage`. | `task9_qa.spec.ts` |
| 4 | Triage differing across views | `useTriageMutation` invalidates both `[role, "alerts"]` and `[role, "overview"]`. | `task4_investigation.spec.ts`, `test_task9_qa_regressions.py` |
| 5 | Overview counts disagreeing with queue/models | **Fixed:** Aligned `overview.py` low-risk fallback to `normalize_risk_band` and fixed `OverviewPage` verified banks count (`4 of 4`). | `test_task9_qa_regressions.py`, `bank_a-overview-1280x720.png` |
| 6 | Duplicate event streams on `/live` revisit | Single `LiveRunProvider` above router preserves finished run and tears down `EventSource` before any new connection. | `task8_live.spec.ts` |
| 7 | Zero-size charts in hidden tabs | Conditional tab rendering mounts Recharts/Cytoscape only on active tabs inside sized containers. | `task5`, `task6`, `task7` |
| 8 | Popovers/tooltips clipped | Radix `collisionPadding={12}` + right-aligned anchored popovers. | Visual inspection (`1280x720`) |
| 9 | Null/NaN shown as `0` or `"undefined"` | **Fixed:** Guarded `opt_float` with `math.isfinite`; frontend renders `"Not available"`. | `format.test.ts`, `test_task9_qa_regressions.py` |
| 10 | Score rounding matching threshold (`0.65` vs `0.648`) | **Fixed:** Added `formatScoreWithThresholdPrecision` showing 3 decimals when 2-decimal strings match yet differ (`0.704` vs `0.700`, observed live on `alert-smpl-033: 0.648`). | `format.test.ts`, `task9_qa.spec.ts` |
| 11 | Browser timezone shifting buckets | `formatBucketLabel` renders coarse bucket strings verbatim. | `format.test.ts` |
| 12 | Deep-link refresh `404` in demo mode | Verified `main.py` `_spa_fallback` serves `index.html` HTTP `200` on `/alerts/alert-smpl-001`, `/models`, `/privacy`, `/live`. | `test_task9_qa_regressions.py`, `task9_qa.spec.ts`, `run_demo.ps1` |

---

## 9. Fresh-Eyes Walkthrough (4 Personas)

1. **Bank A Investigator:** Landed on Overview -> spotted `8 high-risk alerts` and top 5 queue -> clicked `alert-smpl-001` -> read `0.83 above 0.65`, Local vs Global vs Graph signals, XGBoost-only SHAP bars, `Cycle` hint, and `Connected tokens` without dead ends -> returned via `Back to alerts` with queue state intact. *Note for future work:* If an investigator opens `/alerts/:id` directly by pasted URL without visiting `/alerts`, `Prev`/`Next` remain disabled because filter/sort order belongs to the queue session.
2. **Consortium Operator:** Verified `21 high-risk and 60 total open alerts` on Overview with zero raw customer rows -> ran **Live run** (`Run live cycle`), traced Bank A's blocked M4 payload -> inspected cross-bank `Cycle` (`pat-smpl-01`) in **Network** -> checked `E1`/`E2`/`E8` on **Models -> Results**.
3. **Security Operator:** Defaulted cleanly to **Firewall and audit** on `/privacy`, filtered `Gate 1 -> Blocked` in 2 clicks, inspected allow-listed metadata drawer (`FORBIDDEN_FIELD`), exported sanitized CSV, and confirmed Network/Typology routes cleanly return *"Not available for this role"*.
4. **Evaluator / Judge:** Used Presentation mode (`Esc` exit) and step-by-step replay on `/live`, verified `Sample data` provenance badges, separate `P1` vs `P2` axes on `/privacy`, E5 overfit stress disclosure, and `CYCLE` held-out generalisation on `/typology`.

---

## 10. Full Final Verification Summary

| Suite / Command | Outcome | Count / Evidence |
|---|---|---|
| `python -m pytest tests/api tests/unit -q --tb=short` | **PASS** | `121 passed, 1 warning` |
| `npm run typecheck` (`tsc -b --noEmit`) | **PASS** | Exit code `0` |
| `npm run lint` (`eslint` + `check-no-raw-colors.mjs`) | **PASS** | Exit code `0`, `0` raw hex/off-system colors |
| `npm test` (`vitest run`) | **PASS** | `4 files, 12 tests passed` |
| `npm run build` (`vite build`) | **PASS** | Exit code `0`, bundle + self-hosted fonts emitted to `frontend/dist/` |
| One-command launcher (`.\run_demo.ps1`) | **PASS** | `/api/health` (`200`), deep-link `/alerts/alert-smpl-001` (`200`) |
| `npx playwright test --workers=1 --reporter=line` | **PASS** | `17 passed` (`shell_and_gallery`, `task4`..`task9`, `0` Axe violations) |
| `npm audit --omit=dev` / `npm audit` | **PASS** | `0 vulnerabilities` |
