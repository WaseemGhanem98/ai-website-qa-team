"""Loopback client for the control-plane API. Standard library only."""

import asyncio
import json
import urllib.error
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


class ControlPlaneClient:
    def __init__(self, base_url: str, *, timeout: float = 10):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        bearer: str | None = None,
    ) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"content-type": "application/json"} if data else {}
        if bearer is not None:
            headers["authorization"] = f"Bearer {bearer}"
        request = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise ApiError(error.code, _detail(error)) from None

    async def create(self, target_url: str, journey: str) -> dict[str, Any]:
        body = {"target_url": target_url, "journey": journey, "authorized": True}
        return await asyncio.to_thread(self._call, "POST", "/jobs", body)

    async def get(self, job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "GET", f"/jobs/{job_id}")

    async def report(self, job_id: str) -> dict[str, Any] | None:
        try:
            return await asyncio.to_thread(self._call, "GET", f"/jobs/{job_id}/report")
        except ApiError as error:
            if error.status == 409:
                return None  # verification still running
            if error.status in {404, 501}:
                return {"configured": False}  # this control plane has no verifier
            raise

    async def cancel(self, job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "POST", f"/jobs/{job_id}/cancel")

    # Operator approvals (#7). The bearer token is the operator's own, held server-side.

    async def pending_approvals(self, bearer: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._call, "GET", "/operator/approvals", bearer=bearer)

    async def decide(self, bearer: str, key: str, decision: str) -> dict[str, Any]:
        path = f"/operator/approvals/{key}/decision"
        body = {"decision": decision}
        return await asyncio.to_thread(self._call, "POST", path, body, bearer=bearer)

    async def approval_history(self, bearer: str, key: str) -> list[dict[str, Any]]:
        path = f"/operator/approvals/{key}/history"
        return await asyncio.to_thread(self._call, "GET", path, bearer=bearer)
