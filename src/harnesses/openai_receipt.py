"""Issue a broker attestation after bounded reads on its authenticated TLS channel."""

import json
from dataclasses import asdict

import httpx

from src.control_plane.usage_receipt import UsageReceipt, UsageScope
from src.harnesses.agent import _unique_keys

_ALLOWED_ENDPOINTS = {
    "https://api.openai.com/v1/chat/completions",
    "https://broker-fixture.invalid/v1/chat/completions",
}


def attest_completion(
    response: httpx.Response, *, scope: UsageScope, endpoint: str, key: bytes
) -> tuple[UsageReceipt, str]:
    """Accept only evidence collected by the trusted broker's verified transport.

    The caller owns TLS verification and the signing key. This decodes evidence and
    signs it for the supervisor; it does not open connections or authorize sends.
    """
    try:
        headers = response.headers.get_list("x-request-id")
        if (
            endpoint not in _ALLOWED_ENDPOINTS
            or scope.provider != "openai"
            or response.status_code != 200
            or str(response.request.url) != endpoint
            or response.request.method != "POST"
            or response.request.headers.get_list("x-client-request-id") != [scope.reservation]
            or len(headers) != 1
            or len(response.content) > 65536
        ):
            raise ValueError
        data = json.loads(response.content, object_pairs_hook=_unique_keys)
        if data["model"] != scope.model:
            raise ValueError
        usage = data["usage"]
        receipt = UsageReceipt(
            **asdict(scope),
            upstream_id=headers[0],
            input_tokens=usage["prompt_tokens"],
            output_tokens=usage["completion_tokens"],
        )
        return receipt, receipt.sign(key)
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        raise ValueError("unusable_broker_usage_response") from None
