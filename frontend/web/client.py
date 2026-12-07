"""Loopback client for the control-plane API. Standard library only.

The client ignores proxy settings in the environment and follows no redirects, so a request goes
to the configured API and nowhere else. An operator's bearer token is only ever sent to a fixed
loopback origin: `http://127.0.0.1:PORT` or `http://[::1]:PORT`, with no path, user or query.
"""

import asyncio
import http.client
import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class ApiError(Exception):
    def __init__(self, status: int, detail: str = ""):
        super().__init__(f"control plane returned {status}")
        self.status = status
        self.detail = detail  # the API's error code, such as "expired"; never a credential


def _detail(error: urllib.error.HTTPError) -> str:
    try:
        detail = json.loads(error.read()).get("detail")
    except (ValueError, AttributeError):
        return ""
    return detail if isinstance(detail, str) else ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # urllib then raises the 3xx as an HTTPError, before any second request


def is_loopback_origin(url: str) -> bool:
    """True for `http://127.0.0.1:PORT` or `http://[::1]:PORT`: no name lookup, nothing else."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        address = ipaddress.ip_address(parts.hostname or "")
    except ValueError:
        return False
    return (
        parts.scheme == "http"
        and port is not None
        and address.is_loopback
        and str(address) in {"127.0.0.1", "::1"}
        and parts.username is None
        and parts.password is None
        and parts.path in {"", "/"}
        and not parts.query
        and not parts.fragment
    )


class ControlPlaneClient:
    def __init__(self, base_url: str, *, timeout: float = 10):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.loopback = is_loopback_origin(base_url)
        # An empty ProxyHandler ignores http_proxy and friends; no handler follows redirects.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        bearer: str | None = None,
        tenant: str | None = None,
    ) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"content-type": "application/json"} if data else {}
        if bearer is not None:
            if not self.loopback:
                raise ValueError("operator_api_not_loopback")
            headers["authorization"] = f"Bearer {bearer}"
        if tenant is not None:
            headers["x-qa-tenant"] = tenant
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise ApiError(error.code, _detail(error)) from None
        except (http.client.HTTPException, OSError):
            # Refused, timed out or dropped connections all mean the API is unavailable.
            raise ApiError(502) from None

    async def create(
        self, target_url: str, journey: str, timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"target_url": target_url, "journey": journey, "authorized": True}
        if timeout_seconds is not None:
            body["timeout_seconds"] = timeout_seconds
        return await asyncio.to_thread(self._call, "POST", "/jobs", body)

    async def create_batch(
        self, target_url: str, journeys: list[str], timeout_seconds: float | None = None
    ) -> dict[str, Any]:
        """A Swarm: one job per journey under one batch id."""
        body: dict[str, Any] = {"target_url": target_url, "journeys": journeys, "authorized": True}
        if timeout_seconds is not None:
            body["timeout_seconds"] = timeout_seconds
        return await asyncio.to_thread(self._call, "POST", "/batches", body)

    async def batch(self, batch_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "GET", f"/batches/{batch_id}")

    async def get(self, job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "GET", f"/jobs/{job_id}")

    async def report(self, job_id: str) -> dict[str, Any] | None:
        try:
            return await asyncio.to_thread(self._call, "GET", f"/jobs/{job_id}/report")
        except ApiError as error:
            if error.status == 409:
                return None  # verification still running
            if error.status == 501:
                return {"configured": False}  # this control plane has no verifier
            raise

    async def cancel(self, job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "POST", f"/jobs/{job_id}/cancel")

    async def deep_scan(
        self,
        method: str,
        path: str,
        *,
        token: str,
        tenant: str,
        body: dict[str, Any] | None = None,
    ) -> Any:
        return await asyncio.to_thread(
            self._call, method, f"/deep-scans{path}", body, bearer=token, tenant=tenant
        )

    # Operator approvals (#7). The bearer token is the operator's own, held server-side.

    async def identity(self, bearer: str) -> dict[str, Any]:
        """The tenant and actor the API maps this token to."""
        return await asyncio.to_thread(self._call, "GET", "/operator/identity", bearer=bearer)

    async def pending_approvals(self, bearer: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._call, "GET", "/operator/approvals", bearer=bearer)

    async def decide(self, bearer: str, key: str, decision: str) -> dict[str, Any]:
        path = f"/operator/approvals/{key}/decision"
        body = {"decision": decision}
        return await asyncio.to_thread(self._call, "POST", path, body, bearer=bearer)

    async def approval_history(self, bearer: str, key: str) -> list[dict[str, Any]]:
        path = f"/operator/approvals/{key}/history"
        return await asyncio.to_thread(self._call, "GET", path, bearer=bearer)
