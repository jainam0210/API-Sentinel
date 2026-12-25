# Superseded runs from before Step 7

**Do not quote any figure from this folder.** These are dev and smoke runs, kept as history.

- The 14 run directories date from 2026-12-23 and used one seed each. Twelve are smokes with a
  48-request ceiling. All of them record `tracked_worktree_dirty: true` in `env.json`, so no
  figure can be tied to a commit.
- `discovery-20261223T064034.598547Z` is incomplete: see its `errors.jsonl`.
- `step2m-worker-rss.json` and `step3a-worker-rss.json` are single memory trials that do not
  record a commit or the state of the worktree.

Paths recorded inside the files still name `bench/results/raw/`, where the runs were written.
In Step 9 the home directory in the `commands.jsonl` files was replaced with `~`. Nothing else
in the runs was changed.
The final runs come from `scripts/bench_final.sh`. See [bench/README.md](../../../README.md).
