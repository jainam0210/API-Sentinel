# API Sentinel evaluation harness

Run from the repository root with Python 3.12. Install the locked Python
dependencies with `uv sync` and the verified diff binary with
`scripts/install_oasdiff.sh`. The Makefile adds `.venv/bin` and `.bin` to
`PATH`. For direct commands, use the virtual environment and put the diff binary
on `PATH`.

```sh
make bench-smoke
PATH="$PWD/.bin:$PATH" uv run python bench/run_bench.py --suite diff --seeds 5
uv run python bench/run_bench.py --suite discovery --seeds 5 --manual-command /absolute/path/to/adapter
```

## Final runs

`scripts/bench_final.sh` produces the published evidence. Commit everything first, close heavy
programs, then run it once from the repository root:

```sh
scripts/bench_final.sh
```

It writes `bench/results/raw/final-<UTC timestamp>/` and runs these steps in order:

| Step | Scope |
| --- | --- |
| Dev set | Discovery with all six approaches, minimization, stateful, regression and diff. Seeds 1–5, default budget |
| Performance and memory | The perf suite with seeds 1–3, and three trials of the slow test `test_demo_worker_rss` |
| Held-out library set | Discovery, minimization, stateful, regression and diff. Seeds 1–5, default budget |
| Petstore | One positive, negative and boundary smoke of at most 500 requests against the container on 127.0.0.1 |

Held-out discovery has five approaches, because the manual baseline tests only the bookstore. The
perf suite is not repeated there: it measures the tool on `GET /health`, not the API.

Before the first step, the script prints the git SHA and the five busiest processes. It stops if
the worktree has changed or untracked files, if a process uses more than 50% of one core, if a
tool or the Petstore image is missing. It
ignores `API_SENTINEL_*` and `BENCH_*` variables from the shell. Each suite starts and stops its
own demo app, and the script starts and removes the Petstore container.

The held-out set runs once, because results from a second look could be tuned to it. The script
exits 2 and names what it found if any of these exists:

- `results/raw/final-*/held-out`, the unpacked results
- `results/raw/final-*.tar.zst`, the committed evidence archive, which every clone has
- `results/release/final-*.tar.zst`, the full archive of the release

They are checked for existence only. `scripts/bench_final.sh --check` applies this rule and stops
before anything is started or sent.

A second run needs `--allow-second-held-out "<reason>"` with a reason that is not empty. The script
prints a warning and records the reason, time, commit and earlier evidence in
`second-held-out.json` before the first step, and again in `index.json` as `second_held_out`. Each
held-out `summary.json` has the reason too. Publish the reason with any figure from such a run. The
rule belongs to this script: `run_bench.py --dataset held-out` does not check it.

A failed step does not stop the dev steps after it. The held-out set and Petstore are then
skipped, so that the single held-out run is not spent on a broken setup. The script exits nonzero
if any step failed. `logs/` has one log per step, `steps.tsv` the exit codes, and `index.json`,
written last, the size and sha256 of every other file.

`BENCH_FINAL_DRY_RUN=1 scripts/bench_final.sh` checks the plumbing on the dev set with one seed
and small budgets. The one-run rule does not block it. It accepts a dirty worktree, and its results are never publishable. Delete its
`final-dry-run-*` directory afterwards.

### Publishable results

`--publish` marks a suite's `summary.json` with `publishable: true`. The harness refuses it when
the worktree has changed or untracked files, and withdraws it when the commit or worktree changes
during the run or a trial fails. Quote a figure only if `publishable` is true and `env.json` shows
`tracked_worktree_dirty: false`. Runs from before Step 7 do not qualify. They are in
[results/archive/pre-step7](results/archive/pre-step7/README.md).

## Single suites

The suite names are `discovery`, `minimization`, `stateful`, `regression`,
`diff`, `perf`, and `all`. `--seeds N` runs seeds 1 through N. The default is
five seeds and a 2,000-request ceiling per approach. All live traffic goes to
fresh demo apps on random IPv4 loopback ports. In
discovery, the fixture uses the bookstore credential appropriate to each route.
The seven configured checks cover server errors, response contract conformance
and positive and negative input acceptance. The harness uses the library
dataset only when explicitly selected with `--dataset held-out` for Step 7.
Petstore is available separately through `make petstore`. The local OpenAPI
document is at `http://127.0.0.1:8083/api/v3/openapi.json`.

