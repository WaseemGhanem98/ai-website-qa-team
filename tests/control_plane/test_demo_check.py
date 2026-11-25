import sys

import pytest

from scripts import demo_check


def test_rehearsal_checks_the_real_web_demo_and_fails_on_a_skipped_isolation_host(monkeypatch):
    calls = []
    monkeypatch.setattr(
        demo_check.subprocess, "run", lambda command, **kwargs: calls.append(command)
    )
    monkeypatch.setattr(demo_check, "detector_sandbox_available", lambda: False)
    with pytest.raises(SystemExit, match="isolated rehearsal requires working Linux namespaces"):
        demo_check.rehearse(isolated=True)
    assert calls == []
    demo_check.rehearse(isolated=False)
    assert calls[0] == [sys.executable, "scripts/check_browser.py"]
    assert "tests/integration/test_documented_quickstart.py" in calls[1]
    assert calls[-1] == [sys.executable, "-m", "scripts.demo_pipeline"]
