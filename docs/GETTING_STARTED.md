# FinShield — Getting Started (Day-0 Setup Guide)

This guide covers the **three local setup tasks** left for each engineer to run on their own machine after pulling the bootstrapped repository:

1. **Environment & Tooling Setup** (Python 3.11, dependencies, Redis/`fakeredis`, MLflow)
2. **Getting the Raw Dataset & Pinning SHA-256 Hashes** (`HI-Small`)
3. **Generating Local Dev Keys (Git-Ignored)** (per-bank signing keys, server TLS dev cert, bank-only HMAC key)

> [!IMPORTANT]
> **Already completed in this repo:**
> - Repository directory & file scaffold (`shared/`, `ml/`, `backend/`, `frontend/`, `tests/`, `artifacts/`)
> - Pinned `requirements.txt`
> - Frozen Day-0 configs (`configs/seeds.yaml`, `configs/feature_schema_v1.yaml`, `configs/privacy_modes.yaml`, `configs/mlops_schedule.yaml`)
> - Frozen cross-team interface contracts (`shared/schemas/*`, `shared/interfaces/*`)
> - Schema-valid mock frontend artifacts (`artifacts/mock/*.json`)

---

## 1. Environment & Tooling Setup

### 1.1 Create Python 3.11 Virtual Environment

**Windows (PowerShell):**
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux (bash):**
```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 1.2 Verify Core Imports

```bash
python -c "import torch, opacus, xgboost, polars, duckdb, mlflow, streamlit, cryptography, networkx, pydantic; print('All core imports OK')"
```

### 1.3 Start Local Redis (Optional)

FinShield uses **Redis** for event-time rolling counters, nonce replay protection, and Channel B query-budget rate limits. If you do not run Redis locally, the backend falls back to `fakeredis` automatically (already included in `requirements.txt`).

```bash
# Option A: Docker (if Docker is installed)
docker run -d --name finshield-redis -p 6379:6379 redis:7-alpine

# Option B: No Docker — fakeredis works out of the box with zero setup.
```

### 1.4 Start Local MLflow Tracking Server

Model registry lineage and artifacts are stored under `artifacts/models/mlruns` (git-ignored).

```bash
mlflow ui --backend-store-uri ./artifacts/models/mlruns --host 127.0.0.1 --port 5000
```

Open `http://127.0.0.1:5000` in your browser to inspect registered versions, aliases, and promotion gates.

---

## 2. Getting the Raw Dataset & Pinning Hashes

FinShield uses the **IBM AML-Data `HI-Small`** synthetic dataset.

### 2.1 Download the Dataset

1. Download **IBM Transactions for Anti Money Laundering (AML)** from Kaggle:
   - Source: Kaggle (`ealtman2019/ibm-transactions-for-anti-money-laundering-aml`)
   - Note: This is a **synthetic** dataset; do not claim real-world bank accuracy.
2. Place the following three files inside `data/raw/hi_small/` (**git-ignored** — never commit raw CSVs):
   - `data/raw/hi_small/HI-Small_Trans.csv`
   - `data/raw/hi_small/HI-Small_accounts.csv`
   - `data/raw/hi_small/HI-Small_Patterns.txt`

Create the directory first:

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force -Path "data\raw\hi_small"
```

**macOS / Linux (bash):**
```bash
mkdir -p data/raw/hi_small
```

### 2.2 Compute SHA-256 Hashes

**Windows (PowerShell):**
```powershell
Get-FileHash data\raw\hi_small\HI-Small_Trans.csv, data\raw\hi_small\HI-Small_accounts.csv, data\raw\hi_small\HI-Small_Patterns.txt -Algorithm SHA256 | Format-Table -AutoSize
```

**macOS / Linux (bash):**
```bash
sha256sum data/raw/hi_small/HI-Small_Trans.csv \
          data/raw/hi_small/HI-Small_accounts.csv \
          data/raw/hi_small/HI-Small_Patterns.txt
```

### 2.3 Record Provenance in `configs/dataset_pin.yaml`

Paste the computed hashes into `configs/dataset_pin.yaml` using this structure:

```yaml
dataset_name: "IBM AML-Data HI-Small"
source: "https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml"
synthetic_data: true
raw_dir: "data/raw/hi_small"

files:
  transactions:
    path: "data/raw/hi_small/HI-Small_Trans.csv"
    sha256: "<PASTE_SHA256_HERE>"
  accounts:
    path: "data/raw/hi_small/HI-Small_accounts.csv"
    sha256: "<PASTE_SHA256_HERE>"
  patterns:
    path: "data/raw/hi_small/HI-Small_Patterns.txt"
    sha256: "<PASTE_SHA256_HERE>"
