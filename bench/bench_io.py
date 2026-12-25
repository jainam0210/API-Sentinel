"""Black-box CLI and loopback-fixture support for the benchmark runner."""

import asyncio
import importlib.metadata
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import uuid4

import psutil
import uvicorn
import yaml
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

ROOT = Path(__file__).resolve().parents[1]
PHASES = ("examples", "positive", "negative", "boundary", "stateful", "performance")
CHECKS = (
    "not_a_server_error",
    "status_code_conformance",
    "content_type_conformance",
    "response_schema_conformance",
    "response_headers_conformance",
    "negative_data_rejection",
    "positive_data_acceptance",
)
DEMO_AUTH = {"BENCH_DEMO_KEY": "bookstore-demo-key", "BENCH_DEMO_BEARER": "bookstore-demo-bearer"}


@dataclass(frozen=True)
class Dataset:
    name: str
    spec: Path
    manifest: Path
    minimization_operation: str

    def ids(self, mechanism: str | None = None) -> set[str]:
        return {
            defect["id"]
            for defect in read_yaml(self.manifest)["defects"]
            if defect["variant"] == "defective"
            and (mechanism is None or mechanism == defect["expected_detection_mechanism"])
        }

    def app(self, variant: str) -> ASGIApp:
        if self.name == "dev":
            from demo.bookstore.app import create_app
        else:
            from demo.library.app import create_app

        return create_app(variant, markers=True)


DATASETS = {
    "dev": Dataset(
        "dev",
        ROOT / "demo/specs/v1.yaml",
        ROOT / "demo/bookstore/manifest.yaml",
        "createBook",
    ),
    "held-out": Dataset(
        "held-out",
        ROOT / "demo/library/openapi.yaml",
        ROOT / "demo/library/manifest.yaml",
        "createReservation",
    ),
}


def read_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )


def append_jsonl(path: Path, value: Any) -> None:
    with path.open("a", encoding="utf-8") as stream:
        print(json.dumps(value, sort_keys=True, allow_nan=False), file=stream)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            print(json.dumps(row, sort_keys=True, allow_nan=False), file=stream)


def git(*args: str) -> str:
    # Reading the state must not take the index lock from the owner's own git commands.
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=ROOT, text=True)


def worktree() -> dict[str, Any]:
    return {
        "git_sha": git("rev-parse", "HEAD").strip(),
        "tracked_worktree_dirty": bool(git("diff", "HEAD", "--name-only")),
        "untracked_files": len(git("ls-files", "--others", "--exclude-standard").splitlines()),
    }


def is_clean(tree: dict[str, Any]) -> bool:
    return not tree["tracked_worktree_dirty"] and not tree["untracked_files"]


def environment() -> dict[str, Any]:
    cpu = platform.processor() or platform.machine()
    proc_cpuinfo = Path("/proc/cpuinfo")
    if proc_cpuinfo.is_file():
        for row in proc_cpuinfo.read_text(encoding="utf-8").splitlines():
            name, _, value = row.partition(":")
            if name.strip() == "model name":
                cpu = value.strip()
                break
    return {
        "cpu": cpu,
        "cpu_logical": psutil.cpu_count(),
        "cpu_physical": psutil.cpu_count(logical=False),
        "ram_bytes": psutil.virtual_memory().total,
        "os": platform.platform(),
        "python": sys.version,
        "package_versions": {
            dist.metadata["Name"]: dist.version for dist in importlib.metadata.distributions()
        },
    } | worktree()


@dataclass
class Loopback:
    app: ASGIApp
    budget: int
    dev_auth: bool
    volatile_health: bool = False
    health_delay: float = 0
    url: str = ""
    requests: list[dict[str, Any]] = field(default_factory=list)
    rejected_over_budget: int = 0
    capture_manual_responses: bool = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if len(self.requests) >= self.budget:
            self.rejected_over_budget += 1
            await JSONResponse({"message": "Benchmark request budget exhausted"}, 429)(
                scope, receive, send
            )
            return

        index = len(self.requests) + 1
        path = scope["path"]
        query = scope["query_string"].decode("ascii")
        url_path = scope.get("raw_path", path.encode()).decode("ascii")
        entry: dict[str, Any] = {
            "ordinal": index,
            "method": scope["method"],
            "target": f"{url_path}?{query}" if query else url_path,
            "arrived_at": time.time(),
            "arrived_monotonic": time.monotonic(),
        }
        self.requests.append(entry)

        async def instrument(message: Message) -> None:
            if message["type"] == "http.response.start":
                entry["response_at"] = time.time()
                entry["response_monotonic"] = time.monotonic()
                entry["status"] = message["status"]
                message = dict(
                    message,
                    headers=[*message["headers"], (b"x-bench-request", str(index).encode())],
                )
                if self.capture_manual_responses:
                    entry["response_headers"] = {
                        key.decode("ascii"): value.decode("ascii")
                        for key, value in message["headers"]
                        if key.lower() in {b"x-bench-request", b"x-demo-defect"}
                    }
            await send(message)

        if self.dev_auth and (path == "/books" or path.startswith("/books/")):
            # A catalogue client presents its documented API key. The one
            # run-level auth map also serves routes that require the Bearer token.
            scope = dict(
                scope,
                headers=[
                    (key, value) for key, value in scope["headers"] if key != b"authorization"
                ],
            )
        if self.volatile_health and path == "/health" and scope["method"] == "GET":
            if self.health_delay:
                await asyncio.sleep(self.health_delay)
            await JSONResponse({"status": "ok", "observation_id": str(uuid4())})(
                scope, receive, instrument
            )
        else:
            await self.app(scope, receive, instrument)


