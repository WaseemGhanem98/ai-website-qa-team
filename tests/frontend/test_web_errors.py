"""A job that ends without a result says why in plain words, and still shows its code.

Before this, a failed job's page said only "This job ended without a result (FAILED)." and
"Error: worker_failed". The code is kept for operators and for tests that look for it.
"""

import re

import pytest
from fastapi.testclient import TestClient

from frontend.web.job_errors import EXPLANATIONS, explain
from src.control_plane.worker_diagnostic import Diagnostic
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, _fake_jobs_api, _timed_job, _web_with, login

# Every code the control plane sets on a job on main (engine.py and store.py).
CONTROL_PLANE_CODES = (
    "worker_timeout",
    "worker_failed",
    "worker_cancelled",
    "dispatcher_stopped",
    "attempt_limit_reached",
    "lease_expired",
)
# Codes a model-backed worker reports through its harness.
HARNESS_CODES = (
    "provider_request_failed",
    "provider_timeout",
    "malformed_provider_response",
    "provider_response_too_large",
    "invalid_provider_request_id",
    "insufficient_budget",
    "run_budget_insufficient",
    "cost_budget_exhausted",
    "model_request_too_large",
)
# Codes #113 adds for provider failures and dependencies.
DIAGNOSTIC_CODES = (
    "provider_request_rejected",
    "provider_authentication_failed",
    "provider_permission_denied",
    "provider_model_unavailable",
    "provider_quota_exhausted",
    "provider_limit_exceeded",
    "provider_rate_limited",
    "provider_unavailable",
    "dependency_failed",
)


def test_every_code_a_worker_can_report_has_a_plain_explanation():
    # The job gets Diagnostic.job_error. A new code must come with a sentence for the page.
    unexplained = sorted({d.job_error for d in Diagnostic} - set(EXPLANATIONS))
    assert unexplained == []


def _verdict_on_page(page: str) -> str:
    found = re.search(r'<p class="verdict">(.*?)</p>', page, re.S)
    assert found, "the job page has no verdict"
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", found.group(1))).strip()


def _page(tmp_path, state: str, code: str | None) -> str:
    job_id = "a" * 32
    job = _timed_job(job_id, state)
    job["error_code"] = code
    _, build = _web_with(tmp_path, {job_id: job}, {})
    with benchmark_server(app=_fake_jobs_api({job_id: job}, {})) as api_url:
        with TestClient(build(api_url)) as client:
            login(client, ALICE)
            return client.get(f"/jobs/{job_id}").text


@pytest.mark.parametrize("code", CONTROL_PLANE_CODES + HARNESS_CODES + DIAGNOSTIC_CODES)
def test_every_known_code_has_a_plain_explanation(code):
    text = explain(code)
    assert text is not None
    assert text.endswith(".") and "_" not in text
    assert code in EXPLANATIONS


@pytest.mark.parametrize(
    ("state", "code", "reason"),
    [
        ("TIMED_OUT", "worker_timeout", "The check ran past its time limit and was stopped."),
        (
            "FAILED",
            "worker_failed",
            "The worker stopped with an error before it reported anything.",
        ),
        (
            "FAILED",
            "provider_authentication_failed",
            "The AI provider did not accept the API key.",
        ),
        ("FAILED", "cost_budget_exhausted", "The check reached its spending cap."),
    ],
)
def test_a_failed_job_says_why_in_its_verdict(tmp_path, state, code, reason):
    page = _page(tmp_path, state, code)
    assert _verdict_on_page(page).startswith(f"This job ended without a result ({state}). {reason}")
    # The code itself stays on the page, exactly as before.
    assert f'<p class="err">Error: {code}</p>' in page


def test_an_unknown_code_is_shown_but_not_explained(tmp_path):
    page = _page(tmp_path, "FAILED", "something_new<b>")
    assert _verdict_on_page(page) == "This job ended without a result (FAILED)."
    assert '<p class="err">Error: something_new&lt;b&gt;</p>' in page
    assert "<b>" not in page.split('class="err"')[1]


def test_a_job_without_a_code_reads_as_before(tmp_path):
    assert _verdict_on_page(_page(tmp_path, "CANCELLED", None)) == (
        "This job ended without a result (CANCELLED)."
    )
