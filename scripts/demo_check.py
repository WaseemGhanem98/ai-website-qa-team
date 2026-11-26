"""Rehearse the existing offline browser demo and lifecycle evidence."""

import argparse
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from src.control_plane.isolated_team import detector_sandbox_available

_ROOT = Path(__file__).resolve().parents[1]
_DARWIN_SKIPS = {
    (
        "tests.control_plane.test_lifecycle",
        "test_abrupt_supervisor_death_kills_direct_child_and_fences_attempt",
        "Linux parent-death signal",
    ),
}


def _check_pytest_evidence(path: Path, *, isolated: bool) -> None:
    try:
        report = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        raise SystemExit("pytest evidence missing or invalid") from None
    cases = list(report.iter("testcase"))
    if report.tag not in {"testsuites", "testsuite"} or not cases:
        raise SystemExit("pytest evidence contained no test cases")
    allowed = _DARWIN_SKIPS if sys.platform == "darwin" and not isolated else set()
    for case in cases:
        skipped = case.find("skipped")
        if skipped is not None:
            item = (
                case.get("classname", ""),
                case.get("name", ""),
                skipped.get("message", ""),
            )
            if item not in allowed:
                raise SystemExit(f"pytest evidence has an unapproved skip: {'.'.join(item[:2])}")
            print(f"Platform exception, evidence absent for {item[1]} ({item[2]})", flush=True)


def rehearse(*, isolated: bool, experimental: bool = False) -> None:
    if experimental and not isolated:
        raise SystemExit("experimental rehearsal requires --isolated")
    if isolated and not detector_sandbox_available():
        raise SystemExit("isolated rehearsal requires working Linux namespaces")
    revision, status = (
        subprocess.run(
            ["git", *args], cwd=_ROOT, timeout=10, check=True, text=True, capture_output=True
        ).stdout.strip()
        for args in (("rev-parse", "HEAD"), ("status", "--porcelain"))
    )
    print(f"Rehearsing {revision} ({'dirty' if status else 'clean'} worktree)", flush=True)
    cases = [
        "tests/integration/test_documented_quickstart.py",
        "tests/control_plane/test_lifecycle.py",
    ]
    if isolated:
        cases.append("tests/integration/test_isolated_mock_broker.py")
    if experimental:
        cases.append("tests/harnesses/test_executable_harness.py")
    try:
        subprocess.run(
            [sys.executable, "-m", "scripts.check_browser"], cwd=_ROOT, timeout=180, check=True
        )
    except (OSError, subprocess.SubprocessError):
        raise SystemExit(
            "Sandboxed Chromium prerequisite failed; check the locked Chromium installation and host sandbox"
        ) from None
    with TemporaryDirectory(prefix="qa-rehearsal-") as directory:
        report = Path(directory) / "pytest.xml"
        subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-ra", f"--junitxml={report}", *cases],
            cwd=_ROOT,
            timeout=180,
            check=True,
        )
        _check_pytest_evidence(report, isolated=isolated)
    subprocess.run(
        [sys.executable, "-m", "scripts.demo_pipeline"], cwd=_ROOT, timeout=180, check=True
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--isolated", action="store_true", help="require the Linux namespace demo")
    parser.add_argument(
        "--experimental", action="store_true", help="include the offline fake executable comparison"
    )
    args = parser.parse_args()
    rehearse(isolated=args.isolated, experimental=args.experimental)


if __name__ == "__main__":
    main()
