# FinShield Frontend & API Guide

React + TypeScript frontend and thin FastAPI service for the FinShield 4-bank privacy-preserving fraud intelligence prototype (synthetic IBM AML HI-Small dataset).

## 1. Prerequisites
- **Python:** 3.11+ (`python --version`) with dependencies from `requirements.txt` installed (`fastapi`, `uvicorn`, `pydantic`, `pytest`, `networkx`, `fakeredis`, `cryptography`, `mlflow`).
- **Node.js:** 24.x (`node --version`, `npm --version`).

## 2. One-Command Demo Start
From the repository root:

- **Windows PowerShell:**
  ```powershell
  .\run_demo.ps1
  ```
- **Bash / Linux / macOS:**
  ```bash
  ./run_demo.sh
  ```

This builds `frontend/dist` if missing, sets `FINSHIELD_API_MODE=demo`, binds `127.0.0.1:8000`, and serves both `/api/*` and the single-page React app (with SPA fallback on deep links like `/alerts/alert-smpl-001` and `/live`).

## 3. Local Development Workflow
1. **Start the API server** (from repo root):
   ```powershell
   $env:FINSHIELD_API_MODE="dev"
   python -m uvicorn backend.api.main:app --host 127.0.0.1 --port 8000
   ```
2. **Start the Vite dev server** (from `frontend/`):
   ```powershell
   cd frontend
   npm ci
   npm run dev -- --port 5173
   ```
   Open `http://127.0.0.1:5173/`. Vite proxies `/api/*` requests to `127.0.0.1:8000`.
3. **Regenerate TypeScript types from OpenAPI** whenever `backend/api/` Pydantic response models or routers change:
   > Ensure port `8000` is either serving the *new* API or stopped so `gen-api.mjs` invokes `backend.api.main:app.openapi()` directly.
   ```powershell
   cd frontend
   npm run gen:api
   ```

## 4. Folder Structure
```text
backend/api/
  main.py            FastAPI factory, error envelope handlers, demo SPA fallback
  settings.py        Environment-backed paths & flags
  deps.py            X-FinShield-Role parsing, strict Scope RBAC matrix
  sources.py         Artifact loader (experiments/ -> mock/ -> fixtures/), mtime cache
  demo_runner.py     Single-active-run SSE coordinator wrapping demo_trigger.py
  triage_store.py    Atomic UI triage store (artifacts/ui_state/triage.json)
  adapters/          Explicit field-copy adapters (extra="forbid")
  models/            Pydantic allow-listed response schemas
  routers/           meta, overview, alerts, network, models, experiments, privacy, audit, demo
  fixtures/          Coherent seed-42 fallback world (smpl_ prefix)

frontend/src/
  app/               App, providers, Shell, RoleRouteGuard, CommandPalette, Router
  design/            tokens.css (palette/spacing/type), typography.css, base.css
  components/ui/     Generic UI primitives (Button, Table, Drawer, Dialog, Popover, Select...)
  components/domain/ FinShield components (BankBadge, TokenChip, ScoreBar, ChartFrame...)
  features/          Route pages (overview, alerts, network, models, privacy, typology, live)
  lib/               api/client, api/hooks, generated schema.d.ts, format, csv, securityCodes
```

## 5. Quality Verification Commands
Run from repo root (`d:\projects\FinShield\fiesta-Finshield`):
```powershell
python -m pytest tests/api tests/unit -q --tb=short
```
Run from `frontend/`:
```powershell
npm run typecheck
npm run lint
npm test
npm run build
npx playwright test --workers=1
```

## 6. How to Add a New Page Safely
1. Add the Pydantic response model (`extra="forbid"`) and router under `backend/api/`, enforcing `Scope` filtering **before** aggregation or pagination.
2. Add API RBAC and leak tests in `tests/api/`.
3. Regenerate types with `npm run gen:api`.
4. Add a `PageKey` entry to `ROLE_ALLOWED_PAGES` in `frontend/src/lib/roleStore.tsx` and wire a lazy route + `<RoleRouteGuard>` in `frontend/src/app/Router.tsx`.
5. Use only CSS variables from `tokens.css` (checked automatically by `npm run lint`), wrap data fetches in `<DataBoundary>`, include table alternatives for charts, and add Playwright + Axe tests in `frontend/tests/e2e/`.

## 7. Known Limits & Honest Disclosures
- **Synthetic dataset:** Built on IBM AML HI-Small split across 4 simulated banks (`bank_A`..`bank_D`).
- **Artifacts status:** `artifacts/experiments/` is empty in this workspace (`data/` is not present locally), so static experiment/overview/alert views render clearly badged **Sample data** (`source: "mock"` / `"mixed"`).
- **Live cycle isolation:** Clicking **Run live cycle** executes `backend/orchestrator/demo_trigger.py` in an isolated in-memory namespace (`FakeRedis`, fresh keys, temporary audit log) so MLflow `production` aliases and real `audit.log` are never mutated.
- **Demo role switcher:** `X-FinShield-Role` demonstrates RBAC boundaries and API enforcement; it is **not** production authentication.
- **Transport & SecAgg:** In-process transport uses Ed25519 signatures and ACLs without mTLS (`NFR-SEC-01` not implemented). Privacy mode `P3` is a prototype simulation only.
