import subprocess
import sys
from pathlib import Path

import pytest

from scripts import demo_check


def fake_run(monkeypatch, *, report):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[:2] == ["git", "rev-parse"]:
            return subprocess.CompletedProcess(command, 0, stdout="1234567890abcdef\n")
        if command[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(command, 0, stdout=" M README.md\n")
        for part in command:
            if part.startswith("--junitxml=") and report is not None:
                Path(part.split("=", 1)[1]).write_text(report)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(demo_check.subprocess, "run", run)
    monkeypatch.setattr(demo_check, "detector_sandbox_available", lambda: False)
    return calls


def junit(skipped=""):
    return (
        '<testsuites><testsuite><testcase classname="tests.demo" name="test_pass"/>'
        f"{skipped}</testsuite></testsuites>"
    )


def test_rehearsal_checks_real_web_demo_and_prints_revision(monkeypatch, capsys):
    calls = fake_run(monkeypatch, report=junit())
    with pytest.raises(SystemExit, match="isolated rehearsal requires working Linux namespaces"):
        demo_check.rehearse(isolated=True)
    demo_check.rehearse(isolated=False)
    assert [sys.executable, "-m", "scripts.check_browser"] in calls
    assert any("tests/integration/test_documented_quickstart.py" in cmd for cmd in calls)
    assert calls[-1] == [sys.executable, "-m", "scripts.demo_pipeline"]
    output = capsys.readouterr().out
    assert "1234567890abcdef" in output and "dirty" in output


@pytest.mark.parametrize(
    "report",
    [
        None,
        "<broken",
        "<testsuites/>",
        junit(
            '<testcase classname="tests.demo" name="test_missing"><skipped message="unavailable"/></testcase>'
        ),
    ],
)
def test_rehearsal_rejects_skips_and_missing_or_invalid_results(monkeypatch, report):
    calls = fake_run(monkeypatch, report=report)
    with pytest.raises(SystemExit, match="pytest evidence"):
        demo_check.rehearse(isolated=False)
    assert [sys.executable, "-m", "scripts.demo_pipeline"] not in calls


def test_parent_death_exception_only_applies_to_exact_platform_case(monkeypatch, capsys):
    fake_run(
        monkeypatch,
        report=junit(
            '<testcase classname="tests.control_plane.test_lifecycle" '
            'name="test_abrupt_supervisor_death_kills_direct_child_and_fences_attempt">'
            '<skipped message="Linux parent-death signal"/></testcase>'
        ),
    )
    monkeypatch.setattr(demo_check.sys, "platform", "darwin")
    demo_check.rehearse(isolated=False)
    assert "Linux parent-death signal" in capsys.readouterr().out
    monkeypatch.setattr(demo_check.sys, "platform", "linux")
    with pytest.raises(SystemExit, match="pytest evidence"):
        demo_check.rehearse(isolated=False)


def test_executable_comparison_is_an_explicit_isolated_opt_in(monkeypatch):
    calls = fake_run(monkeypatch, report=junit())
    with pytest.raises(SystemExit, match="experimental rehearsal requires --isolated"):
        demo_check.rehearse(isolated=False, experimental=True)
    assert calls == []
    monkeypatch.setattr(demo_check, "detector_sandbox_available", lambda: True)
    test = "tests/harnesses/test_executable_harness.py"
    demo_check.rehearse(isolated=True)
    assert all(test not in cmd for cmd in calls)
    demo_check.rehearse(isolated=True, experimental=True)
    assert any(test in cmd for cmd in calls)


def test_browser_preflight_failure_stops_before_pytest(monkeypatch):
    calls = fake_run(monkeypatch, report=junit())
    run = demo_check.subprocess.run

    def fail_browser(command, **kwargs):
        if command[-1] == "scripts.check_browser":
            raise subprocess.CalledProcessError(1, command)
        return run(command, **kwargs)

    monkeypatch.setattr(demo_check.subprocess, "run", fail_browser)
    with pytest.raises(SystemExit, match="Sandboxed Chromium prerequisite failed"):
        demo_check.rehearse(isolated=False)
    assert all("pytest" not in cmd for cmd in calls)
