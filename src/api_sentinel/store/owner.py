"""Which process is running a run, so that starting a server never ends someone else's."""

import hashlib
import json
import os
import platform
import subprocess
from contextlib import suppress
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

# A process on this host is checked directly. One in another container cannot be seen, so
# its run counts as abandoned after this long without a heartbeat.
STALE_AFTER = timedelta(minutes=5)
BEAT_SECONDS = 10.0


def read(path: str) -> str:
    with suppress(OSError):
        return Path(path).read_text().strip()
    return ""


@cache
def host() -> str:
    """This boot of this machine and its process namespace. PIDs mean nothing outside it."""
    space = ""
    with suppress(OSError):
        space = os.readlink("/proc/self/ns/pid")
    parts = (platform.node(), read("/proc/sys/kernel/random/boot_id"), space)
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def started(pid: int) -> str | None:
    """When a process started, or None if it has ended. A reused PID has a later start."""
    if Path("/proc/self/stat").exists():
        # The command name may hold spaces and brackets, so fields are counted after it.
        fields = read(f"/proc/{pid}/stat").rpartition(")")[2].split()
        return fields[19] if len(fields) > 19 and fields[0] not in ("Z", "X") else None
    try:
        shown = subprocess.run(
            ["ps", "-o", "stat=,lstart=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout.split(None, 1)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return shown[1].strip() if len(shown) == 2 and not shown[0].startswith("Z") else None


@cache
def describe(pid: int) -> str:
    return json.dumps({"host": host(), "pid": pid, "started": started(pid)}, sort_keys=True)


def current() -> str:
    return describe(os.getpid())


def gone(owner: str | None, heartbeat: datetime | None, at: datetime) -> bool:
    """Whether the process that owned a run has ended."""
    try:
        data = json.loads(owner or "")
        same_host, pid, start = data["host"] == host(), int(data["pid"]), data["started"]
    except (ValueError, KeyError, TypeError):
        return True  # Stored before runs had owners.
    if same_host:
        return start is None or started(pid) != start
    return heartbeat is None or at - heartbeat > STALE_AFTER
