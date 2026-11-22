"""The deterministic Login worker runs entirely through the gateway."""

import json
from pathlib import Path

import pytest

from src.browser.login import LoginWorker
from src.control_plane.models import Job, JobRequest, State
from tests.conftest import benchmark_server

JOB = "f" * 32


def job(origin: str) -> Job:
    return Job(
        id=JOB,
        request=JobRequest(target_url=origin, authorized=True),
        state=State.RUNNING,
        attempt=1,
        worker="deterministic-playwright-login",
        error_code=None,
        result=None,
        trace=[],
    )


@pytest.mark.parametrize(("broken", "outcome"), [(False, "passed"), (True, "bug_candidate")])
async def test_worker_uses_gateway_logs_and_evidence(tmp_path, broken, outcome):
    with benchmark_server(broken) as origin:
        result = await LoginWorker(origin, tmp_path).start(job(origin))
    attempt = tmp_path / JOB / "1"
    actions = [json.loads(line) for line in (attempt / "actions.jsonl").read_text().splitlines()]
    assert [a["kind"] for a in actions] == [
        "navigate",
        "fill",
        "fill",
        "click",
        "observe",
        "screenshot",
    ]
    assert actions[2]["secret_ref"] == "qa_password" and actions[2]["value"] is None
    assert (attempt / "network.jsonl").exists()
    assert result.outcome == outcome
    assert result.reproduction_steps[0] == "Navigate to /"
    for artifact in result.artifacts:
        path = Path(artifact)
        assert path.is_absolute() and path.is_relative_to(attempt) and path.is_file()
    assert any(a.endswith(".png") for a in result.artifacts)
    for file in attempt.iterdir():
        if file.suffix == ".jsonl":
            assert "demo-password" not in file.read_text()


async def test_worker_fails_when_the_page_cannot_be_reached_in_scope(tmp_path):
    from fastapi import FastAPI
    from fastapi.responses import RedirectResponse

    app = FastAPI()

    @app.get("/")
    def away() -> RedirectResponse:
        return RedirectResponse("http://127.0.0.1:1/elsewhere", status_code=302)

    with benchmark_server(app=app) as origin:
        with pytest.raises(RuntimeError, match="login_page_unavailable"):
            await LoginWorker(origin, tmp_path).start(job(origin))
