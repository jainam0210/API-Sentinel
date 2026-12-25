# API Sentinel

API Sentinel tests a running HTTP API against its OpenAPI specification. It generates valid, invalid,
boundary and multi-step requests and checks the responses. Failures become a short list of grouped and
classified findings, and most of them can be replayed. It also compares runs to find regressions, and compares
two specifications to find breaking changes. It runs on your own machine or in CI, without a paid service
or an AI model.

![A run from importing a specification to replaying a failure](docs/media/demo.gif)

## Key features

- **Six strategies.** Specification examples, valid, invalid and boundary input, linked sequences, and a
  controlled latency measurement.
- **Findings you can act on.** Failures with the same normalized signature form one group. Fixed rules classify
  them. Failures from valid and invalid input are reduced to a smaller request where possible. A finding can be
  exported as cURL, pytest or JSON.
- **Regression checks.** Two runs are compared by the requests they recorded. Values that look like IDs,
  timestamps or tokens may change without being reported. The result lists each ignored field, why it was ignored
  and how many changes that hid.
- **Breaking-change checks.** Two versions of a specification are compared, with an explanation of who is
  affected.
- **Safety controls.** Explicit authorization, rate limits, production targets that are read-only by default, and
  masked credentials. Runs against local and test targets do change data: see the warning below.
- **Command line and dashboard.** Both use the same engine. Runs can be stored in SQLite and followed live.

## Install

You need Linux on amd64, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 and pnpm 12.

```sh
git clone https://github.com/jainam0210/API-Sentinel.git
cd API-Sentinel
uv sync
pnpm -C web install
scripts/install_oasdiff.sh
```

The last command downloads a pinned version of oasdiff and verifies its checksum. Only the `diff`
features need it.

## Before you run it

> [!WARNING]
> **A run can change or delete data that already exists.** Against a local or test target, API Sentinel sends
> POST, PUT, PATCH and DELETE by default. A URL on this machine counts as local.
>
> Use a target that you can throw away. Otherwise allow only reads, with
> `allowed_methods = ["GET", "HEAD", "OPTIONS"]` under `[target]` in the TOML file, as in
> [examples/sentinel.toml](examples/sentinel.toml), or in the target form of the dashboard.

