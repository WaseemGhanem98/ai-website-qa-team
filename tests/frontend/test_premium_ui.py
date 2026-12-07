"""Repeatable loopback visual fixtures for the frontend, with no provider requests."""

import hashlib
import os
from pathlib import Path

from playwright.async_api import async_playwright

from frontend.web.app import create_web
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, _fake_jobs_api, _timed_job
from tests.frontend.test_web_layout import JOB, _stack

_SCAN = "b" * 32
_SWARM = "c" * 32
_FAILED = "d" * 32
_OTHER = ("e" * 32, "f" * 32)
_TARGET = "http://127.0.0.1:8001"
_VIEWPORTS = {"desktop": (1280, 900), "tablet": (820, 1024), "mobile": (390, 844)}


def _product(tmp_path: Path):
    jobs, reports, users = _stack(tmp_path, ai_model=True)
    user = users.authenticate(*ALICE[:2])
    assert user is not None
    users.record_job(_FAILED, user)
    users.record_batch(_SWARM, list(_OTHER), user)
    jobs[JOB]["result"] = {
        "cost_microusd": 16_000,
        "input_tokens": 4200,
        "output_tokens": 150,
        "reproduction_steps": ["Navigate to the cart", "Set quantity to two"],
        "artifacts": [],
        "outcome": "bug_candidate",
        "severity": "high",
        "expected": "Total: $24.00",
        "observed": "Total: $12.00",
    }
    jobs[_FAILED] = _timed_job(_FAILED, "FAILED", "search") | {"error_code": "provider_unavailable"}
    jobs[_OTHER[0]] = _timed_job(_OTHER[0], "PENDING", "login")
    jobs[_OTHER[1]] = _timed_job(_OTHER[1], "CANCELLED", "search")
    evidence_image = os.getenv("QA_UI_EVIDENCE_IMAGE")
    finding = reports[JOB]["verified"][0]
    for ref in finding["detector_evidence"] + finding["verifier_evidence"]:
        relative = Path(ref["path"])
        if evidence_image:
            path = (
                tmp_path
                / ("verification" if ref in finding["verifier_evidence"] else "")
                / relative
            )
            shot = Path(evidence_image).read_bytes()
            path.write_bytes(shot)
            ref["sha256"] = hashlib.sha256(shot).hexdigest()
        if ref in finding["verifier_evidence"]:
            deep_path = tmp_path / "deep-scan" / "verification" / relative
            deep_path.parent.mkdir(parents=True, exist_ok=True)
            deep_path.write_bytes((tmp_path / "verification" / relative).read_bytes())
    api = _fake_jobs_api(jobs, reports)
    identities = (
        ("Explorer", "Functional Testing"),
        ("Challenger", "Edge Case Testing"),
        ("Inspector", "Consistency Testing"),
    )

    @api.get("/deep-scans/config")
    def config():
        return {
            "available": True,
            "model": "OpenAI gpt-5.4-mini",
            "target": _TARGET,
            "fleet_size": 3,
            "scan_cap": 300_000,
            "total_cap": 800_000,
            "agents": [{"name": name, "responsibility": role} for name, role in identities],
        }

    @api.get("/deep-scans")
    def scans():
        return [_SCAN]

    @api.get("/deep-scans/{scan_id}")
    def scan(scan_id: str):
        usage = {
            "input_tokens": 1040,
            "output_tokens": 180,
            "settled_microusd": 1900,
            "uncertain_microusd": 0,
        }
        finding = reports[JOB]["verified"][0] | {"finding_id": "f1"}
        return {
            "id": scan_id,
            "journey": "cart",
            "target": _TARGET,
            "model": "OpenAI gpt-5.4-mini",
            "pending": False,
            "scan_cap": 300_000,
            "usage": usage | {"settled_microusd": 5700, "uncertain_microusd": 42240},
            "agents": [
                {
                    "name": name,
                    "responsibility": role,
                    "id": ("abc"[index]) * 32,
                    "state": "FAILED" if index == 2 else "COMPLETED",
                    "started_at": 10.0,
                    "finished_at": 27.4 + index,
                    "stopping": False,
                    "error_code": "provider_unavailable" if index == 2 else None,
                    "usage": usage,
                    "verification": None if index == 2 else "complete",
                    "actions": [{"description": "Open the cart", "status": "ok"}],
                }
                for index, (name, role) in enumerate(identities)
            ],
            "summary": {
                "verified": [
                    {
                        "assertion": {
                            "property": "cart.total",
                            "item": "Ceramic Mug",
                            "quantity": 2,
                        },
                        "expected": finding["expected"],
                        "observed": finding["observed"],
                        "sources": [
                            {"agent": name, "job_id": JOB, "finding": finding}
                            for name, _ in identities[:2]
                        ],
                    }
                ],
                "duplicate_count": 1,
                "rejected": [],
                "unresolved": [],
            },
        }

    @api.get("/batches/{batch_id}")
    def swarm(batch_id: str):
        return {
            "id": batch_id,
            "jobs": [
                {"id": jid, "journey": jobs[jid]["request"]["journey"]} for jid in (*_OTHER, JOB)
            ],
        }

    return api, users


