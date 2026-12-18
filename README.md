# API-Sentinel

## Step 1

The API and dashboard use deterministic mock data. Only local-file validation
and inspection execute real CLI workflows. Other commands and the worker raise
`NotImplementedError`. The Docker skeleton serves the mock backend on loopback
with Linux host networking. The verified oasdiff archive targets Linux amd64.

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

License: not yet chosen

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |
