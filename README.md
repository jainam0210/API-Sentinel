# API Sentinel

API Sentinel tests a running HTTP API against its OpenAPI specification. It generates valid, invalid,
boundary and multi-step requests, checks every response, and turns the failures into a short list of
grouped, classified and replayable findings. It also compares runs to find regressions, and compares two
specifications to find breaking changes. It runs on your own machine or in CI, without a paid service
or an AI model.

![A run from importing a specification to replaying a failure](docs/media/demo.gif)

## Key features

- **Six strategies.** Specification examples, valid, invalid and boundary input, linked sequences, and a
  controlled latency measurement.
- **Findings you can act on.** Failures are grouped by cause, classified by fixed rules, reduced to a
  smaller request where possible, and exported as cURL, pytest or JSON.
- **Regression checks.** Two runs are compared request by request. Values that change on every call, such as
  IDs and timestamps, are recognised.
- **Breaking-change checks.** Two versions of a specification are compared, with an explanation of who is
  affected.
- **Careful with your data.** Explicit authorization, rate limits, read-only production targets, masked
  credentials, and deletes only for data the run can prove it created.
- **Command line and dashboard.** Both use the same engine. Runs can be stored in SQLite and followed live.

## Install

You need Linux on amd64, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and pnpm 12. From a clone
of this repository:

```sh
uv sync
pnpm -C web install
scripts/install_oasdiff.sh
```

The last command downloads a pinned version of oasdiff and verifies its checksum. Only the `diff`
features need it.

## Quick start

Start the dashboard and two copies of the demo bookstore, each in its own terminal:

```sh
make dev                                   # dashboard http://127.0.0.1:5173, API http://127.0.0.1:8765
DEMO_VARIANT=defective make demo PORT=8081 # demo bookstore with seeded defects (second terminal)
DEMO_VARIANT=correct   make demo PORT=8082 # correct bookstore (third terminal)
```

Then test the defective copy in a fourth terminal:

```sh
export BOOK_KEY=bookstore-demo-key BOOK_BEARER="Bearer bookstore-demo-bearer"
uv run api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 --config examples/demo.toml --max-examples 20 --save
```

It exits with 1, because it finds defects. The run then appears in the dashboard under **Test Runs**, in the
project `CLI runs`.

To use the dashboard with the demo instead, import `demo/specs/v1.yaml` under **Projects** and add
`http://127.0.0.1:8081` as a target. The server reads `BOOK_KEY` and `BOOK_BEARER` from its own environment, so
export them before `make dev`.

## CLI

Commands below run as `api-sentinel …` inside the virtual environment
(`source .venv/bin/activate`), or as `uv run api-sentinel …`. Add `--help` to any command
for its options and an example of each.

| Exit code | Meaning |
|---|---|
| 0 | No finding matched the `--fail-on` policies |
| 1 | Policy failures found |
| 2 | Usage or configuration error, including missing credentials |
| 3 | The target was unreachable or stopped answering, an operation never answered or had every request throttled, or a performance threshold could not be evaluated |
| 4 | Internal error |

### Try it on the demo bookstore

