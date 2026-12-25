# Benchmark results

One final run, `final-20261225T130509Z`, produced every figure here. File names below are relative to
`bench/results/raw/final-20261225T130509Z/`. Git holds the compact files as
`bench/results/raw/final-20261225T130509Z.evidence.tar.zst`. The per-request traces are in the release asset
listed in [bench/README.md](../bench/README.md#what-gets-committed). In both archives the home
directory is replaced with `~`.

**Status of the false-positive labels:** Reviewed on 2026-12-25 by sampling (planner check of
sampled rows per label, owner accepted); 0 true false positives.

## Summary

- **Held-out API (headline):** all phases combined found 5 of 8 seeded defects in every seed, recall
  0.625 ± 0.000, with 1,668 ± 92 requests.
- At the same number of requests, all combined (0.525 ± 0.056), boundary/negative (0.500 ± 0.000)
  and stateful (0.500 ± 0.000) are close together on held-out. With 8 defects, one defect is 0.125.
- **Dev API (tuned, see the caveat):** all combined reached 0.614 ± 0.039 of 14 defects with
  1,871 ± 83 requests.
- No approach was credited with LBR-05, LBR-07 or LBR-08 on held-out, or BKS-12 on dev. Both
  latency defects are in that list.
- Held-out discovery left 84 unmarked failure groups. After review by sampling, none is a true false
  positive.

## Objectives

1. Measure how many seeded defects each testing approach finds, and what it spends.
2. Check the result on an API that was not used during development.
3. Measure minimization, stateful testing, regression comparison and spec diff separately.
4. Measure the cost of the tool: time, throughput and memory.

## Methodology

- **Command.** `scripts/bench_final.sh`, once, from a clean commit. All 15 steps exited 0
  (`steps.tsv`), and `index.json` records `publishable: true`. The held-out set ran once.
  Since then the script also refuses when it finds the committed evidence archive. A second run
  needs a reason, which `index.json` would show as `second_held_out` (D-log-86).
- **Budget.** 2,000 requests per approach is a ceiling, not the number sent. An approach can finish
  early, so each recall figure stands beside the requests used.
- **Common request count.** Recall is also scored at the smallest number of requests that any
  compared approach sent in the same seed. A defect counts if its first detection came at or before
  that request. The runs were cut after the fact, not configured with a smaller budget.
- **Repetition.** Seeds 1–5, or three trials for performance and memory. Figures are mean ± sample
  standard deviation. This is variation between seeds on one machine, not a confidence interval.
- **Ground truth.** The demo APIs add an `X-Demo-Defect` header to responses affected by a seeded
  defect. A failure group earns the defect named on its representative response. Only the harness
  reads the header. Recall is over all defects active in the defective variant, including the
  latency defects.
- **False positives.** A group whose representative response has no marker is a candidate. A script
  proposed a label for each one from its stored request and response. The labels were then reviewed
  by sampling, not row by row. `fp_labels_proposed.csv` has both the proposed and the confirmed label.
- **Time limit.** The engine limit was 80 s for runs at the usual 100 requests per second. The
  longest engine run took 44.5 s, and none was stopped by time (`stopped` in each `seed-*/*/run.json`).

## Environment

| Item | Value |
| --- | --- |
| CPU | Intel(R) Core(TM) Ultra 7 155H, 16 cores, 22 threads |
| RAM | 14.5 GiB |
| OS | Linux-7.0.0-48-generic-x86_64-with-glibc2.43 |
| Python | 3.12.11 |
| Packages | schemathesis 4.36.3, hypothesis 6.177.1, fastapi 0.168.3, starlette 1.10.0, uvicorn 0.58.0, pydantic 2.14.4, httpx 0.29.0, requests 2.34.2, SQLAlchemy 2.1.10, jsonschema_rs 0.66.1, pytest 9.2.0 |
| Git commit | `a57ee7f878b0df41a962e1fb995e8ee2ded018ee`, clean worktree |
| Date | 2026-12-25 |

Source: `dev/discovery-20261225T130513.011904Z/env.json`, which has the full package list. All 11 suite `env.json` files
record the same machine, packages and commit.

## Spot check

Ten credited detections, five from each set, drawn with a recorded seed: `spot_check.md`. Each shows
the request, the response as far as it was stored, and the marker.

## Defect manifests

IDs and categories only. These come from the manifests in the repository, not from the run
directory.

Held-out, library API (`demo/library/manifest.yaml`):

| ID | Category | Variant |
| --- | --- | --- |
| LBR-01 | missing_field | defective |
| LBR-02 | wrong_type | defective |
| LBR-03 | invalid_input_accepted | defective |
| LBR-04 | wrong_content_type | defective |
| LBR-05 | inconsistent_update | defective |
| LBR-06 | wrong_delete_behavior | defective |
| LBR-07 | stateful_inconsistency | defective |
| LBR-08 | latency_regression | defective |

Dev, bookstore API (`demo/bookstore/manifest.yaml`). BKS-13 and BKS-16 are changes between spec
versions. They are not active in the defective variant, which leaves 14 for discovery.

| ID | Category | Variant |
| --- | --- | --- |
| BKS-01 | boundary_5xx | defective |
| BKS-02 | missing_field | defective |
| BKS-03 | wrong_type | defective |
| BKS-04 | invalid_input_accepted | defective |
| BKS-05 | inconsistent_update | defective |
| BKS-06 | wrong_delete_behavior | defective |
| BKS-07 | wrong_documented_status | defective |
| BKS-08 | auth_inconsistency | defective |
| BKS-09 | broken_pagination | defective |
| BKS-10 | stateful_inconsistency | defective |
| BKS-11 | wrong_content_type | defective |
| BKS-12 | latency_regression | defective |
| BKS-13 | breaking_spec_change | v2 |
| BKS-14 | boundary_5xx | defective |
| BKS-15 | extra_response_field | defective |
| BKS-16 | breaking_spec_change | v2 |

## Baselines

- **Manual baseline (dev only).** A pytest and httpx suite, written in a separate session with a
  budget of about one hour. For API behaviour the author saw only the correct v1 spec and the
  bookstore README ([bench/manual_baseline/README.md](../bench/manual_baseline/README.md)). It
  sends 75 requests. It is one suite by one author, so its zero variation says nothing about manual
  testing in general.
- **Random schema-valid.** Schemathesis draws of valid input, without shrinking, sent with the same
  checks.
- **Independent endpoint testing.** Example, positive and negative phases without sequences, used
  as the control in the stateful suite.
- **Raw httpx loop and literal comparison.** Controls for overhead and for volatile fields.

## Discovery: held-out (headline)

Eight defects, five automated approaches. No manual baseline was written for this API.

| Approach | Recall | Defects found | Requests used | Range | Total time (s) | Unmarked groups per run |
| --- | --- | --- | --- | --- | --- | --- |
| Random schema-valid | 0.375 ± 0.000 | 3.0 ± 0.0 | 2,000 ± 0 | 2,000–2,000 | 33.0 ± 1.6 | 2.0 ± 0.0 |
| Property-based | 0.275 ± 0.056 | 2.2 ± 0.4 | 1,070 ± 41 | 1,042–1,141 | 18.1 ± 1.4 | 3.6 ± 0.5 |
| Boundary/negative | 0.500 ± 0.000 | 4.0 ± 0.0 | 822 ± 43 | 794–897 | 14.4 ± 0.5 | 2.6 ± 0.5 |
| Stateful | 0.525 ± 0.056 | 4.2 ± 0.4 | 2,000 ± 1 | 1,998–2,000 | 38.2 ± 1.5 | 3.8 ± 0.8 |
| All combined | 0.625 ± 0.000 | 5.0 ± 0.0 | 1,668 ± 92 | 1,561–1,789 | 31.5 ± 2.7 | 4.8 ± 0.4 |

Source: `held-out/discovery-20261225T133443.389448Z/summary.json`. Ranges are from `trials.jsonl` in the same folder.

At the common request count, which was 897, 809, 816, 794, 796 for seeds 1–5:

| Approach | Recall at the common count |
| --- | --- |
| Random schema-valid | 0.375 ± 0.000 |
| Property-based | 0.275 ± 0.056 |
| Boundary/negative | 0.500 ± 0.000 |
| Stateful | 0.500 ± 0.000 |
| All combined | 0.525 ± 0.056 |

Source: `held-out/discovery-20261225T133443.389448Z/recall.md` and `detections.jsonl`.

Seeds that detected each defect, with the mean request number of the first detection in brackets:

| Defect | Category | Random schema-valid | Property-based | Boundary/negative | Stateful | All combined |
| --- | --- | --- | --- | --- | --- | --- |
| LBR-01 | missing_field | 5/5 (449) | 0/5 | 5/5 (520) | 5/5 (6) | 5/5 (468) |
| LBR-02 | wrong_type | 5/5 (445) | 5/5 (3) | 5/5 (516) | 5/5 (84) | 5/5 (11) |
| LBR-03 | invalid_input_accepted | 0/5 | 1/5 (615) | 5/5 (554) | 1/5 (1,926) | 5/5 (515) |
| LBR-04 | wrong_content_type | 5/5 (674) | 5/5 (9) | 5/5 (136) | 5/5 (73) | 5/5 (1) |
| LBR-05 | inconsistent_update | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| LBR-06 | wrong_delete_behavior | 0/5 | 0/5 | 0/5 | 5/5 (111) | 5/5 (861) |
| LBR-07 | stateful_inconsistency | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| LBR-08 | latency_regression | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |

Source: `held-out/discovery-20261225T133443.389448Z/detections.jsonl`. Seconds to first detection are the `seconds_to_*`
metrics in `summary.json`.

### False-positive candidates

Original count: 84 candidates in discovery, 130 over all suites. Adjusted count: **0 true false
positives**.

| Approach | Original candidates, 5 seeds | True false positives (adjusted) | Spec ambiguity | Real unseeded violation | Consequence of a seeded defect, not credited |
| --- | --- | --- | --- | --- | --- |
| Random schema-valid | 10 | 0 | 10 | 0 | 0 |
| Property-based | 18 | 0 | 10 | 8 | 0 |
| Boundary/negative | 13 | 0 | 5 | 8 | 0 |
| Stateful | 19 | 0 | 10 | 4 | 5 |
| All combined | 24 | 0 | 10 | 9 | 5 |
| Discovery total | 84 | 0 | 45 | 29 | 10 |
| Stateful suite | 37 | 0 | 20 | 12 | 5 |
| Minimization suite | 9 | 0 | 5 | 4 | 0 |
| All suites | 130 | 0 | 70 | 45 | 15 |

All candidates are on held-out. Dev had none. The rows are failure groups per run, so one cause
counts again for each approach and seed.

- **Spec ambiguity.** The API refuses `480.0` where the schema says integer, or refuses a booking
  that would end after closing time. JSON Schema accepts `480.0` as an integer. The closing rule
  is in the API's README but not in its spec.
- **Real unseeded violation.** A request body that cannot be decoded gets a 400 without the
  documented `message` field. Nobody seeded this.
- **Consequence of a seeded defect, not credited.** A read returns 404 for a reservation that a 201
  had just created. LBR-07 causes it, but its marker is on the create response and not on the read.

The last two are correct findings, so they are not false positives (D-log-81). The headline keeps the
scoring rule that was fixed before the run, and recall does not credit LBR-07 for them.

Sources: `fp_labels_proposed.csv`, and `false_positive_candidates.jsonl` in each held-out suite.

## Discovery: dev

**Caveat (D-log-36).** The engine was changed in response to dev results, and markers in dev output
were read during that work. These figures are tuned and do not estimate performance on an unseen
API. Do not merge them with the held-out figures.

Fourteen defects.

| Approach | Recall | Defects found | Requests used | Range | Total time (s) | Unmarked groups per run |
| --- | --- | --- | --- | --- | --- | --- |
| Manual baseline | 0.214 ± 0.000 | 3.0 ± 0.0 | 75 ± 0 | 75–75 | 4.3 ± 0.1 | 0.0 ± 0.0 |
| Random schema-valid | 0.443 ± 0.060 | 6.2 ± 0.8 | 2,000 ± 0 | 2,000–2,000 | 30.9 ± 1.0 | 0.0 ± 0.0 |
| Property-based | 0.371 ± 0.093 | 5.2 ± 1.3 | 1,428 ± 36 | 1,390–1,479 | 25.5 ± 1.5 | 0.0 ± 0.0 |
| Boundary/negative | 0.457 ± 0.039 | 6.4 ± 0.5 | 1,068 ± 22 | 1,041–1,096 | 18.9 ± 0.9 | 0.0 ± 0.0 |
| Stateful | 0.543 ± 0.096 | 7.6 ± 1.3 | 1,999 ± 2 | 1,995–2,000 | 37.9 ± 2.1 | 0.0 ± 0.0 |
| All combined | 0.614 ± 0.039 | 8.6 ± 0.5 | 1,871 ± 83 | 1,771–1,997 | 32.3 ± 2.7 | 0.0 ± 0.0 |

Source: `dev/discovery-20261225T130513.011904Z/summary.json`. Ranges are from `trials.jsonl` in the same folder.

**View 1: vs manual baseline, first 75 requests.** The manual suite sends 75 requests in every seed
and sets the count.

| Approach | Recall at the common count |
| --- | --- |
| Manual baseline | 0.214 ± 0.000 |
| Random schema-valid | 0.000 ± 0.000 |
| Property-based | 0.029 ± 0.039 |
| Boundary/negative | 0.000 ± 0.000 |
| Stateful | 0.143 ± 0.051 |
| All combined | 0.286 ± 0.000 |

**View 2: automated approaches only.** The count is the smallest number of requests that any of the
five automated approaches sent: 1,061, 1,041, 1,096, 1,082, 1,058 for seeds 1–5.

| Approach | Recall at the common count |
| --- | --- |
| Random schema-valid | 0.371 ± 0.060 |
| Property-based | 0.371 ± 0.093 |
| Boundary/negative | 0.457 ± 0.039 |
| Stateful | 0.414 ± 0.106 |
| All combined | 0.529 ± 0.081 |

Source for both views: `dev/discovery-20261225T130513.011904Z/detections.jsonl`. View 1 is also in `recall.md`. View 2
applies the harness function `recall_at_common_requests` to the same rows without `manual`.

Seeds that detected each defect, with the mean request number of the first detection in brackets:

| Defect | Category | Manual baseline | Random schema-valid | Property-based | Boundary/negative | Stateful | All combined |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BKS-01 | boundary_5xx | 0/5 | 5/5 (350) | 3/5 (272) | 5/5 (508) | 0/5 | 5/5 (625) |
| BKS-02 | missing_field | 0/5 | 5/5 (707) | 2/5 (498) | 5/5 (653) | 4/5 (194) | 5/5 (4) |
| BKS-03 | wrong_type | 0/5 | 4/5 (741) | 3/5 (172) | 5/5 (542) | 2/5 (344) | 5/5 (8) |
| BKS-04 | invalid_input_accepted | 5/5 (17) | 0/5 | 3/5 (716) | 5/5 (366) | 2/5 (276) | 5/5 (575) |
| BKS-05 | inconsistent_update | 0/5 | 0/5 | 1/5 (739) | 0/5 | 0/5 | 0/5 |
| BKS-06 | wrong_delete_behavior | 5/5 (74) | 0/5 | 0/5 | 0/5 | 4/5 (926) | 0/5 |
| BKS-07 | wrong_documented_status | 0/5 | 0/5 | 1/5 (388) | 0/5 | 3/5 (1,489) | 3/5 (1,208) |
| BKS-08 | auth_inconsistency | 0/5 | 2/5 (846) | 0/5 | 0/5 | 5/5 (95) | 5/5 (1,078) |
| BKS-09 | broken_pagination | 5/5 (9) | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| BKS-10 | stateful_inconsistency | 0/5 | 0/5 | 0/5 | 0/5 | 5/5 (663) | 0/5 |
| BKS-11 | wrong_content_type | 0/5 | 5/5 (717) | 3/5 (571) | 5/5 (544) | 5/5 (2) | 5/5 (12) |
| BKS-12 | latency_regression | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| BKS-14 | boundary_5xx | 0/5 | 5/5 (472) | 5/5 (142) | 2/5 (130) | 3/5 (787) | 5/5 (424) |
| BKS-15 | extra_response_field | 0/5 | 5/5 (1,350) | 5/5 (315) | 5/5 (358) | 5/5 (552) | 5/5 (22) |

Source: `dev/discovery-20261225T130513.011904Z/detections.jsonl`.

## Minimization

| Metric | Held-out | Dev |
| --- | --- | --- |
| Failure groups on the create operation, 5 seeds | 11 | 13 |
| Groups minimized | 4 | 13 |
| JSON bytes reduction, % | 12.3 ± 15.2 (n=3) | 47.5 ± 22.2 |
| Node count reduction, % | 0.0 ± 0.0 (n=3) | 32.5 ± 20.2 |
| String length reduction, % | 15.3 ± 15.6 (n=3) | 77.0 ± 31.3 |
| Original to minimized response, s | 0.41 ± 0.02 (n=3) | 0.44 ± 0.07 |
| Replay success on a fresh fixture, mean of seeds | 0.833 ± 0.289 (n=3) | 1.000 ± 0.000 |
| Successful replays by the harness rule, all seeds | 9 of 12 | 39 of 39 |
| Replays that the CLI itself confirmed (exit 1) | 0 of 12 | 36 of 39 |
| Requests used | 62 ± 3 | 132 ± 63 |

Reductions are means over the minimized groups of a seed, then over seeds that had any. The harness counts a
replay as successful when the same check fails again with the same marker. The CLI's own verdict is
lower because of the defect in note 4. The held-out column rests on four minimized groups, and none of them is a seeded defect. Shrink attempts and
isolated shrink time are not exposed by the CLI, so they are not reported.

Sources: `held-out/minimization-20261225T134606.430105Z/` and `dev/minimization-20261225T131750.279967Z/`, `summary.json` and `minimization.jsonl`.

## Stateful

Recall here covers only the stateful defects: LBR-05, LBR-06 and LBR-07 on held-out, and BKS-05,
BKS-06, BKS-09 and BKS-10 on dev.

Held-out:

| Metric | Independent | Stateful |
| --- | --- | --- |
| Recall on stateful defects | 0.000 ± 0.000 | 0.333 ± 0.000 |
| Requests used | 775 ± 23 | 2,000 ± 1 |
| Recall at the common count | 0.000 ± 0.000 | 0.333 ± 0.000 |
| Common count | 775 ± 23 | 775 ± 23 |
| Sequences | 0.0 ± 0.0 | 284.2 ± 5.4 |
| Unique adjacent operation pairs | 0.0 ± 0.0 | 52.6 ± 3.0 |
| Declared link coverage | 0.00 ± 0.00 | 0.84 ± 0.09 |
| Findings labelled deterministic | – | 0.00 ± 0.00 |
| Engine time per request, ms | 17.46 ± 1.98 | 18.61 ± 2.13 |

Dev:

| Metric | Independent | Stateful |
| --- | --- | --- |
| Recall on stateful defects | 0.000 ± 0.000 | 0.450 ± 0.112 |
| Requests used | 1,052 ± 8 | 1,999 ± 2 |
| Recall at the common count | 0.000 ± 0.000 | 0.250 ± 0.177 |
| Common count | 1,052 ± 8 | 1,052 ± 8 |
| Sequences | 0.0 ± 0.0 | 288.8 ± 6.6 |
| Unique adjacent operation pairs | 0.0 ± 0.0 | 42.8 ± 2.0 |
| Declared link coverage | 0.00 ± 0.00 | 1.00 ± 0.00 |
| Findings labelled deterministic | – | 1.00 ± 0.00 |
| Engine time per request, ms | 16.95 ± 0.76 | 17.27 ± 0.35 |

Stateful runs found one of the three held-out defects, LBR-06, in every seed. On dev they found
BKS-10 in five seeds and BKS-06 in four. Independent testing found none on either set. The two
approaches cost about the same time per request.

These runs repeat the stateful approach from discovery with the same seeds and settings. They are
not independent evidence.

Sources: `held-out/stateful-20261225T134647.829262Z/` and `dev/stateful-20261225T131943.905663Z/`, `summary.json` and `detections.jsonl`.

## Regression

Labelled requests on the correct app, compared with the defective app and with a correct app whose
health route is 75 ms slower. Every seed gave the same counts.

| Set | Comparison | TP | FN | FP | Volatile false alarms, literal | Volatile false alarms, normalized |
| --- | --- | --- | --- | --- | --- | --- |
| held-out | defective | 2 | 0 | 0 | 25 | 0 |
| held-out | latency-injected | 1 | 0 | 0 | 25 | 0 |
| dev | defective | 3 | 0 | 0 | 25 | 0 |
| dev | latency-injected | 1 | 0 | 0 | 25 | 0 |

Each run compared 25 health samples with a volatile UUID. A literal comparison flagged all 25, and
the normalized comparison none. The label sets are small: three operations on dev, two on held-out
and one latency change on each.

Sources: `held-out/regression-20261225T135138.335402Z/summary.json` and `dev/regression-20261225T132440.940955Z/summary.json`.

## Diff (oasdiff + our mapping)

The change detection is oasdiff's. API Sentinel maps its output to a breaking or non-breaking
decision.

| Set | Pairs | TP | FN | FP | Precision | Recall | Accuracy |
| --- | --- | --- | --- | --- | --- | --- | --- |
| held-out | 2 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| dev | 37 | 17 | 2 | 0 | 1.000 | 0.895 | 0.946 |

Both dev misses are pairs that the dataset marks as ambiguous: a changed request default
(`32-request-default-changed`) and an added 429 response (`33-throttling-status-added`). Direction
was correct wherever it was scored. The held-out set has only two pairs, so its perfect score means
little. The result is the same for every seed because nothing here is random.

Sources: `held-out/diff-20261225T135303.382564Z/` and `dev/diff-20261225T132556.371207Z/`, `summary.json` and `diff.jsonl`.

## Performance and memory (N=3)

Dev app, `GET /health`, 2,000 requests per trial and a limit of 200 requests per second.

| Concurrency | Requests/s | p95 on `/health`, ms | Engine time, s | CLI peak RSS, MB |
| --- | --- | --- | --- | --- |
| 1 | 189.5 ± 1.9 | 1.53 ± 0.17 | 10.55 ± 0.10 | 152.9 ± 0.2 |
| 4 | 187.1 ± 4.5 | 2.64 ± 1.94 | 10.69 ± 0.26 | 153.1 ± 0.1 |
| 16 | 187.7 ± 1.1 | 1.65 ± 0.13 | 10.66 ± 0.06 | 153.7 ± 0.0 |

| Measure | Mean ± std, N=3 |
| --- | --- |
| Positive case generation, cases/s | 887 ± 59 |
| Raw httpx loop, 2,000 requests, s | 2.69 ± 0.06 |
| Engine, same requests, s | 10.55 ± 0.10 |
| Difference, orchestration and pacing together, s | 7.86 ± 0.05 |
| Engine with SQLite persistence, s | 18.77 ± 1.42 |
| Added by persistence, engine time, s | 8.21 ± 1.52 |
| CLI peak RSS with persistence, MB | 178.8 ± 0.1 |
| Report export of the saved run, s | 1.26 ± 0.06 |

- Throughput sits just under the configured limit at every concurrency. It shows that the limit
  holds, not how fast the engine can go.
- The engine-to-httpx difference includes waiting for that limit. The run does not separate it from
  orchestration cost.
- The p95 at concurrency 4 varies widely over the three trials.

Source: `dev/perf-20261225T132952.180433Z/summary.json`.

**Worker memory.** Peak RSS was 207.1 ± 0.3 MB over three trials of 2,042 cases each on the defective
bookstore. The three trials use one seed. Source: `memory/trial-1.json` to `trial-3.json`.

## Petstore smoke

One run against the Petstore container on `127.0.0.1`: 450 cases of at most 500, 19 of 19
operations reached, 40 of 64 documented statuses seen, and 33 failure groups. Petstore has no seeded
defects, and these groups were not reviewed, so they give neither recall nor precision. Nine
operations need credentials that were not configured, and their behaviour behind authentication was
not tested. Sources: `petstore/run.json`, `petstore/run.md` and `logs/petstore.log`.

## Limitations

- Both APIs are small demos with seeded defects. Seeded defects may be easier or harder to find than
  real ones. Eight held-out defects give coarse recall steps of 0.125.
- The dev figures are tuned. The held-out set is one API.
- Five seeds on one machine. Zero deviation means that five seeds agreed, not that the figure is
  certain.
- The common-count view cuts finished runs. An approach configured for that budget could have chosen
  other inputs.
- The approaches differ in when they reach each operation, so early counts favour those that start
  with examples. Random testing sends one operation after another, starting with `/health`, and finds nothing
  in the first 75 requests.
- The manual baseline exists only for dev and has one author.
- Credit follows one marker header per response. The notes describe credits it misplaces or misses.
- The false-positive labels were proposed by the same assistant that wrote this report, and were
  reviewed by sampling.
- LBR-06 was never labelled deterministic. Replays run against the same live app, whose state the
  first run had already changed, so the reproduction label can be wrong for stateful defects (note 3).
- Performance was measured on one trivial route, over loopback, on a desktop with other programs
  running (`logs/preflight.log`).

## What the numbers support

- On the held-out API, combining the phases found more defects than any single approach within the
  same ceiling: 5 of 8, against 4.2 ± 0.4 for stateful and 4 for boundary/negative.
- Most of that lead goes away at an equal request count (0.525 against 0.500).
- Sequences are needed for some defects. LBR-06 was found only by the approaches that send them.
- The combined run is not a superset of its parts. On dev, only the stateful approach was credited
  with BKS-10, and only the manual suite found BKS-09.
- The manual suite was efficient on dev. In the first 75 requests only all combined scored higher
  (0.286 against 0.214).
- Functional discovery did not find the latency defects. The regression comparison did detect an
  injected delay.

The data does not support claims about other APIs, about precision, or about speed against other
tools.

## Notes

Unexpected findings. Nothing was rerun or changed because of them.

1. **LBR-07 is found but not credited.** In all 10 stateful and combined held-out discovery runs the
   tool reported that a created reservation could not be read back, and LBR-07 caused it. Crediting
   it would add one defect to each of those runs. The headline keeps the rule that was fixed before
   the run. (`fp_labels_proposed.csv`)
2. **The dev marker is misplaced in some groups.** When one response shows two defects, only one is
   named. All five combined dev runs reported a deleted book as still present, which is BKS-06, but
   the response carried BKS-11. One property-based run (seed 2) was credited with BKS-05 for a
   missing author, which is BKS-02. That swap leaves its recall unchanged.
   (`dev/discovery-20261225T130513.011904Z/seed-*/*/run.json` and `run.corpus.json`)
3. **LBR-06 was never labelled deterministic.** Replays run against the same live app, which still
   holds the reservation that LBR-06 failed to delete. In the stateful runs of seeds 1, 3 and 4 the
   replayed booking conflicted with it, triggered LBR-07 and was not stored. The other two seeds were
   not traced. (`held-out/stateful-20261225T134647.829262Z/seed-*/stateful/run.corpus.json`)
4. **R-33, a defect in API Sentinel: replay denies failures that did recur.** When a generated case fails
   `positive_data_acceptance` or `negative_data_rejection`, the replay fails the same check but
   records an empty message (`src/api_sentinel/engine/checks.py:173`). The comparison includes the
   message, so it never matches. In this run 93 failure groups were labelled `not_reproduced` for
   these two checks. `api-sentinel replay` also exited 0 with "did not recur" for 12 minimized cases
   that failed the same check again. Recall is not affected.
   Fixed after the benchmark (R-33); the run was not repeated,
   so the figures above reflect the tool before the fix.
   (`seed-*/*/run.json`, and `seed-*/replay-*/` in both minimization folders)
5. **R-34: one minimized held-out case does not replay.** Its body is stored with a Unicode replacement
   character, so the original bytes are lost, and the replay got a different 400. This accounts for all 3 failed replays
   of 12. (`held-out/minimization-20261225T134606.430105Z/minimization.jsonl`, seed 1)
   Fixed after the benchmark (R-34); the run was not repeated,
   so the figures above reflect the tool before the fix.
6. **Persistence is expensive.** Saving a run added 8.21 ± 1.52 s per 2,000 requests, about 4 ms
   each. (`dev/perf-20261225T132952.180433Z/summary.json`)
7. **Petstore needed retries at start-up.** The first requests for its spec were reset while the
   container started. The test run began after that. (`logs/petstore.log`)
