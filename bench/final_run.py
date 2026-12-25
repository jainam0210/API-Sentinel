"""Preflight checks and the output index for scripts/bench_final.sh."""

import argparse
import hashlib
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil

from bench.bench_io import is_clean, read_json, worktree, write_json

BUSY_PERCENT = 50
SECOND_HELD_OUT = "second-held-out.json"


def cpu_users(interval: float = 1.0) -> list[tuple[float, int, str]]:
    """CPU percent of one core per process over the interval, busiest first."""
    processes = []
    for process in psutil.process_iter():
        try:
            process.cpu_percent()
            processes.append(process)
        except psutil.Error:
            continue
    time.sleep(interval)
    usage = []
    for process in processes:
        try:
            if process.pid != psutil.Process().pid:
                usage.append((process.cpu_percent(), process.pid, process.name()))
        except psutil.Error:
            continue
    return sorted(usage, reverse=True)


def check_cpu() -> int:
    # Names only. A command line can hold a credential.
    top = cpu_users()[:5]
    print("Top CPU processes (percent of one core):")
    for percent, pid, name in top:
        print(f"  {percent:6.1f}  {pid:>8}  {name}")
    if top and top[0][0] > BUSY_PERCENT:
        print(f"A process uses more than {BUSY_PERCENT}% CPU. Stop it and try again.")
        return 1
    return 0


def check_tree(dry_run: bool) -> int:
    tree = worktree()
    print(f"git sha: {tree['git_sha']}")
    if is_clean(tree):
        print("worktree: clean")
        return 0
    print("worktree: DIRTY (changed or untracked files)")
    return 0 if dry_run else 1


def write_second_held_out(directory: Path, reason: str, sha: str, earlier: list[str]) -> int:
    """Record that the one-run rule was overridden. The index repeats this."""
    write_json(
        directory / SECOND_HELD_OUT,
        {
            "reason": reason,
            "allowed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "git_sha": sha,
            "earlier_evidence": earlier,
        },
    )
    return 0


def write_index(directory: Path, sha: str, dry_run: bool) -> int:
    """List every output file. Nothing may be written to the directory afterwards."""
    tree = worktree()
    steps: list[dict[str, Any]] = []
    for line in (directory / "steps.tsv").read_text(encoding="utf-8").splitlines():
        name, code = line.split("\t")
        steps.append({"name": name, "exit_code": int(code)})
    unchanged = tree["git_sha"] == sha and is_clean(tree)
    publishable = not dry_run and unchanged and not any(step["exit_code"] for step in steps)
    index = directory / "index.json"
    second = directory / SECOND_HELD_OUT
    files = [
        {
            "path": path.relative_to(directory).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path != index
    ]
    write_json(
        index,
        tree
        | {
            "git_sha_at_start": sha,
            "dry_run": dry_run,
            "publishable": publishable,
            "second_held_out": read_json(second) if second.is_file() else None,
            "steps": steps,
            "files": files,
        },
    )
    print(f"{index}: {len(files)} files, publishable: {str(publishable).lower()}")
    return 0 if dry_run or unchanged else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("cpu")
    tree = commands.add_parser("tree")
    index = commands.add_parser("index")
    second = commands.add_parser("second-held-out")
    second.add_argument("directory", type=Path)
    second.add_argument("earlier", nargs="*")
    second.add_argument("--reason", required=True)
    second.add_argument("--git-sha", required=True)
    index.add_argument("directory", type=Path)
    index.add_argument("--git-sha", required=True)
    for command in (tree, index):
        command.add_argument("--dry-run", action="store_true")
    options = parser.parse_args()
    if options.command == "cpu":
        return check_cpu()
    if options.command == "tree":
        return check_tree(options.dry_run)
    if options.command == "second-held-out":
        return write_second_held_out(
            options.directory, options.reason, options.git_sha, options.earlier
        )
    return write_index(options.directory, options.git_sha, options.dry_run)


if __name__ == "__main__":
    sys.exit(main())