Start both demos first (see [Quick start](#quick-start)), then run these from the repository root. The
demo's API key and bearer token are public values that only the demo accepts.

<!-- readme-test: the commands below are run by tests/e2e/test_readme.py -->

```sh
source .venv/bin/activate
export BOOK_KEY=bookstore-demo-key
export BOOK_BEARER="Bearer bookstore-demo-bearer"

# check and inspect a spec
api-sentinel validate demo/specs/v1.yaml
api-sentinel inspect demo/specs/v1.yaml --json

# a baseline from the correct demo (exit 0)
api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8082 \
  --config examples/demo.toml --seed 42 --max-examples 20 \
  --strategies positive,negative,boundary,stateful \
  --report-dir reports/baseline --save

# the defective demo, saved for the dashboard (exit 1: it finds defects)
api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --config examples/demo.toml --seed 42 --max-examples 20 \
  --strategies positive,negative,boundary,stateful \
  --report-dir reports/defective --format json,html,junit --save

# breaking changes between two spec versions (exit 1: there are some)
api-sentinel diff demo/specs/v1.yaml demo/specs/v2.yaml --fail-on breaking

# read the IDs of those runs, one failure and one stateful sequence from the reports
BASELINE_ID=$(python -c 'import json; print(json.load(open("reports/baseline/run.json"))["run"]["id"])')
RUN_ID=$(python -c 'import json; print(json.load(open("reports/defective/run.json"))["run"]["id"])')
FAILURE_ID=$(python -c 'import json; print(next(f["id"] for f in json.load(open("reports/defective/run.json"))["failures"] if f["category"] == "unexpected_server_error"))')
SEQUENCE_ID=$(python -c 'import json; print(next(c["sequence_id"] for c in json.load(open("reports/defective/run.corpus.json"))["cases"] if c["sequence_id"]))')

# export one failure and replay it (exit 1: it still happens)
api-sentinel report "$RUN_ID" --failure-id "$FAILURE_ID" --format json > reports/failure.json
api-sentinel replay reports/failure.json --config examples/demo.toml

# replay one stateful sequence with fresh IDs and cleanup (exit 1 if a check fails)
api-sentinel replay-sequence "$RUN_ID" "$SEQUENCE_ID"

# regression between the two runs, from the report files or from the database
api-sentinel compare reports/baseline/run.json reports/defective/run.json
api-sentinel compare --stored "$BASELINE_ID" "$RUN_ID"

# export a saved run
api-sentinel report "$RUN_ID" --format html > reports/report.html

# controlled latency measurement (not a load test)
api-sentinel perf demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --config examples/demo.toml --duration 30 --concurrency 4 --rps 50

# apply retention settings to stored runs
api-sentinel gc

# local API and dashboard on http://127.0.0.1:8765 (runs until you stop it)
api-sentinel serve
```

### Credentials

`--auth` takes credentials by reference, never the secret itself:

| Form | Sends |
|---|---|
| `none` | nothing |
| `bearer:env:VAR` | `Authorization: Bearer` with the value of `VAR` |
| `api_key:<header\|query\|cookie>:<NAME>:env:VAR` | the value of `VAR` as `NAME` |
| `basic:env:USER:env:PASS` | HTTP basic auth from the two variables |

Custom headers, more than one credential and OAuth client credentials go in a TOML file
passed with `--config`, as in [examples/demo.toml](examples/demo.toml). Header values are
secret unless a header says otherwise:

```toml
[auth]
kind = "headers"

[auth.values]
X-Service-Key = "env:SERVICE_KEY"
X-Tenant-ID = { ref = "env:TENANT_ID", secret = false }
```

Each secret must be at least 8 characters. Shorter values are refused before a request is sent.
A basic-auth user name and an OAuth client ID are identifiers, so they have no minimum and are
not masked on their own.

### Useful options for `test`

| Option | Meaning |
|---|---|
| `--strategies` | Any of `examples`, `positive`, `negative`, `boundary`, `stateful`, `performance` (comma-separated) |
| `--auth` | Credentials by reference, in the forms above |
| `--quiet` | No progress lines on stderr |
| `--json` | Full JSON report on stdout instead of the short summary, without progress lines |
| `--format` | Report formats, e.g. `json,md,html,junit,sarif,csv` |
| `--fail-on` | Which findings make the exit code 1: `server-error`, `contract`, `regression`, `perf`, `stateful`, `invariant` (default: all) |
| `--seed` | Makes a run reproducible |
| `--save` | Stores the run in the local database so the dashboard can show it |
| `--project` | With `--save`, the project to store the run in (default `CLI runs`); retention is per project |
| `--baseline` | Compare this run against an earlier report |
| `--i-am-authorized` | Required for any target that is not on this machine |
| `--allow-unsafe-production` | Allows more than read-only checks on a production target |
| `--plugin` | Loads a local Python check plugin |

Settings can also come from a TOML file. A flag wins over an `API_SENTINEL_*` environment variable, which wins
over the file. [examples/README.md](examples/README.md) describes the ready-made files
[sentinel.toml](examples/sentinel.toml), [bookstore.toml](examples/bookstore.toml),
[demo.toml](examples/demo.toml) and [github-actions.yml](examples/github-actions.yml).

## Dashboard

| Section | What it is for |
|---|---|
| Projects | Import specifications and add authorized targets |
| API Explorer | Browse operations, their schemas and their test history |
| Test Runs | Configure a run, follow it live, cancel it and read the results |
| Failures | Read groups across runs, inspect a case, replay it and export it |
| Regressions | Compare two runs, from stored results or by sending the requests again |
| Spec Diff | Compare two versions of a specification |
| Reports | Export a run as JSON, Markdown, HTML, JUnit, SARIF, CSV, cURL or pytest |
| Settings | Set retention and concurrent runs, and see where data is stored |

| | |
|---|---|
| ![Results of a run](docs/media/results-light.png) | ![A failure with its classification](docs/media/failure-light.png) |
| ![An operation in the API Explorer](docs/media/explorer-dark.png) | ![A comparison of two runs](docs/media/regressions-dark.png) |

The dashboard has a light and a dark theme.

`api-sentinel serve` starts only the API unless `API_SENTINEL_WEB_DIR` names a built copy of the dashboard.
To serve both from port 8765 without Docker:

```sh
pnpm -C web build
API_SENTINEL_WEB_DIR=web/dist uv run api-sentinel serve
```

### Accessibility

Every view is checked with automated axe-core rules at three widths, and with keyboard navigation tests, as
part of `make e2e`. No other accessibility testing has been done.

## Running with Docker or `make dev`

Run the app **one** way at a time: `make dev` for development, or Docker. Both use port 8765.

### Docker

`docker compose up --build` serves the API and dashboard on http://127.0.0.1:8765
using Linux host networking.

Run configurations reference credentials by name, for example `env:BOOK_KEY`, and
the container sees only the variables you pass to it. Copy the example override,
list the names your configurations use, set them in your shell and start:

```sh
cp docker-compose.override.example.yml docker-compose.override.yml
export BOOK_KEY=...
docker compose up --build
```

Set `API_SENTINEL_TOKEN` the same way to require a token. The dashboard pages load
without it; enter it under Settings so the dashboard can call the API.

### Where Docker and `make dev` keep runs

They use separate databases, so a run made in one is not listed in the other.

| How you run it | Database |
|---|---|
| `make dev`, `api-sentinel serve`, `test --save` | `~/.local/share/api-sentinel/sentinel.db`, or the file named by `API_SENTINEL_DB` |
| Docker | `sentinel.db` in the Compose volume `sentinel` (Docker lists it as `<folder>_sentinel`) |

To share one, mount your host directory into the container in your local
`docker-compose.override.yml`. Add these keys under `services: api-sentinel:`, next to
the `environment` list copied from the example, and put your own `id -u` and `id -g`
in `user` so the container can write the files you own:

```yaml
    user: "1000:1000"
    environment:
      - API_SENTINEL_DB=/data/sentinel.db
    volumes:
      - ${HOME}/.local/share/api-sentinel:/data
```

Create the directory first (`mkdir -p ~/.local/share/api-sentinel`), or Docker creates it
owned by root. The volume's earlier runs stay in the volume. A server that starts ends
only the runs whose process is gone. It cannot see processes in the other environment, so
it waits for five minutes without a sign of life before it ends one of those.

## Use in CI

The composite action in `.github/actions/api-sentinel` runs `api-sentinel test` and fails the job when the exit
code is not the expected one. Install the CLI and start your API first, then:

```yaml
- uses: ./.github/actions/api-sentinel
  with:
    spec: openapi.yaml
    base-url: http://127.0.0.1:8081
    config: sentinel.toml
    fail-on: server-error,contract
```

It writes JSON, JUnit and SARIF reports to `reports/`. A complete workflow is in
[examples/github-actions.yml](examples/github-actions.yml), and all inputs are listed in
[examples/README.md](examples/README.md). This repository's own
[demo workflow](.github/workflows/sentinel-demo.yml) checks that the correct bookstore passes and the
defective one fails.

## Benchmark

The headline is a held-out API with eight seeded defects. The engine was never tuned on it, and it was
tested once. Figures are the mean ± standard deviation of five seeds.

| Approach | Recall | Requests used | Recall at a common request count |
|---|---|---|---|
| Random schema-valid | 0.375 ± 0.000 | 2,000 ± 0 | 0.375 ± 0.000 |
| Property-based | 0.275 ± 0.056 | 1,070 ± 41 | 0.275 ± 0.056 |
| Boundary/negative | 0.500 ± 0.000 | 822 ± 43 | 0.500 ± 0.000 |
| Stateful | 0.525 ± 0.056 | 2,000 ± 1 | 0.500 ± 0.000 |
| **All combined** | **0.625 ± 0.000** | 1,668 ± 92 | 0.525 ± 0.056 |

All phases combined found five of the eight defects in every seed. Most of the lead goes away when each
approach gets the same number of requests, about 800 to 900. No false positive was found when the labels of
unmarked findings were reviewed by sampling.

**Dev results are tuned.** On the bookstore API, which the engine was developed against, the combined run
reached 0.614 ± 0.039 of 14 defects. A manual test suite with 75 requests reached 0.214. These figures do not
estimate results on another API.

The benchmark ran before two replay defects, R-33 and R-34, were fixed, and was not repeated.
[docs/BENCHMARK_RESULTS.md](docs/BENCHMARK_RESULTS.md) has the method, all results and the limitations.

## Architecture

One Python package holds the engine, the CLI and a FastAPI server. The CLI runs the engine in its own process.
The server starts one worker process for each run, stores results in SQLite and streams progress to a React
app. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains the parts and names the files.

| Document | Content |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Components, data flow and security boundaries |
| [Design decisions](docs/DESIGN_DECISIONS.md) | Every decision with its alternatives |
| [Learning guide](docs/LEARNING_GUIDE.md) | The ideas from first principles, and a tour of the code |
| [Technical Q&A](docs/TECHNICAL_QA.md) | Questions, answers, and what went wrong |
| [Benchmark results](docs/BENCHMARK_RESULTS.md) | Method and measurements |
| [Compatibility](docs/COMPATIBILITY.md) | What works for each OpenAPI version |
| [Review](REVIEW.md) | Findings of the independent reviews and their fixes |
| [Tests](tests/README.md) | Which test covers which requirement |

## OpenAPI support

OpenAPI 3.0 and 3.1 and Swagger 2.0 are accepted, with different coverage. XML bodies, callbacks and webhooks
are imported but not fully checked, and are flagged. The spec diff misses some Swagger 2.0 changes, so convert
such documents to OpenAPI 3 first. [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) lists each feature and is
generated from tests.

## Security model

Test only APIs that you are authorized to test.

- **Authorized targets.** A target outside your machine needs a named and timed confirmation. Allowed methods
  and operations are explicit, and request rate, count, time and concurrency have hard limits.
- **Production.** Only GET, HEAD and OPTIONS are sent, at up to 2 requests per second. Stateful and
  performance runs are refused. One run can override this with `--allow-unsafe-production`, which is stored
  with the run and shown prominently.
- **Network access.** The target's address is resolved once and pinned. Link-local and metadata addresses are
  blocked, private ones need permission, and redirects are not followed. Servers named in a specification are
  ignored, and remote `$ref` values are blocked by default.
- **Credentials.** Configurations hold references such as `env:BOOK_KEY`, never values. Known secrets and
  fields with secret-like names are masked before storage, logging and export. The one exception is
  `--include-secrets`, which prints a cURL command after a confirmation.
- **Local server.** It binds to 127.0.0.1. Any other address needs `API_SENTINEL_TOKEN`. Writes from other
  web origins are refused.
- **Plugins** given with `--plugin` are Python code that runs with your permissions. Load only code you trust.

Stateful tests create and delete data. Use a disposable environment.

## Limitations

- The benchmark covers two small demo APIs with seeded defects, on one machine.
- Replays use the same live API, whose state may have changed. The reproducibility label can be wrong for
  defects that depend on state.
- Cleanup cannot be guaranteed if the process is killed, the target stops answering or a delete fails. Data
  whose ownership cannot be proved is left in place and reported.
- Failing sequences are not shortened in general.
- Performance mode is a controlled measurement, not a load test.
- Saving a run costs about 4 ms per request.
- Masking finds known values and secret-like names. It cannot recognise an unknown secret in a field with an
  ordinary name.
- The verified oasdiff download is for Linux on amd64 only.
- The dashboard has one shared token and no user accounts.

## Development

```sh
make check                                      # lint, types, unit and integration tests, web build
pnpm -C web exec playwright install chromium    # once, before make e2e
make e2e                                        # CLI and browser tests
```

`make media` records the images on this page and needs ffmpeg.

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |

The compatibility matrix is [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

License: not yet chosen
