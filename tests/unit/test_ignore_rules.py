import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_run_directories_are_ignored_and_evidence_files_are_not(tmp_path):
    """D-log-52. Checked in a scratch repository that holds only the ignore rules."""
    shutil.copy(ROOT / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    run = "bench/results/raw/discovery-20270101T000000.000000Z"
    ignored = [
        f"{run}/env.json",
        f"{run}/seed-1/stateful/requests.jsonl",
        "bench/results/release/final-20270101T000000Z.tar.zst",
    ]
    kept = [f"{run}.evidence.tar.zst", "bench/results/raw/worker-rss.json"]

    found = subprocess.run(
        ["git", "-c", "core.excludesFile=", "check-ignore", *ignored, *kept],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()

    assert found == ignored
