#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f bench/run_bench.py ]]; then
  echo "Step 1 only exercises contract serialization. The evaluation harness is pending." >&2
  .venv/bin/python -m timeit -n 100 -r 1 -s 'from tests.fixtures.mock_data import report; from api_sentinel.contracts.results import Report' 'Report.model_validate_json(report.model_dump_json())'
  exit
fi
timeout 180 .venv/bin/python bench/run_bench.py --suite discovery --seeds 1 --budget 10