The smoke uses one dev seed, a 48-request ceiling, two spec pairs and at most
one fresh replay. It records the manual control as unavailable when the
separate-session adapter is absent. A full six-way discovery comparison
requires that adapter. Use `--suite discovery --seeds 1 --automated-only` for
a dev-only diagnostic at the default 2,000-request ceiling. Each trial enforces
the request ceiling in the CLI and at the fixture.
A phase can finish before it consumes the ceiling. Request counts include actual
demo traffic from generation, shrinking and replay within that phase. Explicit
post-run replays have their own scoped budgets. A run that reaches the time limit
instead is an error, because machine speed would then set its request count.

## Recall and requests

The request budget is a ceiling, not the number sent. Approaches stop at different counts, so
recall "at 2,000 requests" would be wrong. Each suite with seeded defects writes `recall.md`,
which shows every recall figure beside the requests used, and again at a common request count:

- The common count is the smallest number of requests that any completed approach sent in that
  seed. `trials.jsonl` has it as `common_requests`.
- `recall_at_common_requests` counts the defects whose first detection came at or before that
  request. `detections.jsonl` holds those positions, so the figure can be recomputed.

In dev discovery the manual baseline sets the common count. It sends about 75 requests, so the
figure compares the approaches early in their runs. The held-out set has no manual baseline, so
its common count is much higher and must not be compared with the dev one. The score cuts each
finished run at the common count. A run configured with that budget could choose other inputs.

## Measurements

| Suite | Method |
| --- | --- |
| Discovery | Manual baseline, schema-valid Schemathesis draws with shrinking disabled, property-based, boundary/negative, stateful, and all phases. Random draws go to the CLI as explicit cases with the same configured checks. The denominator includes all defects active on the defective variant, including stateful and latency defects. |
| Minimization | Target the create operation and measure original and minimized JSON bytes, nodes and string length, then replay a minimized example on a fresh fixture and require the same check and marker. The elapsed interval between the original and minimized response is available when the CLI corpus contains both request IDs. |
| Stateful | Compare independent endpoint generation with automatic state machines. Count observed sequences, adjacent operations, links from the CLI report, and the deterministic reproduction rate for marked stateful findings. Seconds per request includes generation, checks and transport. |
| Regression | Compare the same labelled requests on the correct fixture and on the defective and latency-injected variants. Score regressions by operation and retain the individual CLI signals. Use distinct requests on an instrumented health route to compare CLI normalization with a literal response-body control on a volatile UUID field. |
| Diff | Score the breaking decision for each labelled pair with oasdiff plus the Sentinel mapping. Report direction where the dataset supplies a direction-sensitive label and list ambiguity with each original label. |
| Perf | Time positive case generation and run the bounded performance phase at concurrency 1, 4 and 16. Compare the same serialized GET targets at concurrency 1 against a raw httpx loop using fresh connections, then repeat with SQLite persistence and export the saved report. RSS is sampled for the CLI process. |

The public CLI supplies final minimization and reproducibility statuses.
Phase-isolated shrink time and attempt counts remain unavailable and appear as
null in the raw records. The CLI timings include interpreter, renderer, and
process startup where labelled. The public CLI interface does not expose supervised-worker
RSS. The slow test `test_demo_worker_rss` measures it over at least 2,000 cases, and
the final runs repeat it three times. The
stateful suite measures the ordinary link-driven phase. The confirmed CRUD
lifecycle is a separate option, covered against the bookstore by
`tests/e2e/test_bookstore_flow.py::test_cli_confirmed_lifecycle` and not part of
these figures.

## Dev results are tuned, and what a rerun reproduces

The engine was changed in response to dev results (D-log-36, D-log-44 and
D-log-47), so every dev figure is **dev-tuned**. It is not an estimate for an
unseen API. The held-out set ran once, in the final run. See
[docs/BENCHMARK_RESULTS.md](../docs/BENCHMARK_RESULTS.md).

Two five-seed runs of one source tree on the same machine, without the manual
baseline (25 trials each), were compared on 2026-12-23:

