"""Reviewable regressions for the manual, offline-only systemd scope check."""

import json

import pytest

from scripts import offline_scope_preflight
from scripts.offline_scope_preflight import accepted_junit, scope_command


def test_scope_uses_manager_deadline_control_group_and_aggregate_limits():
    launch = scope_command("qa-offline-test.scope", 5, ["/usr/bin/true"])
    assert launch[0] == "/usr/bin/systemd-run"
    assert set(launch) >= {
        "--user",
        "--scope",
        "--collect",
        "--unit=qa-offline-test.scope",
        "--property=RuntimeMaxSec=5s",
        "--property=TimeoutStopSec=2s",
        "--property=KillMode=control-group",
        "--property=SendSIGKILL=yes",
        "--property=TasksMax=256",
        "--property=MemoryMax=2G",
        "--property=CPUQuota=100%",
    }
    assert launch[-1] == "/usr/bin/true"
    assert launch[launch.index("/usr/bin/env") + 1] == "-i"


@pytest.mark.parametrize("outcome", ["skipped", "failure", "error"])
def test_a_nonpassing_namespace_case_fails_closed(tmp_path, outcome):
    report = tmp_path / "junit.xml"
    report.write_text(
        f'<testsuites><testsuite><testcase name="namespace-1"><{outcome}/></testcase>'
        '<testcase name="ordinary-test"/></testsuite></testsuites>'
    )
    with pytest.raises(RuntimeError, match="offline_acceptance_nonpassing"):
        accepted_junit(report)


def test_empty_report_cannot_qualify_the_host(tmp_path):
    report = tmp_path / "junit.xml"
    report.write_text("<testsuite/>")
    with pytest.raises(RuntimeError, match="offline_acceptance_empty"):
        accepted_junit(report)


def test_completed_report_counts_executed_cases(tmp_path):
    report = tmp_path / "junit.xml"
    report.write_text("<testsuites><testsuite><testcase/><testcase/></testsuite></testsuites>")
    assert accepted_junit(report) == 2


@pytest.mark.parametrize(("populated", "stat"), [(True, None), (False, ("S", "123"))])
def test_watchdog_cannot_accept_a_lingering_scope_or_original_process(
    tmp_path, monkeypatch, populated, stat
):
    events = tmp_path / "cgroup.events"
    events.write_text(f"populated {int(populated)}\n")
    receipt = tmp_path / "scope.json"
    receipt.write_text(json.dumps({"group": str(tmp_path), "processes": {"123": "123"}}))
    clock = iter((0, 6))
    monkeypatch.setattr(offline_scope_preflight, "monotonic", lambda: next(clock))
    monkeypatch.setattr(offline_scope_preflight, "process_stat", lambda _pid: stat)

    with pytest.raises(RuntimeError, match="offline_scope_not_empty"):
        offline_scope_preflight.require_empty_scope(receipt)


def test_empty_scope_ignores_an_unrelated_process_reusing_a_pid(tmp_path, monkeypatch):
    (tmp_path / "cgroup.events").write_text("populated 0\n")
    receipt = tmp_path / "scope.json"
    receipt.write_text(json.dumps({"group": str(tmp_path), "processes": {"123": "123"}}))
    monkeypatch.setattr(offline_scope_preflight, "process_stat", lambda _pid: ("S", "456"))

    offline_scope_preflight.require_empty_scope(receipt)
