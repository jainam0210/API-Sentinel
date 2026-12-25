"""I-05: the README's demo commands run exactly as written, apart from the two demo ports.

`perf` runs for 30 seconds and `serve` never returns, so those two are parsed, not run.
`serve` stands outside the demo block, because it needs the port that `make dev` uses.
"""

import os
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from time import sleep

import httpx
import pytest
import typer

from api_sentinel.cli import main
from tests.e2e.test_bookstore_flow import bookstore  # noqa: F401 - the defective demo fixture

ROOT = Path(__file__).parents[2]
MARKER = "<!-- readme-test:"
# Commands the README says exit 1. Everything else must exit 0.
FINDINGS = (
    "api-sentinel test demo/specs/v1.yaml --base-url http://127.0.0.1:8081",
    "api-sentinel diff",
    "api-sentinel replay reports/failure.json",
    "api-sentinel replay-sequence",
)
NOT_RUN = ("api-sentinel perf", "api-sentinel serve")


def commands():
    text = (ROOT / "README.md").read_text()
    block = text.split(MARKER, 1)[1].split("```sh\n", 1)[1].split("\n```", 1)[0]
    joined = block.replace("\\\n", " ")
    return [line for line in joined.splitlines() if line.strip() and not line.startswith("#")]


@pytest.fixture
def correct_bookstore(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        with subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "demo.bookstore.app:app", "--fd",
             str(listener.fileno()), "--log-level", "warning", "--no-access-log"],
            pass_fds=(listener.fileno(),),
            env={**os.environ, "DEMO_VARIANT": "correct"},
        ) as demo:  # fmt: skip
            try:
                with httpx.Client(trust_env=False) as client:
                    for _ in range(100):
                        try:
                            if client.get(url + "/health").is_success:
                                break
                        except httpx.ConnectError:
                            pass
                        sleep(0.1)
                    else:
                        pytest.fail("Bookstore did not start")
                yield url
            finally:
                demo.terminate()


@pytest.mark.e2e
def test_readme_demo_commands(bookstore, correct_bookstore, tmp_path):  # noqa: F811
    work = tmp_path / "checkout"
    work.mkdir()
    for name in ("demo", "examples", ".venv", ".bin"):
        (work / name).symlink_to(ROOT / name)
    lines = commands()
    assert sum(line.startswith("api-sentinel ") for line in lines) >= 13
    script = []
    for index, line in enumerate(lines):
        if line.startswith(NOT_RUN):
            continue
        written = line.replace("http://127.0.0.1:8081", bookstore).replace(
            "http://127.0.0.1:8082", correct_bookstore
        )
        script.append(f'{written}\necho "::{index} $?"')
    # The README has to set everything up itself, so nothing here may come from this process.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("BOOK_", "API_SENTINEL")) and k != "VIRTUAL_ENV"
    }
    env["PATH"] = os.pathsep.join(
        item for item in env["PATH"].split(os.pathsep) if not item.endswith((".venv/bin", ".bin"))
    )
    env["API_SENTINEL_DB"] = str(tmp_path / "readme.db")
    result = subprocess.run(
        ["bash", "-c", "\n".join(script)],
        check=False,
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    marks = [line[2:].split() for line in result.stdout.splitlines() if line.startswith("::")]
    exits = {int(index): int(code) for index, code in marks}
    for index, line in enumerate(lines):
        if line.startswith(NOT_RUN):
            continue
        expected = 1 if line.startswith(FINDINGS) else 0
        assert exits[index] == expected, (line, result.stderr[-2000:])


def test_readme_commands_that_are_not_run_parse():
    cli = typer.main.get_command(main.app).commands
    text = (ROOT / "README.md").read_text().replace("\\\n", " ")
    fences = "\n".join(re.findall(r"^```sh\n(.*?)^```", text, re.DOTALL | re.MULTILINE))
    found = re.findall(r"^.*?(api-sentinel (?:perf|serve)\b.*)$", fences, re.MULTILINE)
    long_running = [line for line in found if not line.startswith("#")]
    assert {line.split()[1] for line in long_running} == {"perf", "serve"}
    assert not any(line.startswith("api-sentinel serve") for line in commands())
    for line in long_running:
        _, name, *args = shlex.split(line)
        cli[name].make_context(name, args)  # Raises on an unknown option or a missing argument.


def test_readme_spec_and_config_paths_exist():
    for line in commands():
        for word in line.split():
            if word.startswith(("demo/", "examples/")):
                assert (ROOT / word).is_file(), word
