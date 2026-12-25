#!/usr/bin/env bash
# Runs the final benchmarks once from a clean commit. bench/README.md explains the output.
# BENCH_FINAL_DRY_RUN=1 proves the plumbing: dev set only, one seed, tiny budgets.
set -euo pipefail
cd "$(dirname "$0")/.."

usage='Usage: scripts/bench_final.sh [--check] [--allow-second-held-out "<reason>"]
  --check                   apply the one-run rule for the held-out set, then stop. Sends nothing
  --allow-second-held-out   run although held-out results exist. The reason is published with them'
check=0 second=0 reason=
while (($#)); do
  case $1 in
    --check) check=1 ;;
    --allow-second-held-out)
      second=1 reason=${2:-}
      if [[ -z ${reason//[[:space:]]/} || $reason == --* ]]; then
        echo '--allow-second-held-out needs a reason that is not empty' >&2
        exit 2
      fi
      shift
      ;;
    -h | --help)
      echo "$usage"
      exit 0
      ;;
    *)
      echo "$usage" >&2
      exit 2
      ;;
  esac
  shift
done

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

# The held-out set runs once. A second look at it would no longer be held out. The unpacked folder,
# the committed evidence archive and the full archive of the release each prove an earlier run.
# They are checked for existence only.
earlier=()
mapfile -t earlier < <(
  # compgen fails without a match, which must not end the list early.
  for pattern in "$raw/final-*/held-out" "$raw/final-*.tar.zst" "bench/results/release/final-*.tar.zst"; do
    compgen -G "$pattern" || true
  done
)
held_out_guard() {
  if ((dry_run)); then
    echo 'Held-out guard: not needed, a dry run uses the dev set only'
  elif ((second)); then
    echo '**********************************************************************'
    echo 'WARNING: SECOND HELD-OUT RUN ALLOWED. The set is no longer unseen.'
    echo "Reason: $reason"
    echo "Earlier evidence: ${earlier[*]:-none found here}"
    echo 'The reason, time and commit are recorded with the results. Publish them together.'
    echo '**********************************************************************'
  elif ((${#earlier[@]})); then
    echo 'Held-out results already exist:'
    printf '  %s\n' "${earlier[@]}"
    echo 'The held-out set runs once, because results from a second look could be tuned to it.'
    echo 'Refusing a second run. To run it anyway: --allow-second-held-out "<reason>"'
    return 2
  else
    echo 'Held-out guard: no earlier results found'
  fi
}
if ((second && dry_run)); then
  echo '--allow-second-held-out does not apply to a dry run, which skips the held-out set' >&2
  exit 2
fi
if ((check)); then
  held_out_guard
  exit
fi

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
  held_out_guard || return
  for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null || { echo "Missing tool: $tool"; return 1; }
  done
  python -m bench.final_run tree "${dry[@]}" || return 1
  if ((!dry_run)); then
    # Fetch now, so that a missing image cannot fail the last step.
    "${compose[@]}" pull --quiet petstore || return 1
  fi
  python -m bench.final_run cpu
}
sha=$(git rev-parse HEAD)
preflight 2>&1 | tee "$scratch/preflight.log"

mkdir -p "$out/logs"
cp "$scratch/preflight.log" "$out/logs/preflight.log"
if ((second)); then
  # Written before the first request, so that a run cut short has it too.
  python -m bench.final_run second-held-out "$out" --reason "$reason" --git-sha "$sha" "${earlier[@]}"
  held_out=(--second-held-out-reason "$reason")
else
  held_out=()
fi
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
  bench held-out discovery "$seeds" --automated-only "${held_out[@]}"
  for suite in minimization stateful regression diff; do
    bench held-out "$suite" "$seeds" "${held_out[@]}"
  done
  step petstore petstore
fi

python -m bench.final_run index "$out" --git-sha "$sha" "${dry[@]}" || failed=1
exit "$failed"
