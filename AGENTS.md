# API Sentinel contributor guide

Read the working SPEC.md and docs/DESIGN_DECISIONS.md first. D1–D17 bind every lane.
Jainam owns decisions. Codex implements and Claude Code independently reviews.
Keep this file and CLAUDE.md byte-identical. Record progress after each item in
.handoff/<step>-progress.md. Document later choices as numbered D-log entries
with alternatives and trade-offs. Obtain Jainam's approval for any deferral.

## Ownership and boundaries

- Work only in the assigned lane. Coordinate edits to shared contracts, database
  migrations and generated client types with the integration owner. Regenerate
  types after an API change. Keep business logic out of the SPA and routes.
- contracts/ holds shared Pydantic data. spec/ validates and indexes inputs after
  security/ checks sources and references. engine/ owns one orchestration loop for
  CLI and workers. Keep phase execution sequential except performance and replay.
  Use Schemathesis and Hypothesis for generation, checks, shrinking and links.
- The server supervises separate worker processes. Workers persist events via
  store/ and the server streams resumable SSE. CLI uses the same engine with an
  in-memory or database sink. Keep SQLAlchemy and migrations in store/.
- analysis/ owns classification, grouping, regression, coverage and statistics.
  diff/ wraps pinned oasdiff. reports/ consumes redacted contracts. Attribute
  library work per SPEC §14. Core must work offline without paid services or AI.
- Lane D writes demo/ blind and must never read src/api_sentinel/. Engine lanes
  must never read demo/**/manifest*.yaml, demo/**/defects*.py or bench/ground_truth/.
  Only the benchmark harness reads defect markers. Write the manual baseline in
  a separate session from the correct spec and README alone. Reserve the held-out
  API for Step 7. Never tune on it.

## Commands

Use Python 3.12 with uv, Node 22 and pnpm. Run from the root.

- `uv sync && pnpm -C web install` installs dependencies.
- `scripts/install_oasdiff.sh` verifies and installs the Linux amd64 binary.
- `make gen-client` regenerates web/src/api/schema.d.ts from FastAPI.
- `make check` runs lint, formatting checks, strict typing, Python and web tests,
  the web build and client drift detection. Run before reporting done.
- `make dev` runs the API and SPA on loopback. `uv run alembic upgrade head`
  initializes SQLite. Use API_SENTINEL_DB for a disposable database.
- `pnpm -C web exec playwright install chromium` prepares `make e2e`.
- `make bench-smoke` runs a short benchmark. See bench/README.md for final runs.
- `make media` records the README's GIF and screenshots. It needs ffmpeg.

## Security

Follow SPEC §9. Require named, timed authorization outside loopback. Enforce
method and operation allowlists, exclusions, cleanup and hard limits. Production
permits only GET, HEAD and OPTIONS at up to 2 rps without stateful or performance
runs unless the explicit per-run unsafe override is stored and prominently shown.
Bind to 127.0.0.1 by default. Require API_SENTINEL_TOKEN for other binds. CORS
is limited to the Vite dev origin.

Pin the configured target origin and resolved IP. Ignore spec servers. Refuse
redirects, rebinding, link-local and metadata destinations. Private and loopback
addresses need local designation or explicit permission. Allowlist OAuth hosts.
Restrict URL imports and remote refs to the safe fetcher with 5 MiB and 10 s
limits. Remote refs default off. Confine real paths, depth and reference counts.
Use declarative, bounded invariants and never eval. Escape output, sanitize links,
render bodies as text, and forbid raw HTML insertion in the SPA.

Persist credential references only. Session values stay in memory. Redact
credentials, sensitive headers, secret fields and configured values before storage,
logging or export. Cap stored bodies at 64 KiB and mark truncation. Test with
canaries. No real secrets in fixtures, reports or version control.

## Git

Stay on the assigned branch, which the owner creates for each step. Never switch
branches or work on main. Only read-only git commands are allowed in this repo.
If a state change is needed, print the following and wait for the owner.

    COMMAND: <exact command>
    WHY: <one or two sentences>

Jainam alone commits, pushes and merges. Tests may use git in their own temporary
directories. No co-author trailers, generation credits or LICENSE file.

## Definition of done

Every acceptance criterion needs an automated test. Map tests in tests/README.md.
Use fixed seeds and local fixtures on random ports. Observe high-severity fixes
and core algorithm tests fail on faulty code. Keep stubs explicit and limited to
the requested scaffold. Final delivery requires F-01 through F-21 accounted for,
fresh check and e2e passes, green CI including expected defective-demo failure,
reproducible benchmarks from committed commands with raw output under
bench/results/raw/, accurate docs and all review findings resolved with evidence
or deferred with approval. Never invent results.