| Metric | Reproduced |
| --- | --- |
| Defects detected, per approach and seed | yes, all 25 |
| Request number of each first detection | yes |
| Requests sent, recall, false-positive and pending candidate counts | yes |
| `seconds_to_*`, `command_seconds`, `total_seconds`, `pre_request_seconds` | no, timing varies |

`run_id` and clock readings differ by design. The manual baseline was not part
of this comparison. Their raw output is not committed (D-log-52), so these two
runs cannot be checked from the repository.

## What gets committed

Git ignores every run directory under `bench/results/raw/` (D-log-52). A published run commits
one compressed file directly in that folder. It holds `index.json`, the logs, and each suite's
`env.json`, results JSONL, `summary.json` and `recall.md`, without the per-request traces in
`seed-*/`. The full directory is packed separately and attached to the release, and its sha256 is
recorded here.

Both archives are built from a copy in which the home directory is replaced with `~`. The run
directory itself is never changed.

```sh
run=final-<UTC timestamp>
tmp=$(mktemp -d)
cp -a "bench/results/raw/$run" "$tmp/"
grep -rlZF "$HOME" "$tmp/$run" | xargs -0 sed -i "s|$HOME|~|g"
(cd "$tmp/$run" && find . -type f ! -name 'fp_labels_*' ! -name spot_check.md \
  ! -name scrubbed.sha256 -print0 | sort -z | xargs -0 sha256sum > scrubbed.sha256)
mkdir -p bench/results/release
tar --zstd -cf "bench/results/raw/$run.evidence.tar.zst" -C "$tmp" \
  --exclude='seed-*' --exclude='run.corpus.json' "$run"
tar --zstd -cf "bench/results/release/$run.tar.zst" -C "$tmp" \
  --exclude='fp_labels_*' --exclude=spot_check.md "$run"
sha256sum "bench/results/release/$run.tar.zst"
```

`index.json` holds the sha256 of the original files, so files that contained a path no longer match
it. To check an unpacked archive, run `sha256sum --ignore-missing -c scrubbed.sha256` in its run
folder. Git ignores `bench/results/release/`. The false-positive labels and `spot_check.md` were
written after the run, so they are only in the committed file.

| Release asset | Bytes | sha256 |
| --- | --- | --- |
| `final-20261225T130509Z.tar.zst` | 7,519,548 | `74a94924b870fc372905ace0fa115a122a7885e1bd41514b9c483a8437fe3788` |

Paths were scrubbed in this asset. It holds `index.json`, the 1,530 files it lists and
`scrubbed.sha256`. It is not uploaded yet. That happens with the release in Step 10.

## Output and hand labels

Each execution writes `bench/results/raw/<suite>-<UTC timestamp>/`. Use
`--output-root` to write elsewhere. Each directory holds `env.json`,
`commands.jsonl`, `trials.jsonl`, `summary.json`, `recall.md` where defects are seeded, and raw CLI JSON reports
and fixture request JSONL by seed and approach. Environment metadata includes
CPU, RAM, operating system, Python and installed packages, git SHA and tracked
worktree status. The suite directory belongs to one dataset.

The harness joins against `X-Demo-Defect` on the exported representative
failure's response. For a group that qualifies, earlier failures carrying the
same marker can establish the first observation. When available, the response
ordinal and fixture response timestamp provide the request count and elapsed
time from trial start. A discovery trial starts after its loopback fixture is
ready and before case generation, CLI setup, or adapter launch. First detection
uses the matching response time, and `total_seconds` ends when the test command
returns. `pre_request_seconds` measures the interval to the first request,
including random case generation or manual adapter setup. The clock is
monotonic. Fixture startup, shutdown, and harness scoring are outside the
timed interval. Missing observations remain null. Request traces are written
for completed and failed commands. A discovery command with a failed approach
still attempts the remaining approaches and exits nonzero with an incomplete summary.

Unmarked groups and unrecognized markers appear in
`false_positive_candidates.jsonl` with a blank label for hand review. Copy the
candidate rows from a new run to a separate JSONL file. Use the recorded
`run_id` and `group_id` and set `label` to `false_positive` or
`spec_ambiguity`. Keep pending labels null or omit those rows.

```sh
uv run python bench/run_bench.py --review-run bench/results/raw/<run-directory> --labels /path/to/labels.jsonl
```

Review writes `reviewed_candidates.jsonl`, `reviewed_trials.jsonl`, and
`reviewed_summary.json` alongside the raw files. They record reviewed false
positives, reviewed spec ambiguities, and pending candidates separately.
Summary entries report the sample mean, sample
standard deviation and number of seed values for each metric. A single seed
reports zero dispersion. A per-defect time uses the seeds in which it was
observed.

## Manual baseline adapter

In Step 3M, run the six-way dev discovery from the merged checkout. The pytest
adapter defaults to `bench/manual_baseline/` and accepts an explicit directory
or test file through `--baseline-path`.

```sh
uv run python bench/run_bench.py --suite discovery --seeds 5 \
  --baseline-path bench/manual_baseline/
```

An absolute path selects the enclosing pytest project in a separate checkout.
For example, use
`--baseline-path /path/to/as3-e-manual-baseline/bench/manual_baseline/test_bookstore.py`.
The adapter runs `uv run pytest -c ./pyproject.toml --confcutdir=./bench/manual_baseline ./bench/manual_baseline/test_bookstore.py`
from that project with a reporting plugin and the harness's installed
environment. Discovery supplies the loopback fixture URL and demo credentials.
Configure the variable names before invocation when using a different baseline.

| Name override | Default name passed to pytest |
| --- | --- |
| `BENCH_BASELINE_BASE_URL_ENV` | `BOOKSTORE_BASE_URL` |
| `BENCH_BASELINE_API_KEY_ENV` | `BOOKSTORE_API_KEY` |
| `BENCH_BASELINE_BEARER_TOKEN_ENV` | `BOOKSTORE_BEARER_TOKEN` |

Each failed test call forms a group. Its last completed fixture response is the
representative, selected by elapsed time. A failure with zero responses becomes
a candidate. A pytest setup or teardown error invalidates the baseline trial.
A missing or invalid baseline records the manual trial as an error, runs the
automated approaches, and exits nonzero with an incomplete summary.
The request trace and pytest outcomes remain available for reviewing tests
that make several requests before an assertion.

Use `--manual-command` for an external executable that implements the JSON
adapter protocol. The baseline author works from the correct OpenAPI spec and
its public README. The executable receives `BENCH_BASE_URL`, `BENCH_SPEC`,
`BENCH_DATASET`, `BENCH_SEED`, `BENCH_REQUEST_BUDGET` and `BENCH_RESULT`.
It may use the demo-only credential variables `BENCH_DEMO_KEY` and
`BENCH_DEMO_BEARER` when applicable. It sends requests only to the supplied
origin and writes the benchmark JSON to `BENCH_RESULT`. Exit 0 means the test
program completed. Exit 1 may represent completed tests that found API
failures. Both require a complete JSON record.

Use the canonical `groups`, `failures` and `cases` lists in the record.
Every group supplies `id`, `fingerprint` and its
`representative_failure_id`. Every failure supplies `id`, `group_id`,
`original_case_id`, `operation_id`, `classification`, `check_name` and
`explanation`. `minimized_case_id` is optional. Every case supplies its
`id` and the response status and headers. Preserve all response headers as
opaque observations so the benchmark can perform the join. The adapter can
emit empty lists when its tests pass.

## Acceptance evidence in this lane

| Requirements | Automated evidence |
| --- | --- |
| SPEC §§7–8, held-out contract and every defect witness | `tests/demo/test_library.py` |
| SPEC §8, absolute budget, representative joins, seed summaries, schema-valid generation | `tests/demo/test_benchmark_harness.py` |
| R-28 and R-31, recall at a common request count, publishable results, the final script's order, refusals and index | `tests/demo/test_bench_final.py` |
| R-36, the one-run rule for the held-out set and its recorded override | `tests/demo/test_bench_final.py` |
| SPEC §8, raw evidence and all six scenario drivers | `make bench-smoke` |
| SPEC §§7–8, complete dev spec-pair corpus and importer-compatible YAML | `tests/demo/test_spec_pairs.py` and `bench/run_bench.py --suite diff --seeds 1` |
| SPEC §7, local service startup and Petstore digest | `make demo-library PORT=8082` and `make petstore`, then fetch the local OpenAPI documents |
