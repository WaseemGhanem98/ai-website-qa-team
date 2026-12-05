import os
import subprocess
from pathlib import Path

from src.control_plane.isolated_team import detector_sandbox_command


def _triples(command: list[str]) -> list[tuple[str, str, str]]:
    return list(zip(command, command[1:], command[2:], strict=False))


def test_sandbox_does_not_require_x86_only_loader_paths():
    # Ubuntu arm64 (the #5 Docker host) has no /usr/lib64, and its loader is reached through
    # /usr/lib/ld-linux-aarch64.so.1. A hard bind of a missing path makes bubblewrap refuse.
    triples = _triples(detector_sandbox_command())
    assert ("--ro-bind", "/usr/lib64", "/usr/lib64") not in triples
    assert ("--ro-bind-try", "/usr/lib64", "/usr/lib64") in triples
    loader = "/usr/lib/ld-linux-aarch64.so.1"
    assert ("--ro-bind-try", loader, loader) in triples


def test_offline_host_keeps_test_state_off_the_read_only_checkout(tmp_path):
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    docker.chmod(0o755)
    script = Path(__file__).resolve().parents[2] / "scripts" / "codex_host.sh"

    result = subprocess.run(
        ["/bin/bash", str(script), "test", "--collect-only"],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        check=True,
        text=True,
    )

    argv = result.stdout.splitlines()
    environment = {value for flag, value in zip(argv, argv[1:], strict=False) if flag == "--env"}
    assert "QA_DB=/tmp/qa-codex-test/qa.sqlite3" in environment
    assert "QA_ARTIFACTS=/tmp/qa-codex-test/artifacts" in environment
