"""Run the pinned oasdiff subprocess against local, safely loaded documents."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import yaml

from api_sentinel.contracts.results import DiffRequest, SpecDiffReport

from .model import Source, normalize

VERSION = "1.46.0"


class DiffError(RuntimeError):
    pass


def binary() -> str:
    path = os.getenv("API_SENTINEL_OASDIFF") or shutil.which("oasdiff")
    if path is None and Path(".bin/oasdiff").is_file():
        path = ".bin/oasdiff"
    if path is None:
        raise DiffError("oasdiff is unavailable. Install it with scripts/install_oasdiff.sh.")
    return str(Path(path).resolve())


def invoke(executable: str, directory: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            [executable, *args],
            cwd=directory,
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
            env={
                key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL"}
            },
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DiffError(f"oasdiff execution failed ({type(exc).__name__})") from None
    if result.returncode:
        raise DiffError(f"oasdiff could not process the specifications (exit {result.returncode})")
    return result.stdout


def run(
    request: DiffRequest,
    old: dict[str, Any],
    new: dict[str, Any],
    *,
    executable: str | None = None,
) -> SpecDiffReport:
    exe = str(Path(executable).resolve()) if executable else binary()
    with TemporaryDirectory(prefix="api-sentinel-diff-") as temporary:
        directory = Path(temporary)
        version = invoke(exe, directory, "--version").strip()
        if version != f"oasdiff version {VERSION}":
            raise DiffError(f"oasdiff {VERSION} is required")
        # Compare what the documents say. Masking both sides first would hide a change, so
        # only the report is masked. The directory is private to this user and removed.
        serialized = [yaml.safe_dump(doc, sort_keys=True, allow_unicode=True) for doc in (old, new)]
        for filename, spec in zip(("old.yaml", "new.yaml"), serialized, strict=True):
            (directory / filename).write_text(spec, encoding="utf-8")
        args = (
            "old.yaml",
            "new.yaml",
            "-f",
            "json",
            "--allow-external-refs=false",
            "--fetch=false",
        )
        results: dict[tuple[str, ...], dict[str, Any]] = {}
        try:
            for command in ("changelog", "breaking"):
                output = json.loads(invoke(exe, directory, command, *args) or "null")
                if output is None:
                    continue
                if not isinstance(output, list):
                    raise TypeError("Expected a change list")
                for item in output:
                    key = tuple(
                        str(item.get(field, ""))
                        for field in ("id", "path", "operation", "text", "fingerprint")
                    )
                    results[key] = item
            base = Source.parse(old, serialized[0])
            revision = Source.parse(new, serialized[1])
            changes = [normalize(item, base, revision) for item in results.values()]
        except (KeyError, TypeError, ValueError) as exc:
            raise DiffError(f"Invalid oasdiff output ({type(exc).__name__})") from None
    return SpecDiffReport(
        id=uuid4().hex,
        project_id=request.project_id,
        old_version_id=request.old_version_id,
        new_version_id=request.new_version_id,
        oasdiff_version=VERSION,
        changes=changes,
    )
