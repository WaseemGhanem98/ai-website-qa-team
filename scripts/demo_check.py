"""Rehearse the existing offline browser demo and lifecycle evidence."""

import argparse
import subprocess
import sys
from pathlib import Path

from src.control_plane.isolated_team import detector_sandbox_available

_ROOT = Path(__file__).resolve().parents[1]


def rehearse(*, isolated: bool) -> None:
    if isolated and not detector_sandbox_available():
        raise SystemExit("isolated rehearsal requires working Linux namespaces")
    cases = [
        "tests/integration/test_documented_quickstart.py",
        "tests/control_plane/test_lifecycle.py",
    ]
    if isolated:
        cases.append("tests/integration/test_isolated_mock_broker.py")
    for command in (
        ["scripts/check_browser.py"],
        ["-m", "pytest", "-q", "-ra", *cases],
        ["-m", "scripts.demo_pipeline"],
    ):
        subprocess.run([sys.executable, *command], cwd=_ROOT, timeout=180, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--isolated", action="store_true", help="require the Linux namespace demo")
    rehearse(isolated=parser.parse_args().isolated)


if __name__ == "__main__":
    main()
