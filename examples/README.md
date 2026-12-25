# API Sentinel examples

| File | Purpose | Command | Expected exit |
|---|---|---|---|
| [`demo.toml`](demo.toml) | Both demo credentials and every strategy | `api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 --config examples/demo.toml` | 1 on the defective bookstore, 0 on the correct one |
| [`bookstore.toml`](bookstore.toml) | One API key, for a CI gate on response contracts | `api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081 --config examples/bookstore.toml` | 1 on the defective bookstore, 0 on the correct one |
| [`sentinel.toml`](sentinel.toml) | Read-only starting point for your own API | `api-sentinel test path/to/openapi.yaml --config examples/sentinel.toml` | Depends on your API |
| [`github-actions.yml`](github-actions.yml) | Workflow that starts an API and runs the composite action | Copy it to `.github/workflows/` | The job passes on the correct bookstore |

The demo commands need the bookstore from the [quick start](../README.md#quick-start), and `BOOK_KEY` and
`BOOK_BEARER` set as shown there.

## Details

Copy `sentinel.toml` to the repository root or pass `--config examples/sentinel.toml`. It targets a loopback fixture, limits requests to GET, HEAD and OPTIONS, and writes JSON, HTML, JUnit and SARIF to `reports/`. Edit the volatile paths to match fields whose scalar values vary by design. The comparator still reports type and presence changes at those paths.

```bash
uv run api-sentinel test path/to/openapi.yaml --config examples/sentinel.toml
```

`demo.toml` is for the local demo bookstore only: it sends both of the demo's public credentials, skips the reset operation and allows a larger request budget, so every strategy gets to run. The root README uses it.

`github-actions.yml` starts the local bookstore, runs the composite action and uploads its reports. Copy the workflow under `.github/workflows/` in this repository. It uses `bookstore.toml` because the fixture needs an API key from `BOOK_KEY`. Both configurations can be passed through the action's `config` input.

| Action input | Value |
|---|---|
| `spec` | OpenAPI file relative to the checkout. |
| `base-url` | Base URL of the authorized target. Existing workflows can use `target`. |
| `strategies` | Comma-separated CLI strategy names. Defaults to `positive,negative,boundary`. |
| `fail-on` | Comma-separated policies from `server-error`, `contract`, `regression`, `perf`, `stateful` and `invariant`. Omit to use the CLI's policy resolution, which defaults to all six. |
| `config` | TOML path. Defaults to `sentinel.toml`. |
| `reports` | Output directory. Defaults to `reports`. |
| `expected` | Expected CLI policy exit. Defaults to `0`. Use `1` for an intentionally defective fixture. |

The composite expects `api-sentinel` on `PATH`. It writes `run.json`, `run.corpus.json`, `run.xml` and `run.sarif`. The workflow controls their publication.

## Compare saved runs

Pass `--save` when running `api-sentinel test` and use the two IDs from the same project. The commands use the database configured by `API_SENTINEL_DB`.

```bash
api-sentinel compare --stored BASELINE_RUN_ID CURRENT_RUN_ID
api-sentinel compare --stored --replay BASELINE_RUN_ID CURRENT_RUN_ID
api-sentinel report CURRENT_RUN_ID --format html > report.html
api-sentinel gc
```

`--replay` uses the targets, specification versions, authorization and limits recorded for the two runs. Environment-backed credentials must be available in the CLI process. Session references are available in the server process that created them. The baseline is sampled twice to detect volatile values. The response's `replay_omitted` counts cases left out by the replay budget. `gc` applies the stored per-project retention setting and keeps the replay corpus, failure evidence and summaries for older runs.

For an offline comparison, keep each `run.corpus.json` next to its `run.json` and run `api-sentinel compare baseline/run.json current/run.json`.
