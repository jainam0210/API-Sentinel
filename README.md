# API-Sentinel

## Development

API Sentinel checks a running API against its OpenAPI description. Full user
documentation is still to be written. The verified oasdiff archive targets Linux
amd64.

With uv, Python 3.12, Node 22 and pnpm 12 installed, run

```sh
uv sync
pnpm -C web install
scripts/install_oasdiff.sh
make check
make dev
```

Open http://127.0.0.1:5173 or http://127.0.0.1:8765/docs.
Use `uv run api-sentinel validate FILE` or `uv run api-sentinel inspect FILE --json`.
See [decisions](docs/DESIGN_DECISIONS.md) for tested library APIs and limitations.

Credentials are given by reference, such as `env:BOOK_KEY`. Each secret must be at
least 8 characters; shorter values are refused before a request is sent (CLI exit
2, API 422). A basic-auth username and an OAuth client ID are identifiers, not
secrets: they have no minimum and are not masked on their own. Custom header
values are secret unless a header says otherwise:

```toml
[auth]
kind = "headers"

[auth.values]
X-Service-Key = "env:SERVICE_KEY"
X-Tenant-ID = { ref = "env:TENANT_ID", secret = false }
```

## Quick start

Run the app **one** way: `make dev` for development, or Docker (below). Both use port 8765.

```sh
make dev                                   # dashboard http://127.0.0.1:5173, API http://127.0.0.1:8765
DEMO_VARIANT=defective make demo PORT=8081 # demo bookstore with seeded defects (second terminal)
DEMO_VARIANT=correct   make demo PORT=8082 # correct bookstore (third terminal)
```

The dashboard's accessibility is checked for keyboard navigation and with automated
axe-core rules at three widths (`make e2e`).

## CLI

Commands below run as `api-sentinel …` inside the virtual environment
(`source .venv/bin/activate`), or as `uv run api-sentinel …`. Add `--help` to any command
for its options and an example of each.
Exit codes: 0 ok; 1 policy failures found; 2 usage or configuration error, including missing
credentials; 3 target unreachable, stopped answering, an operation never answered, throttled
every request, or a performance threshold could not be evaluated; 4 internal error.

### Credentials

`--auth` takes credentials by reference, never the secret itself:

| Form | Sends |
|---|---|
| `none` | nothing |
| `bearer:env:VAR` | `Authorization: Bearer` with the value of `VAR` |
| `api_key:<header\|query\|cookie>:<NAME>:env:VAR` | the value of `VAR` as `NAME` |
| `basic:env:USER:env:PASS` | HTTP basic auth from the two variables |

Custom headers, more than one credential and OAuth client credentials go in a TOML file
passed with `--config` (see `examples/bookstore.toml` and `examples/demo.toml`). Each
secret must be at least 8 characters.

### Try it on the demo bookstore

Start both demos first (see Quick start), then run these from the repository root. The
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

## Docker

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

License: not yet chosen

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, [measured compatibility matrix](docs/COMPATIBILITY.md) |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |


