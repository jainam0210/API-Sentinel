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

## CLI

Every command runs as `uv run api-sentinel …`; add `--help` to any command for its options.
Exit codes: 0 ok, 1 policy failures found, 2 usage or config error, 3 target unreachable,
4 internal error.

### Credentials

`--auth` on the command line accepts only a bearer token, by reference:

```sh
--auth bearer:env:MY_TOKEN
```

API keys, basic auth and custom headers go in a TOML config file passed with `--config`
(see `examples/sentinel.toml`). Values are always references such as `env:BOOK_KEY`, never
the secret itself, and each secret must be at least 8 characters.

### Try it on the demo bookstore

Start a demo first (see Quick start), then:

```sh
export BOOK_KEY=bookstore-demo-key

# check and inspect a spec
api-sentinel validate demo/specs/v1.yaml
api-sentinel inspect  demo/specs/v1.yaml --json

# run tests against the defective demo and save the run for the dashboard
api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --config examples/sentinel.toml --seed 42 --max-examples 50 \
  --strategies positive,negative,boundary,stateful \
  --report-dir reports --format json,html,junit --save

# breaking changes between two spec versions (exit 1 if any)
api-sentinel diff demo/specs/v1.yaml demo/specs/v2.yaml --fail-on breaking

# reproduce one failure from an exported case
api-sentinel replay <exported-case>.json

# replay one stateful sequence of a saved run, with fresh IDs and cleanup
api-sentinel replay-sequence <run-id> <sequence-id>                # verify argument order

# regression between two archived reports, or two saved runs
api-sentinel compare reports/<baseline>.json reports/<current>.json

# export a saved run
api-sentinel report <run-id> --format html

# controlled latency measurement (not a load test)
api-sentinel perf demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --duration 30 --concurrency 4 --rps 50                           # verify flag names

# local API and dashboard on http://127.0.0.1:8765
api-sentinel serve

# apply retention settings to stored runs
api-sentinel gc
```

### Useful options for `test`

| Option | Meaning |
|---|---|
| `--strategies` | Any of `positive`, `negative`, `boundary`, `stateful` (comma-separated) |
| `--format` | Report formats, e.g. `json,md,html,junit,sarif,csv` |
| `--fail-on` | Which findings make the exit code 1: `server-error`, `contract`, `regression`, `perf`, `stateful`, `invariant` (default: all) |
| `--seed` | Makes a run reproducible |
| `--save` | Stores the run in the local database so the dashboard can show it |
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

License: not yet chosen

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |


