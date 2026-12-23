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
