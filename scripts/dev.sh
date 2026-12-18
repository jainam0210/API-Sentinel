#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/uvicorn api_sentinel.server.app:app --host 127.0.0.1 --port 8765 &
api=$!
trap 'kill "$api" 2>/dev/null || true' EXIT
pnpm -C web dev --strictPort
