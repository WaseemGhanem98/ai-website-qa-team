"""Qualify a local systemd scope with disposable canaries and mock Cart tests only."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CGROUP_ROOT = Path("/sys/fs/cgroup")
OFFLINE_TESTS = (
    "tests/control_plane/test_first_model_policy.py",
    "tests/control_plane/test_mock_broker.py",
    "tests/integration/test_isolated_mock_broker.py",
    "tests/harnesses/test_first_model_smoke.py",
)


def scope_command(unit: str, seconds: int, command: list[str]) -> list[str]:
    return [
        "/usr/bin/systemd-run",
        "--user",
        "--scope",
        "--collect",
        "--quiet",
        f"--unit={unit}",
        f"--property=RuntimeMaxSec={seconds}s",
        "--property=TimeoutStopSec=2s",
        "--property=KillMode=control-group",
        "--property=SendSIGKILL=yes",
        "--property=TasksMax=256",
        "--property=MemoryMax=2G",
        "--property=CPUQuota=100%",
        "/usr/bin/env",
        "-i",
        f"HOME={Path.home()}",
        "PATH=/usr/bin:/bin",
        "LANG=C.UTF-8",
        *command,
    ]


def accepted_junit(report: Path) -> int:
    cases = ElementTree.parse(report).findall(".//testcase")  # noqa: S314 (local pytest report)
    if not cases:
        raise RuntimeError("offline_acceptance_empty")
    if any(
        case.find(outcome) is not None
        for case in cases
        for outcome in ("skipped", "failure", "error")
    ):
        raise RuntimeError("offline_acceptance_nonpassing")
    return len(cases)


def cgroup(pid: int) -> str:
    return next(
        line.removeprefix("0::")
        for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines()
        if line.startswith("0::")
    )


def checked_scope(unit: str) -> Path:
    group = CGROUP_ROOT / cgroup(os.getpid()).lstrip("/")
    if group.name != unit:
        raise RuntimeError("offline_scope_missing")
    for name, expected in {
        "memory.max": "2147483648",
        "pids.max": "256",
        "cpu.max": "100000 100000",
    }.items():
        if (group / name).read_text().strip() != expected:
            raise RuntimeError(f"offline_scope_limit_mismatch:{name}")
    label = Path("/proc/self/attr/current").read_text().strip()
    print(f"Scope quotas verified under {label}", flush=True)
    return group


def process_stat(pid: int) -> tuple[str, str] | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return None
    fields = stat.rpartition(")")[2].split()
    return (fields[0], fields[19])


def deadline_canary(group: Path, receipt: Path) -> None:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    # SIG_IGN survives exec. This child uses its own session but inherits the cgroup.
    child = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", "import time; time.sleep(60)"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
    )
    if os.getsid(child.pid) == os.getsid(0) or cgroup(child.pid) != cgroup(os.getpid()):
        child.kill()
        child.wait()
        raise RuntimeError("offline_detached_canary_scope_mismatch")
    processes = {}
    for pid in (os.getpid(), child.pid):
        stat = process_stat(pid)
        if stat is None:
            raise RuntimeError("offline_canary_not_running")
        processes[pid] = stat[1]
    receipt.write_text(json.dumps({"group": str(group), "processes": processes}))
    sleep(60)


def require_empty_scope(receipt: Path) -> None:
    data = json.loads(receipt.read_text())
    group = Path(data["group"])
    deadline = monotonic() + 5
    while True:
        cgroup_events = group / "cgroup.events"
        try:
            populated = "populated 1" in cgroup_events.read_text().splitlines()
        except FileNotFoundError:
            populated = False
        alive = False
        for pid, start in data["processes"].items():
            stat = process_stat(int(pid))
            if stat is not None and stat[1] == start and stat[0] not in {"Z", "X"}:
                alive = True
        if not populated and not alive:
            return
        if monotonic() >= deadline:
            raise RuntimeError("offline_scope_not_empty")
        sleep(0.05)


def run_scope(mode: str, directory: Path, seconds: int) -> int:
    unit = f"qa-offline-{uuid4().hex}.scope"
    manager_env = {"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    launch = scope_command(
        unit, seconds, [sys.executable, "-I", __file__, mode, unit, str(directory)]
    )
    try:
        result = subprocess.run(
            launch, check=False, timeout=seconds + 10, env=manager_env, cwd=ROOT
        )
        expected = -signal.SIGKILL if mode == "--canary" else 0
        if result.returncode != expected:
            raise RuntimeError(f"offline_scope_exit:{mode}:{result.returncode}")
        require_empty_scope(directory / "scope.json")
        return result.returncode
    finally:
        subprocess.run(
            ["/usr/bin/systemctl", "--user", "stop", unit],
            check=False,
            timeout=10,
            env=manager_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def main() -> None:
    if len(sys.argv) == 4 and sys.argv[1] in {"--canary", "--suite"}:
        mode, unit, raw_directory = sys.argv[1:]
        group = checked_scope(unit)
        directory = Path(raw_directory)
        receipt = directory / "scope.json"
        if mode == "--canary":
            deadline_canary(group, receipt)
            raise RuntimeError("offline_canary_outlived_deadline")
        receipt.write_text(json.dumps({"group": str(group), "processes": {}}))
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-ra",
                "--junitxml",
                str(directory / "junit.xml"),
                *OFFLINE_TESTS,
            ],
        )
    if len(sys.argv) != 1:
        raise SystemExit("usage: python -m scripts.offline_scope_preflight")
    with TemporaryDirectory(prefix="qa-offline-scope-") as scratch:
        directory = Path(scratch)
        try:
            run_scope("--canary", directory, 4)
            (directory / "scope.json").unlink()
            print(
                "Manager deadline stopped the scope and its detached, TERM-ignoring child.",
                flush=True,
            )
            run_scope("--suite", directory, 180)
            count = accepted_junit(directory / "junit.xml")
        except (OSError, RuntimeError, subprocess.TimeoutExpired, ElementTree.ParseError) as error:
            raise SystemExit(f"Offline scope preflight failed: {error}") from None
        print(f"Offline scope preflight passed with {count} tests and no skips.")


if __name__ == "__main__":
    main()
