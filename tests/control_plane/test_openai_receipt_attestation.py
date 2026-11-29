import json
from dataclasses import asdict

import httpx
import pytest

from src.control_plane.usage_receipt import UsageScope
from src.harnesses.openai_receipt import attest_completion
from tests.control_plane.test_provider_usage_receipt import held  # noqa: F401

_SIGNING_KEY = b"fixture-only-exchange-attestation-key"
_ENDPOINT = "https://broker-fixture.invalid/v1/chat/completions"


def response_for(receipt, *, model=None, request_ids=("req-fixture",), body=None):
    request = httpx.Request("POST", _ENDPOINT, headers={"X-Client-Request-Id": receipt.reservation})
    if body is None:
        body = json.dumps(
            {"model": model or receipt.model, "usage": {"prompt_tokens": 4, "completion_tokens": 2}}
        ).encode()
    return httpx.Response(
        200,
        headers=[("x-request-id", value) for value in request_ids],
        content=body,
        request=request,
    )


def test_complete_response_issues_attestation_for_exact_authorized_scope(held):  # noqa: F811
    ledger, _, receipt, _ = held
    scope = asdict(receipt)
    for field in ("upstream_id", "input_tokens", "output_tokens"):
        scope.pop(field)
    issued, tag = attest_completion(
        response_for(receipt), scope=UsageScope(**scope), endpoint=_ENDPOINT, key=_SIGNING_KEY
    )
    assert (
        ledger.settle_broker_receipt(
            receipt.reservation, issued, tag=tag, key=_SIGNING_KEY, project=receipt.project
        )
        == 10
    )


@pytest.mark.parametrize("negative", ["wrong_model", "no_request_id", "duplicate_id", "partial"])
def test_unusable_response_cannot_issue_evidence_or_release_hold(held, negative):  # noqa: F811
    ledger, account, receipt, _ = held
    scope = asdict(receipt)
    for field in ("upstream_id", "input_tokens", "output_tokens"):
        scope.pop(field)
    variations = {
        "wrong_model": {"model": "unexpected"},
        "no_request_id": {"request_ids": ()},
        "duplicate_id": {"request_ids": ("req-fixture", "different")},
        "partial": {"body": b'{"model":"synthetic","usage":{"prompt_tokens":4}}'},
    }
    with pytest.raises(ValueError, match="unusable_broker_usage_response"):
        attest_completion(
            response_for(receipt, **variations[negative]),
            scope=UsageScope(**scope),
            endpoint=_ENDPOINT,
            key=_SIGNING_KEY,
        )
    assert ledger.totals(account) == (90, 90)
