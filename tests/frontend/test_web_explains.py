"""The pages say what the tool is for, what a check does and where its result comes from.

Outside-user session P1 (issue #98) finished every task but could not say what the tool was
for, what a check tested or what its result was based on.
"""

import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import benchmark_server
from tests.frontend.test_web import (
    ALICE,
    _fake_jobs_api,
    _job,
    _reported,
    _timed_job,
    _verified,
    _web_with,
    login,
)

PURPOSE = (
    "This tool looks for bugs in a website you are authorized to test. Each check walks "
    "through one journey on the site, such as signing in or using the cart. A detector "
    "explores and reports what looks wrong. An independent verifier then replays each "
    "report in a fresh browser, and only the problems it reproduces count as findings."
)


def _about(page: str) -> str:
    found = re.search(r'<section class="about" aria-label="About this check">(.*?)</section>', page)
    assert found, "the job page has no 'About this check' section"
    return found.group(1)


def _text(markup: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)).strip()


@pytest.mark.parametrize("with_jobs", [False, True])
def test_job_list_says_what_the_tool_is_for(tmp_path, with_jobs):
    job_id = "a" * 32
    jobs = {job_id: _job(job_id, "COMPLETED", "cart")} if with_jobs else {}
    _, build = _web_with(tmp_path, jobs, {})
    reports = {job_id: _reported(_verified())} if with_jobs else {}
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            page = client.get("/jobs").text
    found = re.search(r'<p class="purpose">(.*?)</p>', page)
    assert found, "the job list does not say what the tool is for"
    assert found.group(1) == PURPOSE
    # It comes before the list or the first-check invitation, so it is read first.
    later = "Start your first check" if not with_jobs else '<table class="jobs">'
    assert page.index('class="purpose"') < page.index(later)


@pytest.mark.parametrize(
    ("journey", "does"),
    [
        ("cart", "Adds items, changes quantities, removes an item and applies a discount code."),
        ("login", "Tries the sign-in form with a wrong and then a right password."),
        ("checkout", "Runs the checkout journey."),
    ],
)
def test_job_page_says_what_the_check_does(tmp_path, journey, does):
    job_id = "a" * 32
    jobs = {job_id: _timed_job(job_id, "COMPLETED", journey)}
    _, build = _web_with(tmp_path, jobs, {})
    with benchmark_server(app=_fake_jobs_api(jobs, {job_id: _reported()})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            about = _text(_about(client.get(f"/jobs/{job_id}").text))
    assert f"What this check does {does}" in about


@pytest.mark.parametrize("state", ["PENDING", "VERIFYING", "COMPLETED"])
def test_job_page_says_where_the_result_comes_from_at_every_stage(tmp_path, state):
    job_id = "a" * 32
    jobs = {job_id: _timed_job(job_id, state)}
    reports = {job_id: _reported(_verified())} if state == "COMPLETED" else {}
    _, build = _web_with(tmp_path, jobs, {})
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            about = _text(_about(client.get(f"/jobs/{job_id}").text))
    assert (
        "Where the result comes from A scripted detector, not an AI model, explored "
        "http://127.0.0.1:8001 in a sandboxed browser. An independent verifier replays "
        "anything it reports in a fresh browser. Only problems the verifier reproduces are "
        "listed as verified findings, with its expected and observed values and screenshots."
    ) in about


def test_about_this_check_sits_between_the_answer_and_the_evidence(tmp_path):
    job_id = "a" * 32
    jobs = {job_id: _timed_job(job_id, "COMPLETED")}
    _, build = _web_with(tmp_path, jobs, {})
    with benchmark_server(app=_fake_jobs_api(jobs, {job_id: _reported(_verified())})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            page = client.get(f"/jobs/{job_id}").text
    order = ['class="verdict"', 'aria-label="About this check"', "Verified findings (1)"]
    positions = [page.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert page.count("<h1") == 1


def test_the_target_in_the_explanation_is_escaped(tmp_path):
    job_id = "a" * 32
    job = _timed_job(job_id, "PENDING")
    job["request"]["target_url"] = "http://127.0.0.1:8001/<b>x</b>"
    _, build = _web_with(tmp_path, {job_id: job}, {})
    with benchmark_server(app=_fake_jobs_api({job_id: job}, {})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            about = _about(client.get(f"/jobs/{job_id}").text)
    assert "<b>x</b>" not in about
    assert "&lt;b&gt;x&lt;/b&gt;" in about
