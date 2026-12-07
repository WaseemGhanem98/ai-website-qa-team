"""Loopback Chromium and isolated detector processes, with only the provider transport mocked."""

import asyncio
import json
import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from benchmark.shop.app import create_shop
from frontend.web.app import create_web
from frontend.web.users import UserStore
from src.api.app import create_app
from src.api.deep_scan import DeepScanConfig
from src.control_plane.deep_scan import DeepScanStore
from src.control_plane.isolated_team import detector_sandbox_available
from src.harnesses.live_openai import LiveOpenAIModel
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, BOB, csrf, login

TOKEN = "test-web-authority-" + "z" * 40
HEADERS = {"Authorization": f"Bearer {TOKEN}", "X-QA-Tenant": ALICE[2]}
ROLES = {
    "Explorer": ("Functional Testing", "add an item", ()),
    "Challenger": ("Edge Case Testing", "empty cart and invalid quantities", ("open_cart",)),
    "Inspector": ("Consistency Testing", "across navigation", ("find_notebook",)),
}
SWARM_AGENTS = ("Authentication Agent", "Search Agent", "Commerce Agent")


@pytest.mark.parametrize("scenario", ["success", "failure", "cancel"])
def test_deep_scan_through_web_with_independent_cart_sessions(tmp_path, scenario):
    if not detector_sandbox_available():
        pytest.skip("sandboxed detector unavailable")

    cancel = scenario == "cancel"
    failure = scenario == "failure"
    first_calls = set()
    inputs = {}
    common_steps = ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two")

    async def respond(request):
        payload = json.loads(request.content)
        history = payload["input"]
        objective = history[0]["content"]
        name = next(name for name in ROLES if name in objective)
        responsibility, priority, prefix = ROLES[name]
        assert responsibility in objective and priority in objective
        assert "cart journey" in objective
        assert all(other not in json.dumps(history) for other in set(ROLES) - {name})
        assert all(other[1] not in objective for other in ROLES.values() if other[1] != priority)
        assert payload["store"] is False and "previous_response_id" not in payload
        assert request.url == "https://api.openai.com/v1/responses"
        steps = prefix + common_steps
        index = (len(history) - 1) // 2
        if not index:
            first_calls.add(name)
            inputs[name] = []
            async with asyncio.timeout(10):
                while len(first_calls) < 3:
                    await asyncio.sleep(0.01)
            if cancel:
                await asyncio.sleep(30)
        else:
            observation = json.loads(history[-1]["output"])["untrusted_observation"]
            inputs[name].append(observation)
            if failure and name == "Inspector" and index == 3:
                return httpx.Response(503)
        if index < len(steps):
            tool, arguments = "activate", {"control": steps[index]}
        else:
            tool, arguments = (
                "report_assertion",
                {
                    "property": "cart.line_quantity_total",
                    "item": "Ceramic Mug",
                    "quantity": 2,
                    "evidence_action": len(steps),
                },
            )
        return httpx.Response(
            200,
            headers={"x-request-id": f"req_{name}_{index}"},
            json={
                "model": payload["model"],
                "status": "completed",
                "output": [
                    {"type": "function_call", "name": tool, "arguments": json.dumps(arguments)}
                ],
                "usage": {"input_tokens": 100, "output_tokens": 35},
            },
        )

    key = tmp_path / "fake-key"
    key.write_text("fixture-credential-no-live-access")
    key.chmod(0o600)
    config = DeepScanConfig(
        token=TOKEN,
        scan_cap=300_000,
        total_cap=800_000,
        model=LiveOpenAIModel(key, transport=httpx.MockTransport(respond)),
    )
    shop = create_shop(frozenset({"cart.total_ignores_quantity"}))
    artifacts = tmp_path / "artifacts"
    with benchmark_server(app=shop.app) as target:
        api = create_app(
            str(tmp_path / "qa.sqlite3"),
            benchmark="shop",
            benchmark_url=target,
            artifacts=artifacts,
            deep_scan=config,
        )
        with benchmark_server(app=api) as api_url:
            users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
            users.add(*ALICE)
            users.add(*BOB)
            web = create_web(
                users=users,
                api_url=api_url,
                target_url=target,
                artifacts=artifacts,
                journeys=("login", "search", "cart"),
                deep_scan_token=TOKEN,
            )
            with TestClient(web) as alice, TestClient(web) as bob, httpx.Client() as trusted:
                login(alice, ALICE)
                login(bob, BOB)
                assert "Deep Scan" in alice.get("/jobs/new").text
                args = {
                    "journey": "cart",
                    "mode": "deep-scan",
                    "fleet_size": "3",
                    "authorized": "yes",
                }
                assert alice.post("/jobs", data=args).status_code == 403
                assert trusted.post(f"{api_url}/deep-scans", json={}).status_code == 401
                assert (
                    trusted.post(
                        f"{api_url}/deep-scans",
                        headers=HEADERS,
                        json={"target_url": "http://127.0.0.1:1", "authorized": True},
                    ).status_code
                    == 422
                )
                assert (
                    trusted.post(
                        f"{api_url}/batches",
                        json={"target_url": target, "authorized": True, "journeys": ["cart"] * 3},
                    ).status_code
                    == 422
                )
                unsupported = alice.post(
                    "/jobs",
                    data=args
                    | {
                        "csrf": csrf(alice),
                        "fleet_size": "5",
                    },
                )
                assert unsupported.status_code == 422
                screenshots = os.getenv("QA_DEEP_SCREENSHOTS") if failure else None
                if screenshots and not cancel:
                    location = capture(web, screenshots)
                else:
                    response = alice.post(
                        "/jobs", data=args | {"csrf": csrf(alice)}, follow_redirects=False
                    )
                    assert response.status_code == 303, response.text
                    location = response.headers["location"]
                assert location.startswith("/deep-scans/")
                assert bob.get(location).status_code == 404
                assert (
                    trusted.get(
                        api_url + location,
                        headers=HEADERS
                        | {
                            "X-QA-Tenant": BOB[2],
                        },
                    ).status_code
                    == 404
                )
                assert alice.post(location + "/cancel").status_code == 403
                with_timeout = time.monotonic() + 60
                if cancel:
                    while len(first_calls) < 3 and time.monotonic() < with_timeout:
                        time.sleep(0.05)
                    assert len(first_calls) == 3
                    assert (
                        alice.post(location + "/cancel", data={"csrf": csrf(alice)}).status_code
                        == 200
                    )
                while True:
                    scan = trusted.get(api_url + location, headers=HEADERS).json()
                    if not scan["pending"]:
                        break
                    assert time.monotonic() < with_timeout, scan
                    time.sleep(0.15)
                agents = scan["agents"]
                assert {a["name"]: a["responsibility"] for a in agents} == {
                    name: role[0] for name, role in ROLES.items()
                }
                assert max(a["started_at"] for a in agents) < min(a["finished_at"] for a in agents)
                assert scan["journey"] == "cart"
                if cancel:
                    assert [a["state"] for a in agents] == ["CANCELLED"] * 3
                    assert all(a["usage"]["uncertain_microusd"] > 0 for a in agents)
                    stored = DeepScanStore(str(tmp_path / "qa.sqlite3.deep-scan"))
                    batch = stored.read(ALICE[2], scan["id"])
                    assert all(task.attempts[0].stopped_at is not None for task in batch.tasks)
                    return
                expected_inspector = "FAILED" if failure else "COMPLETED"
                assert [a["state"] for a in agents] == [
                    "COMPLETED",
                    "COMPLETED",
                    expected_inspector,
                ], agents
                assert agents[2]["error_code"] == ("provider_unavailable" if failure else None)
                assert all(
                    any("Items: 0" in seen for seen in history) for history in inputs.values()
                ), inputs
                assert all(
                    "Items: 1" in history[len(ROLES[name][2]) + 1]
                    for name, history in inputs.items()
                ), inputs
                first_actions = {a["actions"][0]["description"] for a in agents}
                assert len(first_actions) == 3
                assert all(a["actions"] for a in agents), agents
                assert sum(a["usage"]["settled_microusd"] for a in agents) > 0
                assert scan["summary"]["duplicate_count"] == (1 if failure else 2), scan
                (finding,) = scan["summary"]["verified"]
                expected_sources = list(ROLES)[:2] if failure else list(ROLES)
                assert [s["agent"] for s in finding["sources"]] == expected_sources
                report_html = alice.get(location).text
                assert "Verified findings" in report_html
                assert "Independent Verifier" in report_html
                agent_job = finding["sources"][0]["job_id"]
                evidence = f"{location}/evidence/{agent_job}/f1"
                assert alice.get(evidence).headers["content-type"] == "image/png"
                assert bob.get(evidence).status_code == 404
                assert trusted.get(f"{api_url}/jobs/{agent_job}").status_code == 404
                if screenshots:
                    capture(web, screenshots, location)


