# End-to-end test map

`make e2e` runs the installed CLI tests and the Chromium suite. Browser tests start a Vite proxy and the real FastAPI server with a new SQLite database. Bookstore scenarios start a dedicated loopback demo process. Each test creates the records it uses. Install the verified oasdiff binary with `scripts/install_oasdiff.sh` and Chromium with `pnpm -C web exec playwright install chromium`.

| Acceptance | Browser test |
|---|---|
| F-01 / F-02 project creation and imports | [bookstore.spec.ts](../../web/e2e/bookstore.spec.ts) creates a project, imports v1 and authorizes a target. [shell.spec.ts](../../web/e2e/shell.spec.ts) checks the upload payload and keyboard navigation. [dashboard.spec.ts](../../web/e2e/dashboard.spec.ts) imports v2 and a pasted specification. |
| F-03 explorer and configuration | `bookstore.spec.ts` selects a real operation and verifies its saved selection, budgets, seed and credential reference. |
| F-16 / F-17 execution | `bookstore.spec.ts` observes real progress and failure notifications, cancels after cases run, then reloads the saved event stream. |
| §9.2 production override | `bookstore.spec.ts` checks the restriction, the stored override and the warning in configuration, live activity and results. The production-labelled target points to the loopback fixture. |
| F-17 / F-18 results and failure inspection | `bookstore.spec.ts` checks operation coverage, latency, failure groups, captured response, cURL and an actual replay. |
| F-12 regression comparison | `bookstore.spec.ts` reopens a persisted comparison of two completed runs and checks persistent findings. |
| F-13 specification compatibility | `dashboard.spec.ts` reopens a real oasdiff comparison of bookstore v1 and v2 and checks severity, direction and before/after limits. |
| F-21 downloads | Both suites check artifact contents for saved runs, including regression and specification comparisons in exported reports. |
| Settings retention | `bookstore.spec.ts` sets retention, invokes manual garbage collection, and verifies the count, preserved summaries, coverage and failures. |
| §9.6 rendering safety | `dashboard.spec.ts` verifies that a script in imported Markdown and a script-shaped bookstore response remain inert in Chromium. |

Set `API_SENTINEL_SCREENSHOTS=1` when running `make e2e` to capture the real-data views in `.handoff/screens/`.
