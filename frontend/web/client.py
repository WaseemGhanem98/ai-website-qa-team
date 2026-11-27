"""Loopback client for the control-plane API. Standard library only."""

import asyncio
import http.client
import json
import urllib.error
import urllib.request
from typing import Any


class ApiError(Exception):
    def __init__(self, status: int):
        super().__init__(f"control plane returned {status}")
        self.status = status


class ControlPlaneClient:
    def __init__(self, base_url: str, *, timeout: float = 10):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"content-type": "application/json"} if data else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise ApiError(error.code) from None
        except (http.client.HTTPException, OSError):
            # Refused, timed out or dropped connections all mean the API is unavailable.
            raise ApiError(502) from None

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
            if error.status == 501:
                return {"configured": False}  # this control plane has no verifier
            raise

    async def cancel(self, job_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._call, "POST", f"/jobs/{job_id}/cancel")
