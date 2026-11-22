"""Run with API and benchmark servers already listening; makes no AI calls."""

import json
import time

import httpx

with httpx.Client(base_url="http://127.0.0.1:8000", timeout=10) as client:
    response = client.post(
        "/jobs", json={"target_url": "http://127.0.0.1:8001", "authorized": True}
    )
    response.raise_for_status()
    identifier = response.json()["id"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job_response = client.get(f"/jobs/{identifier}")
        job_response.raise_for_status()
        job = job_response.json()
        if job["state"] not in {"PENDING", "RUNNING"}:
            print(json.dumps(job, indent=2))
            if job["state"] != "COMPLETED":
                raise SystemExit(1)
            break
        time.sleep(0.1)
    else:
        raise SystemExit("Demo timed out")