```

---

## 3. Generating Dev Keys (Git-Ignored)

> [!CAUTION]
> **Security Invariant (PRD Section 8.4–8.5 & 8.11):**
> - **Never commit private keys or the HMAC key to Git.**
> - Store dev keys **outside the repository** (e.g., `~/.finshield_dev_keys/`) so the central server runtime never accidentally loads the bank-only HMAC key.
> - In production, replace the shared prototype HMAC key with non-shared tokenisation (OPRF/PSI or an isolated HSM/TEE service).

### 3.1 What Keys Are Needed

| Key Artifact | Count | Purpose | Who Holds It |
|---|---|---|---|
| Ed25519 signing keypairs | 4 (`bank_A`–`bank_D`) | Sign bank-originated envelopes (`M2`, `M3`, `M4`) | Private key: respective bank only; Public keys: server registry |
| Server TLS dev certificate | 1 (`server.crt` / `server.key`) | Authenticate server endpoint for `M1` & `M6` | Private key: server only; Public cert: banks |
| Bank-only HMAC-SHA-256 key | 1 (`hmac_v1.key`) | Domain-separated tokenisation (`acct\|...`, `entity\|...`, `key_version=v1`, `token_period_id=2022-09-P1`) | **Banks only — NEVER mounted to server runtime** |

### 3.2 One-Time Generation Script

Run this locally to generate all dev keys into `~/.finshield_dev_keys/` (outside the repo):

```python
# Run with: python - <<'EOF'  (macOS/Linux) or save to a temp file and run on Windows
import datetime
import ipaddress
import json
import os
import secrets
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.x509.oid import NameOID

out_dir = Path.home() / ".finshield_dev_keys"
banks_dir = out_dir / "banks"
server_dir = out_dir / "server"
pubkeys_dir = server_dir / "bank_pubkeys"
for d in (banks_dir, server_dir, pubkeys_dir):
    d.mkdir(parents=True, exist_ok=True)

# 1. Four per-bank Ed25519 signing keypairs
for bank_id in ("bank_A", "bank_B", "bank_C", "bank_D"):
    priv = ed25519.Ed25519PrivateKey.generate()
    pub = priv.public_key()
    bank_dir = banks_dir / bank_id
    bank_dir.mkdir(exist_ok=True)
    (bank_dir / "signing_private.pem").write_bytes(
        priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    pub_bytes = pub.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    (bank_dir / "signing_public.pem").write_bytes(pub_bytes)
    (pubkeys_dir / f"{bank_id}.pem").write_bytes(pub_bytes)

# 2. Server self-signed TLS dev cert (localhost)
tls_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (
    x509.CertificateBuilder()
    .subject_name(subject)
    .issuer_name(issuer)
    .public_key(tls_key.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(now)
    .not_valid_after(now + datetime.timedelta(days=365))
    .add_extension(
        x509.SubjectAlternativeName(
            [x509.DNSName("localhost"), x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        ),
        critical=False,
    )
    .sign(tls_key, hashes.SHA256())
)
(server_dir / "server.key").write_bytes(
    tls_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
)
(server_dir / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))

# 3. Bank-only shared HMAC-SHA-256 key (NEVER copy to server_dir)
hmac_meta = {
    "key_version": "v1",
    "token_period_id": "2022-09-P1",
    "hmac_key_hex": secrets.token_hex(32),
}
(banks_dir / "hmac_v1.json").write_text(json.dumps(hmac_meta, indent=2))

print(f"Generated dev keys under: {out_dir}")
print(f"Server dir contains only TLS key/cert + bank public keys: {server_dir}")
print(f"Bank-only HMAC key stored at: {banks_dir / 'hmac_v1.json'}")
```

---

## 4. Recommended `.gitignore` Entries

Before your first `git commit`, ensure these paths are ignored:

```gitignore
.venv/
.env
__pycache__/
*.pyc
data/raw/
artifacts/data/
artifacts/models/
artifacts/experiments/
artifacts/audit/
!artifacts/mock/
*.pem
*.key
hmac_*.json
```

---

## 5. Quick Sanity Check Before Day 1

Run this quick check to confirm all frozen schemas and mock artifacts validate cleanly:

```bash
python -c "
import json, pathlib
from shared.schemas.artifacts import (
    OverviewArtifact,
    FederatedTrainingArtifact,
    PrivacyArtifact,
    CrossBankArtifact,
    InvestigationArtifact,
    TypologyDemoArtifact,
)
from shared.schemas.messages import M5BehaviourSketch

mapping = {
    'overview.json': OverviewArtifact,
    'federated_training.json': FederatedTrainingArtifact,
    'privacy.json': PrivacyArtifact,
    'cross_bank.json': CrossBankArtifact,
    'investigation.json': InvestigationArtifact,
    'typology_demo.json': TypologyDemoArtifact,
}
for fname, model in mapping.items():
    data = json.loads(pathlib.Path('artifacts/mock', fname).read_text())
    model.model_validate(data)
    print(f'OK: artifacts/mock/{fname}')

try:
    M5BehaviourSketch()
    raise AssertionError('M5 should be disabled!')
except ValueError:
    print('OK: M5BehaviourSketch correctly rejected as disabled')
"
```
