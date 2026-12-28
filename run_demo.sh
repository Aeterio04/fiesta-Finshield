#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -f "frontend/dist/index.html" ]; then
  echo "Building frontend bundle..."
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
fi

export FINSHIELD_API_MODE=demo
export FINSHIELD_API_HOST=127.0.0.1
export FINSHIELD_API_PORT="${FINSHIELD_API_PORT:-8000}"

echo "Starting FinShield demo at http://${FINSHIELD_API_HOST}:${FINSHIELD_API_PORT}"
exec python3 -m uvicorn backend.api.main:app --host "$FINSHIELD_API_HOST" --port "$FINSHIELD_API_PORT"