Generated `DELETE` requests, and those in your own test cases, are not checked for ownership. They can remove any
record whose identifier they hit. Only the stateful strategy tracks what it created. See
[Security model](#security-model).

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

To run the same test from the dashboard:

1. Stop `make dev` if it is running. Export `BOOK_KEY` and `BOOK_BEARER`, as above, in its terminal and start it
   again. The server reads them from its own environment.
2. Under **Projects**, import `demo/specs/v1.yaml` and add `http://127.0.0.1:8081` as a target.
3. In the run form, set **Authentication type** to **Custom headers** and enter these two lines:

   ```text
   X-API-Key=env:BOOK_KEY
   Authorization=env:BOOK_BEARER
   ```

4. Enter `reset` under **Exclude operation IDs**, as `examples/demo.toml` does.

## CLI

Commands below run as `api-sentinel …` inside the virtual environment
(`source .venv/bin/activate`), or as `uv run api-sentinel …`. Add `--help` to any command
for its options and an example of each.

These are the exit codes of `test` and `perf`:

| Exit code | Meaning |
|---|---|
| 0 | No finding matched the `--fail-on` policies |
| 1 | A finding matched |
| 2 | Usage or configuration error, including missing credentials |
| 3 | The target was unreachable or stopped answering, or an operation never answered or had every request throttled. Also when nothing matched, but the `perf` policy is on and a threshold could not be evaluated |
| 4 | Internal error |

An outage takes precedence over findings. Other commands use the same numbers for their own results: `diff` exits
1 for changes at the `--fail-on` level, `replay` if the failure recurs, and `replay-sequence` if a check fails.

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
# (a summary; add --json for every change and every ignored field)
api-sentinel compare reports/baseline/run.json reports/defective/run.json
api-sentinel compare --stored "$BASELINE_ID" "$RUN_ID"

# export a saved run
api-sentinel report "$RUN_ID" --format html > reports/report.html

# controlled latency measurement (not a load test)
api-sentinel perf demo/specs/v1.yaml --base-url http://127.0.0.1:8081 \
  --config examples/demo.toml --duration 30 --concurrency 4 --rps 50

# apply retention settings to stored runs
api-sentinel gc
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

The dashboard's Header references field takes one line per header instead, so the same two headers are written there
as `X-Service-Key=env:SERVICE_KEY` and `X-Tenant-ID=env:TENANT_ID secret:false`.

A custom header, or an API key's header, query parameter or cookie, cannot be named like a field of API
Sentinel's own records, in any case, such as `seed`, `method`, `status`, `code` or `total`
([every reserved name](src/api_sentinel/contracts/record_keys.py)).

Each secret that a reference points to must have at least 8 characters. Shorter values are refused before a request
is sent. A basic-auth user name, an OAuth client ID and a header marked `secret = false` are identifiers, so they
have no minimum and are not masked on their own. Headers that are known to carry credentials, such as
`Authorization`, cannot be marked that way.

### Useful options for `test`

| Option | Meaning |
|---|---|
| `--strategies` | Any of `examples`, `positive`, `negative`, `boundary`, `stateful`, `performance` (comma-separated) |
| `--auth` | Credentials by reference, in the forms above |
| `--quiet` | No progress lines on stderr |
| `--json` | Full JSON report on stdout instead of the short summary, without progress lines |
| `--format` | Report formats, e.g. `json,md,html,junit,sarif,csv` |
| `--fail-on` | Which findings make the exit code 1: `server-error`, `contract`, `regression`, `perf`, `stateful`, `invariant` (default: all) |
| `--seed` | Generates the same input again, with the same settings, versions and specification. Stateful sequences can still differ |
| `--save` | Stores the run in the local database so the dashboard can show it |
| `--project` | With `--save`, the project to store the run in (default `CLI runs`); the retention count applies to each project separately |
| `--baseline` | Compare this run with an earlier `run.json`. Keep its `run.corpus.json` in the same folder |
| `--i-am-authorized` | Confirms that you may test a target that is not a loopback address. `authorized = true` in the TOML file or `API_SENTINEL_AUTHORIZED=true` do the same |
| `--allow-unsafe-production` | Lifts the production restrictions for this run. There is no TOML or environment setting for it |
| `--plugin` | Loads a local Python check plugin |

Most of these settings can also come from a TOML file or an `API_SENTINEL_*` environment variable. A flag wins over
the environment, which wins over the file. Checks and the operation selection are set in the file only.
[examples/README.md](examples/README.md) describes the ready-made files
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

### Serving the dashboard without `make dev`

`api-sentinel serve` starts the API on http://127.0.0.1:8765 until you stop it. `make dev` uses the same port, so
stop it first. On its own the command serves only the API. To add the dashboard, build it and name the folder:

```sh
pnpm -C web build
API_SENTINEL_WEB_DIR=web/dist uv run api-sentinel serve
```

### Accessibility

`make e2e` runs two kinds of automated checks:

- Every view is scanned with axe-core rules, and for sideways scrolling, at widths of 1440, 800 and 375 pixels.
- Keyboard tests cover the skip link, the main navigation, a dialog, focus after moving to another view, and the
  field help.

No manual accessibility testing has been done.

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
export BOOK_KEY=bookstore-demo-key BOOK_BEARER="Bearer bookstore-demo-bearer"  # the demo's public values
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
`docker-compose.override.yml`, under `services: api-sentinel:`. Append the `API_SENTINEL_DB`
line to the `environment` list that you copied from the example, and keep its other entries.
Add `user` and `volumes` beside that list. Put your own `id -u` and `id -g` in `user`, so
that the container can write the files you own:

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
it treats such a run as abandoned after five minutes without a sign of life.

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

In the SARIF report every finding points at the OpenAPI document that was tested, so GitHub code scanning can
show it. A document in the working directory, which in CI is the checkout, is named by its relative path, and the
finding sits on the line that defines the operation (line 1 if that line is in another file). Otherwise code
scanning has no line to show:

| Where the document came from | File shown | Line |
|---|---|---|
| A file under the working directory | its path from there, such as `demo/specs/v1.yaml` | the operation's |
| A file outside it | the file name only | 1 |
| A saved run (`api-sentinel report`) whose document was a file | the file name only | 1 |
| A saved run or dashboard export whose document came from a URL | the last part of the URL, never its host | 1 |
| An upload or paste in the dashboard, or a URL with no file name | `openapi.json` | 1 |

A file shown by name only is usually not in the repository, so expect the finding without a source preview. Run
from the repository root, or the paths will not match the checkout.

## Benchmark

The headline is the **held-out** set: a library API with eight seeded defects. The engine was never tuned on it,
and it was tested once. `scripts/bench_final.sh` refuses a second run unless it is given a reason, which is then
recorded with the results. Each figure is the mean ± standard deviation of five seeds.

| Approach | Recall | Requests used | Recall at a common request count |
|---|---|---|---|
| Random schema-valid | 0.375 ± 0.000 | 2,000 ± 0 | 0.375 ± 0.000 |
| Property-based | 0.275 ± 0.056 | 1,070 ± 41 | 0.275 ± 0.056 |
| Boundary/negative | 0.500 ± 0.000 | 822 ± 43 | 0.500 ± 0.000 |
| Stateful | 0.525 ± 0.056 | 2,000 ± 1 | 0.500 ± 0.000 |
| **All combined** | **0.625 ± 0.000** | 1,668 ± 92 | 0.525 ± 0.056 |

"All combined" means the examples, positive, negative, boundary and stateful phases. Together they were credited
with five of the eight held-out defects in every seed, with 1,668 ± 92 requests. They also reported a consequence of
a sixth, LBR-07, but the scoring rule gives no credit for it.

The last column counts only the first requests of each run, up to the smallest number that any approach used with
that seed. This was 794 to 897. Most of the combined run's lead goes away there.

On held-out, 130 failure groups had no defect marker. Their labels were reviewed by sampling, and no false positive
was found.

**The dev set is tuned.** The engine was developed against the bookstore API, so these figures do not estimate
results on another API:

| Dev set, 14 defects | Recall | Requests used | Recall after 75 requests |
|---|---|---|---|
| All combined | 0.614 ± 0.039 | 1,871 ± 83 | 0.286 ± 0.000 |
| Manual test suite | 0.214 ± 0.000 | 75 ± 0 | 0.214 ± 0.000 |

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

- **Authorized targets.** Any target other than a loopback address needs a confirmation, which is stored with a name
  and a time. Methods and operations can be restricted, and request rate, count, time and concurrency have hard
  limits.
- **Changes to data.** Generated `DELETE` requests and your own cases follow only the allowed methods and the
  operation selection. They are not checked for ownership.
- **Stateful cleanup.** The stateful strategy deletes a record only if the same sequence created it or a declared link
  names it. Links declared in the specification and links in your own YAML file (`--user-yaml`) are both trusted, without
  further proof. If the link was only inferred, the run must first find one new record that shows a random value it sent. One gap remains: a create that updates an existing, unlisted
  record can pass this proof.
- **Production.** Only GET, HEAD and OPTIONS are sent, at up to 2 requests per second. The negative, boundary,
  stateful and performance strategies are refused. One run can lift these limits with
  `--allow-unsafe-production`, which is stored with the run and shown prominently.
- **Network access.** The target's address is resolved once and pinned. Link-local and metadata addresses are
  blocked, private ones need permission, and redirects are not followed. Servers named in a specification are
  ignored, and remote `$ref` values are blocked by default.
- **Credentials.** Configurations hold references such as `env:BOOK_KEY`, never values. In captured data, configured
  secrets, including common escaped spellings, and fields with secret-like names are masked before storage, logging
  and export. The one exception is `--include-secrets`, which prints a cURL command to the terminal. It needs a
  confirmation, or `--yes-include-secrets`.
- **Local server.** It binds to 127.0.0.1 by default. An address that is not loopback needs `API_SENTINEL_TOKEN`. A
  browser can write only from the server's own pages or the development server at http://127.0.0.1:5173.
- **Plugins** given with `--plugin` are Python code that runs with your permissions. Load only code you trust.

## Limitations

- The benchmark covers two small demo APIs with seeded defects, on one machine.
- Replays use the same live API, whose state may have changed. The reproducibility label can be wrong for
  defects that depend on state.
- A run can change or delete existing data, as the [warning](#before-you-run-it) says.
- Stateful cleanup is an attempt, not a guarantee. It needs a link to a `DELETE` operation that the run may use. It
  can fail if the process is killed, the target stops answering or the delete is refused. Records whose identifier
  or ownership is unknown are left in place and counted.
- Failing sequences are not shortened in general.
- Performance mode is a controlled measurement, not a load test.
- Saving a run takes time. On the dev API it added 8.21 ± 1.52 s for 2,000 `GET /health` requests, about 4 ms
  each, in three trials on one machine.
- Masking finds known values and secret-like names. It cannot recognise an unknown secret in a field with an
  ordinary name.
- An API that reads a credential under a [reserved name](#credentials), such as a `code` query parameter, cannot be
  tested with that credential.
- The verified oasdiff download is for Linux on amd64 only.
- The dashboard has one shared token and no user accounts.

## Development

```sh
make check                                      # lint, types, unit and integration tests, web build
pnpm -C web exec playwright install chromium    # once, before make e2e
make e2e                                        # CLI and browser tests
```

`make check` takes several minutes. Some web tests have time limits and can fail when other programs keep the
processor busy, so run it on a quiet machine.

`make media` records the images on this page and needs ffmpeg.

## Attribution

| Capability | Provided by | Ours |
|---|---|---|
| Case generation, negative mode, coverage phase, shrinking, state machine, link inference, built-in checks | Schemathesis / Hypothesis | Orchestration, capture, budgets, transport, invariants DSL |
| Breaking-change detection | oasdiff | Normalized model, direction explanations, policy, eval |
| Spec validation | openapi-spec-validator | Safe-ref policy, located errors, compatibility matrix |
| Grouping, classification, regression, volatile detection, coverage, perf stats, reports, UI, CLI, security controls, eval harness | — | All ours |

The compatibility matrix is [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

Within the first row, Schemathesis builds the input strategies, the coverage cases, the links, the state machine
and most checks. Hypothesis searches for failing input, chooses the next step of a sequence and shrinks. API
Sentinel adds its own authentication check, some boundary values and corrections to acceptance verdicts.

"Coverage phase" means generated boundary input, which is library work. "Coverage" in the last row means counting
which operations and documented statuses a run reached, which is ours.

License: not yet chosen