async def test_premium_workspace_at_three_viewports(tmp_path):
    api, users = _product(tmp_path)
    output = os.getenv("QA_UI_SCREEN_DIR")
    if output:
        Path(output).mkdir(parents=True, exist_ok=True)
    problems = []
    with benchmark_server(app=api) as api_url:
        web = create_web(
            users=users,
            api_url=api_url,
            target_url=_TARGET,
            artifacts=tmp_path,
            journeys=("login", "search", "cart"),
            detector="ai-model",
            deep_scan_token="fixture-token-" + "z" * 40,
        )
        with benchmark_server(app=web) as base:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(chromium_sandbox=True)
                for viewport, (width, height) in _VIEWPORTS.items():
                    page = await browser.new_page(viewport={"width": width, "height": height})
                    await page.goto(base + "/login")
                    if output:
                        await page.screenshot(path=f"{output}/{viewport}-login.png", full_page=True)
                    await page.keyboard.press("Tab")
                    if not await page.locator(".skip:focus-visible").count():
                        problems.append(f"{viewport}: keyboard skip link is not visible")
                    await page.get_by_label("Username").fill(ALICE[0])
                    await page.get_by_label("Password").fill(ALICE[1])
                    await page.get_by_role("button", name="Log in").click()
                    await page.wait_for_url("**/jobs")
                    for name, path, panel in (
                        ("history", "/jobs", ".run-history"),
                        ("launch", "/jobs/new", ".run-modes"),
                        ("solo", f"/jobs/{JOB}", ".finding"),
                        ("deep", f"/deep-scans/{_SCAN}", ".scan-finding"),
                        ("swarm", f"/swarm/{_SWARM}", ".swarm-card"),
                        ("failed", f"/jobs/{_FAILED}", ".summary"),
                    ):
                        await page.goto(base + path, wait_until="domcontentloaded")
                        if name == "launch":
                            await page.locator('[value="deep-scan"]').check()
                        if output:
                            await page.screenshot(
                                path=f"{output}/{viewport}-{name}.png", full_page=True
                            )
                        if await page.evaluate("document.documentElement.scrollWidth") > width:
                            problems.append(f"{viewport} {name}: page overflows")
                        if not await page.get_by_role("navigation", name="Workspace").count():
                            problems.append(f"{viewport} {name}: workspace navigation has no label")
                        if not await page.locator(panel).count():
                            problems.append(f"{viewport} {name}: missing {panel}")
                        if name == "history" and viewport == "mobile":
                            labels = page.locator(".jobs .row-label:visible")
                            if await labels.count() != 20:
                                problems.append(
                                    "mobile history: each row must show all five labels"
                                )
                        if name == "solo":
                            summary = page.get_by_role("region", name="Summary")
                            background = await summary.evaluate(
                                "node => getComputedStyle(node).backgroundColor"
                            )
                            finding = await page.locator(".finding").evaluate(
                                "node => getComputedStyle(node).backgroundColor"
                            )
                            if background != finding:
                                problems.append(f"{viewport}: outcome uses a separate panel color")
                        if name == "deep":
                            await page.get_by_role("link", name="Finding 1").first.click()
                            if not await page.locator(".scan-finding:target").count():
                                problems.append(
                                    f"{viewport}: agent attribution does not link to finding"
                                )
                            preview = page.get_by_role("img", name="Replay evidence", exact=False)
                            if not await preview.count():
                                problems.append(f"{viewport}: missing replay preview")
                            else:
                                await preview.evaluate("image => image.decode()")
                                natural, shown, frame_width, overflow = await preview.evaluate(
                                    """image => [image.naturalWidth, image.clientWidth,
                                    image.parentElement.clientWidth,
                                    getComputedStyle(image.parentElement).overflow]"""
                                )
                                if shown != natural or overflow != "hidden":
                                    problems.append(
                                        f"{viewport}: replay evidence is not cropped at native size"
                                    )
                                if viewport == "mobile" and frame_width >= natural:
                                    problems.append(
                                        "mobile replay: evidence frame is wider than the viewport"
                                    )
                    await page.close()
                await browser.close()
    assert not problems, problems
