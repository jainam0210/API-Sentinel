#!/usr/bin/env bash
# Runs the final benchmarks once from a clean commit. bench/README.md explains the output.
# BENCH_FINAL_DRY_RUN=1 proves the plumbing: dev set only, one seed, tiny budgets.
set -euo pipefail
cd "$(dirname "$0")/.."

dry_run=${BENCH_FINAL_DRY_RUN:-0}
if [[ $dry_run != 0 && $dry_run != 1 ]]; then
  echo 'BENCH_FINAL_DRY_RUN must be 0 or 1' >&2
  exit 2
fi
# Settings left in the shell must not reach a published run. Only names are read here.
for name in ${!API_SENTINEL_@} ${!BENCH_@}; do unset "$name"; done
export PATH="$PWD/.venv/bin:$PWD/.bin:$PATH"

raw=bench/results/raw
started=$(date -u +%Y%m%dT%H%M%SZ)
compose=(docker compose -p sentinel-bench-final --profile demo)
tools=(python api-sentinel pytest uv oasdiff)
if ((dry_run)); then
  out=$raw/final-dry-run-$started
  seeds=1 repeats=1 mode=(--budget 150) memory=(API_SENTINEL_RSS_REQUESTS=150) dry=(--dry-run)
else
  out=$raw/final-$started
  seeds=5 repeats=3 mode=(--publish) memory=() dry=()
  tools+=(docker curl)
fi

scratch=$(mktemp -d)
petstore_up=0
stop_petstore() {
  ((petstore_up)) || return 0
  "${compose[@]}" down && petstore_up=0
}
cleanup() {
  stop_petstore >&2 || echo 'Petstore did not stop. Run: docker compose -p sentinel-bench-final down' >&2
  rm -rf "$scratch"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

preflight() {
  local tool
  for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null || { echo "Missing tool: $tool"; return 1; }
  done
  python -m bench.final_run tree "${dry[@]}" || return 1
  if ((!dry_run)); then
    # The held-out set runs once. A second look at it would no longer be held out.
    if compgen -G "$raw/final-*/held-out" >/dev/null; then
      echo "Held-out results already exist under $raw/final-*/held-out. Refusing a second run."
      return 1
    fi
    # Fetch now, so that a missing image cannot fail the last step.
    "${compose[@]}" pull --quiet petstore || return 1
  fi
  python -m bench.final_run cpu
}
sha=$(git rev-parse HEAD)
preflight 2>&1 | tee "$scratch/preflight.log"

mkdir -p "$out/logs"
cp "$scratch/preflight.log" "$out/logs/preflight.log"
echo "output: $out"

failed=0
step() {
  local name=$1 code=0
  shift
  echo "$(date -u +%H:%M:%S) $name"
  "$@" >"$out/logs/$name.log" 2>&1 || code=$?
  printf '%s\t%s\n' "$name" "$code" >>"$out/steps.tsv"
  if ((code)); then
    failed=1
    echo "  FAILED with exit $code. See $out/logs/$name.log"
  fi
}
bench() {
  local dataset=$1 suite=$2 count=$3
  shift 3
  step "$dataset-$suite" python bench/run_bench.py --dataset "$dataset" --suite "$suite" \
    --seeds "$count" --output-root "$out/$dataset" "${mode[@]}" "$@"
}
# step() calls this in a condition, where set -e does not apply. Each command returns itself.
petstore() {
  local dir=$out/petstore port url code=0
  mkdir -p "$dir" || return
  port=$(python -c 'import socket; s = socket.create_server(("127.0.0.1", 0)); print(s.getsockname()[1])') || return
  url=http://127.0.0.1:$port/api/v3
  petstore_up=1
  PETSTORE_PORT=$port "${compose[@]}" up -d petstore || return
  curl --noproxy '*' -fsS --max-time 5 --retry 60 --retry-delay 1 --retry-all-errors \
    "$url/openapi.json" -o "$dir/openapi.json" || return
  API_SENTINEL_DB="$scratch/petstore.db" api-sentinel test "$dir/openapi.json" --base-url "$url" \
    --config bench/configs/petstore-smoke.toml --format json,md --report-dir "$dir" || code=$?
  stop_petstore || return
  # Exit 1 means that the run completed and found contract failures.
  ((code <= 1)) || return "$code"
}

for suite in discovery minimization stateful regression diff; do
  bench dev "$suite" "$seeds"
done
bench dev perf "$repeats"
mkdir -p "$out/memory"
for ((trial = 1; trial <= repeats; trial++)); do
  step "memory-$trial" env "API_SENTINEL_RAW_OUTPUT=$out/memory/trial-$trial.json" "${memory[@]}" \
    pytest -q -m slow tests/e2e/test_bookstore_flow.py::test_demo_worker_rss
done

if ((dry_run)); then
  echo 'Dry run: held-out set and Petstore skipped'
elif ((failed)); then
  # The one held-out run must not be spent on a setup that is already known to be broken.
  echo 'A dev step failed: held-out set and Petstore skipped'
else
  # The manual baseline tests the bookstore only. The performance suite measures the tool, not the API.
  bench held-out discovery "$seeds" --automated-only
  for suite in minimization stateful regression diff; do
    bench held-out "$suite" "$seeds"
  done
  step petstore petstore
fi

python -m bench.final_run index "$out" --git-sha "$sha" "${dry[@]}" || failed=1
exit "$failed"
