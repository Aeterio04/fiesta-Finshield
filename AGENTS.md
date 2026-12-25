# FinShield Agent Rules (`AGENTS.md`)

Single source of workspace rules for all AI coding agents in this repository.

## 1. Source of Truth (Priority Order)

1. [docs/FinShield_PRD_IBM_AML_HI_Small_Cybersecurity_Data_Partitioning.md](docs/FinShield_PRD_IBM_AML_HI_Small_Cybersecurity_Data_Partitioning.md)
2. [docs/finshield_4_day_engineering_sprint_plan.md](docs/finshield_4_day_engineering_sprint_plan.md)
3. [docs/FinShield_architecture_decision.md](docs/FinShield_architecture_decision.md)

When docs conflict, the higher-ranked file wins.

## 2. Branch & Push Policy (Mandatory)

- **Never push directly to `main`.** Changes reach `main` only via reviewed PRs / team integration merges.
- Check which domain folder your changes touch and push **only** to its matching branch:

| Changed Path | Target Branch |
|---|---|
| `frontend/**` (and `artifacts/mock/**`) | `frontend` |
| `backend/**` | `backend` |
| `ml/**` | `ml` |
| `shared/**`, `configs/**` | Frozen contracts — confirm with user before editing or pushing |

- Each domain branch contains all folders; do not edit another domain's folder unless explicitly asked and coordinated.
- If changes span multiple domains, stop and ask the user how to split them before pushing.

## 3. Documentation Policy (`docs/`)

All documentation lives under `docs/`. Root-level `docs/` holds only source-of-truth docs and `GETTING_STARTED.md`. Place all other docs in the matching subfolder:

| Folder | Purpose & Required Format |
|---|---|
| `docs/logs/` | Per-branch work log: `frontend.md`, `backend.md`, `ml.md`. One entry per change: `YYYY-MM-DD HH:MM — <max 1-line summary>`. |
| `docs/handoffs/` | Cross-person task handoffs. Must include at least **date** and **title**. |
| `docs/decisions/` | Research notes and architecture/design decision docs. |
| `docs/runs/` | Test and experiment runs (**date, purpose, result**). Exclude routine post-task `pytest` runs. |
| `docs/general/` | Anything not covered by the folders above. |

Log every meaningful change you make in the corresponding `docs/logs/<branch>.md` file.

## 4. Frozen Contracts & Security

- **`shared/`** (`schemas/`, `interfaces/`) and **`configs/`** are frozen Day-0 contracts; do not modify without user approval.
- **Never commit** `data/raw/`, `*.pem`, `*.key`, `hmac_*.json`, `.env`, or `artifacts/{data,models,experiments,audit}/` (only `artifacts/mock/` is committed).
- Keep **M5 Behaviour Sketch** (`shared/schemas/messages.py`) disabled in the baseline.
- **No raw account or entity IDs** in central server payloads, logs, `quarantine` records, or dashboard artifacts.

## 5. Quick Reference

- Setup (Python 3.11 env, `HI-Small` pinning, dev keys): [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)
