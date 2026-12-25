# FinShield Agent Guidelines (`AGENTS.md`)

All AI coding agents working in this repository **must** follow these rules.

## 1. Branch & Push Policy (Mandatory)

- **Never push directly to `main`.**
- This repository uses **three domain branches** in addition to `main`:
  - `frontend` — owns `frontend/` (and `artifacts/mock/` when updating UI mocks)
  - `backend` — owns `backend/`
  - `ml` — owns `ml/`
- Before committing or pushing any change:
  1. Check which domain folder(s) your changes touch (`frontend/`, `backend/`, or `ml/`).
  2. Switch to (or verify you are on) the matching domain branch (`frontend`, `backend`, or `ml`).
  3. Commit and push **only to that domain branch** (`git push origin <domain-branch>`).
- Each domain branch contains the full repository structure (including the other domain folders), but agents on a domain branch must **not** modify other domains' folders unless the user explicitly asks and the change is coordinated across teams.
- Changes to `main` happen only via reviewed Pull Requests / team integration merges (see `docs/finshield_4_day_engineering_sprint_plan.md`).

### Quick Domain Check

| Changed Path | Target Branch |
|---|---|
| `frontend/**` | `frontend` |
| `backend/**` | `backend` |
| `ml/**` | `ml` |
| `shared/**`, `configs/**` | Frozen Day-0 contracts — stop and confirm with the user before editing or pushing |

If changes span **multiple domains** in a single request, stop and ask the user how to split them across branches before pushing.

## 2. Frozen Contracts & Security Rules

- **`shared/`** (`shared/schemas/`, `shared/interfaces/`) holds frozen Day-0 cross-team contracts. Do not alter schemas or abstract interfaces without explicit user approval and team sync.
- **Never commit secrets, raw data, or generated artifacts**:
  - No `data/raw/` CSVs/TXTs
  - No `*.pem`, `*.key`, `hmac_*.json`, or `.env` files
  - No `artifacts/data/`, `artifacts/models/`, `artifacts/experiments/`, or `artifacts/audit/` outputs (only `artifacts/mock/` is committed)
- **M5 Behaviour Sketch** (`shared/schemas/messages.py`) must remain disabled in the baseline.
- **No raw account or entity IDs** in central server payloads, logs, `quarantine` records, or dashboard artifacts.

## 3. Useful References

- [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) — local Python 3.11 env, `HI-Small` dataset pinning, and dev key generation
- [docs/finshield_4_day_engineering_sprint_plan.md](docs/finshield_4_day_engineering_sprint_plan.md) — team ownership matrix and daily tasks
- [docs/FinShield_architecture_decision.md](docs/FinShield_architecture_decision.md) — three-speed real-time architecture