def capture(web, output, location=None):
    launched = None
    with benchmark_server(app=web) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(chromium_sandbox=True)
        for width in (1280, 390):
            page = browser.new_page(viewport={"width": width, "height": 920})
            page.goto(base + "/login")
            page.locator('[name="username"]').fill(ALICE[0])
            page.locator('[name="password"]').fill(ALICE[1])
            page.locator('button[type="submit"]').click()
            if location:
                page.goto(base + location)
                assert page.get_by_role("heading", name="Deep Scan").is_visible()
                assert page.evaluate("document.documentElement.scrollWidth") == width
                page.screenshot(path=f"{output}/report-{width}.png", full_page=True)
            else:
                page.goto(base + "/jobs/new")
                assert not page.locator('[name="fleet_size"]').is_visible()
                page.locator('[value="swarm"]').check()
                assert not page.locator('[value="cart"]').is_visible()
                for name in SWARM_AGENTS:
                    assert page.get_by_text(name, exact=True).is_visible()
                page.screenshot(path=f"{output}/swarm-{width}.png", full_page=True)
                page.locator('[value="deep-scan"]').check()
                page.locator('[value="cart"]').check()
                assert page.locator('[name="fleet_size"]').is_visible()
                for name, (responsibility, _, _) in ROLES.items():
                    assert page.get_by_text(name, exact=True).is_visible()
                    assert page.get_by_text(responsibility, exact=True).is_visible()
                assert page.evaluate("document.documentElement.scrollWidth") == width
                page.screenshot(path=f"{output}/launch-{width}.png", full_page=True)
                if width == 390:
                    page.locator('[name="authorized"]').check()
                    page.get_by_role("button", name="Launch check").click()
                    launched = page.url.removeprefix(base)
            page.close()
        browser.close()
    return launched
