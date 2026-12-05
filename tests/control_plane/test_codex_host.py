"""The Linux test host's launcher, checked with a stub `docker` that prints its arguments."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "codex_host.sh"


def docker_argv(tmp_path: Path, *args: str) -> list[str]:
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    docker.chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT), *args],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        check=True,
        text=True,
    )
    return result.stdout.splitlines()


@pytest.mark.parametrize("mode", ["test", "shell"])
def test_the_host_reaps_orphaned_processes_under_its_pid_limit(tmp_path, mode):
    # Without an init process, pytest is PID 1. Browser helpers that outlive their parent become
    # zombies it never reaps, and they count against --pids-limit until fork fails: the full
    # suite on arm64 gave 92 failures, mostly BlockingIOError, at 512 with no --init.
    argv = docker_argv(tmp_path, mode)
    run = argv[: argv.index("qa-codex-host:0.153.0")]
    assert "--init" in run
    # Seven concurrent browsers (the width-7 dry run) need more than 512 tasks; 1,024 passed and
    # 512 failed on arm64. The limit stays a bounded ceiling.
    limit = int(run[run.index("--pids-limit") + 1])
    assert 1024 <= limit <= 4096