@contextmanager
def fixture(
    dataset: Dataset,
    variant: str,
    budget: int,
    *,
    volatile_health: bool = False,
    health_delay: float = 0,
    capture_manual_responses: bool = False,
) -> Iterator[Loopback]:
    app = Loopback(
        dataset.app(variant),
        budget,
        dataset.name == "dev",
        volatile_health,
        health_delay,
        capture_manual_responses=capture_manual_responses,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            app, log_level="warning", access_log=False, ws="none", timeout_graceful_shutdown=1
        )
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        app.url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            if not server.started:
                raise RuntimeError(f"{dataset.name} fixture did not start")
            yield app
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            if thread.is_alive():
                raise RuntimeError(f"{dataset.name} fixture did not stop")


def config(
    path: Path,
    dataset: Dataset,
    seed: int,
    budget: int,
    phases: tuple[str, ...],
    *,
    selected: tuple[str, ...] = (),
    examples: int | None = None,
    concurrency: int = 1,
    rate: int = 100,
) -> None:
    settings: dict[str, dict[str, Any]] = {
        "target": {"allowed_methods": ["GET", "POST", "PATCH", "DELETE"]},
        "selection": {"exclude": ["reset"], "operation_ids": list(selected)},
        "limits": {
            "max_requests_total": budget,
            "max_examples_per_op": examples
            or max(1, min(10000, budget // (8 * max(1, len(phases))))),
            # Room for a slow machine. execute() rejects a run that reaches this limit.
            "max_run_seconds": min(7200, budget // rate + 60),
            "request_timeout_s": 4,
            "rate_limit_rps": rate,
            "concurrency": concurrency,
            "max_stateful_steps": 8,
        },
        "checks": {"enabled": list(CHECKS)},
    }
    if dataset.name == "dev" and selected != ("health",):
        settings["auth"] = {"kind": "headers"}
        settings["auth.values"] = {
            '"X-API-Key"': "env:BENCH_DEMO_KEY",
            "Authorization": "env:BENCH_DEMO_AUTHORIZATION",
        }
    for phase in PHASES:
        settings[f"strategies.{phase}"] = {"enabled": phase in phases}
    sections = [
        "\n".join(
            [f"[{section}]", *(f"{key} = {json.dumps(value)}" for key, value in values.items())]
        )
        for section, values in settings.items()
    ]
    path.write_text(f"seed = {seed}\n\n" + "\n\n".join(sections) + "\n", encoding="utf-8")


def write_cases(path: Path, cases: list[dict[str, Any]]) -> None:
    write_json(path, {"cases": cases})


@dataclass
class Runner:
    output: Path
    scratch: Path
    timeout: int

    def cli(
        self, work: Path, label: str, *args: str, allowed: tuple[int, ...] = (0,)
    ) -> dict[str, Any]:
        executable = shutil.which(
            "api-sentinel",
            path=f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
        )
        if executable is None:
            raise RuntimeError("api-sentinel is unavailable. Run uv sync first.")
        return self.command(work, label, [executable, *args], allowed=allowed)

    def command(
        self,
        work: Path,
        label: str,
        argv: list[str],
        *,
        allowed: tuple[int, ...] = (0,),
        extra_env: dict[str, str] | None = None,
        cwd: Path = ROOT,
    ) -> dict[str, Any]:
        work.mkdir(parents=True, exist_ok=True)
        env = {
            key: value for key, value in os.environ.items() if not key.startswith("API_SENTINEL_")
        }
        env.update(DEMO_AUTH)
        env["BENCH_DEMO_AUTHORIZATION"] = "Bearer " + DEMO_AUTH["BENCH_DEMO_BEARER"]
        database_dir = self.scratch / work.relative_to(self.output)
        database_dir.mkdir(parents=True, exist_ok=True)
        env["API_SENTINEL_DB"] = str(database_dir / "sentinel.db")
        env["NO_COLOR"] = "1"
        env.update(extra_env or {})
        started = time.monotonic()
        peak = 0
        stdout_path = work / f"{label}.stdout"
        stderr_path = work / f"{label}.stderr"
        timed_out = False
        with (
            stdout_path.open("wb") as stdout,
            stderr_path.open("wb") as stderr,
            subprocess.Popen(argv, cwd=cwd, env=env, stdout=stdout, stderr=stderr) as process,
        ):
            details = psutil.Process(process.pid)
            while process.poll() is None:
                with suppress(psutil.NoSuchProcess):
                    peak = max(peak, details.memory_info().rss)
                if time.monotonic() - started > self.timeout:
                    process.kill()
                    process.wait()
                    timed_out = True
                    break
                time.sleep(0.02)
        row = {
            "label": label,
            "directory": str(work.relative_to(self.output)),
            "argv": argv,
            "cwd": str(cwd),
            "seconds": time.monotonic() - started,
            "exit_code": process.returncode,
            "peak_rss_bytes": peak or None,
            "timed_out": timed_out,
        }
        append_jsonl(self.output / "commands.jsonl", row)
        if timed_out:
            raise RuntimeError(f"{label} timed out; see {stderr_path}")
        if process.returncode not in allowed:
            message = stderr_path.read_text(encoding="utf-8").strip()
            raise RuntimeError(f"{label} exited {process.returncode}: {message}")
        return row
