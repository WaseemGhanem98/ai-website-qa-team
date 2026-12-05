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
