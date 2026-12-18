#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
.venv/bin/python -c 'import json; from api_sentinel.server.app import app; print(json.dumps(app.openapi()))' > "$temp/openapi.json"
pnpm -C web exec openapi-typescript "$temp/openapi.json" -o "${1:-src/api/schema.d.ts}"
