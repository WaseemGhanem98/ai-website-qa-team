"""Real local web, API, and browser workers with a synthetic Responses transport."""

import json
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

from frontend.web.app import create_web
from frontend.web.users import UserStore
from src.control_plane.budget import Account, BudgetLedger
from src.harnesses.live_shop import TEST_PLANS, live_factory
from tests.conftest import benchmark_server
from tests.harnesses.test_live_model import CART, key_file, provider
from tests.verification.test_verifier import shop


def fixture_factory(origin, artifacts, key_file, ledger, job_cap_microusd, run_cap_microusd):
    plans = {
        "login": [
            ("activate", {"control": name})
            for name in ("open_login", "enter_username", "enter_password", "submit_login")
        ]
        + [("report", {"outcome": "passed", "evidence_action": 4})],
        "search": [
            ("activate", {"control": "search_ceramic"}),
            ("report", {"outcome": "passed", "evidence_action": 1}),
        ],
        "cart": CART,
    }
    transports = {TEST_PLANS[journey]: provider(script, []) for journey, script in plans.items()}

    def send(request):
        reservation = request.headers["x-client-request-id"]
        payload = json.loads(request.content)
        if Path(key_file).name == "synthetic-denial":
            return httpx.Response(
                401,
                headers={"x-request-id": "req_" + reservation},
                json={"error": {"message": "private-provider-fixture-marker"}},
            )
        reply = transports[payload["input"][0]["content"]].handle_request(request)
        reply.headers["x-request-id"] = "req_" + reservation
        return reply

    return live_factory(
        origin,
        artifacts,
        key_file,
        ledger,
        job_cap_microusd,
        run_cap_microusd,
        transport=httpx.MockTransport(send),
    )


async def test_web_uses_process_worker_for_all_ai_journeys_and_shows_safe_failure(
    tmp_path, monkeypatch
):
    # The worker imports the fixture without the parent API's database environment.
    from src.api.app import create_app
    from tests.frontend.test_web import ALICE

    database = str(tmp_path / "queue.sqlite3")
    artifacts = tmp_path / "artifacts"
    secret = key_file(tmp_path)
    denied = secret.with_name("synthetic-denial")
    denied.write_bytes(secret.read_bytes())
    denied.chmod(0o600)
    monkeypatch.setenv("QA_AI_KEY_FILE", str(secret))
    monkeypatch.setenv("QA_AI_JOB_CAP_MICROUSD", "500000")
    monkeypatch.setenv("QA_AI_RUN_CAP_MICROUSD", "5000000")
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.add(*ALICE)
    with shop("cart.total_ignores_quantity") as (target, _, _):
        api = create_app(
            db_path=database,
            benchmark="shop",
            benchmark_url=target,
            artifacts=artifacts,
            shop_detector="ai-model",
        )
        (worker,) = api.state.plane.workers.values()
        worker.factory = "tests.integration.test_ai_model_web_diagnostics:fixture_factory"
        with benchmark_server(app=api) as api_url:
            web = create_web(
                users=users,
                api_url=api_url,
                target_url=target,
                artifacts=artifacts,
                detector="ai-model",
                journeys=("login", "search", "cart"),
            )
            with benchmark_server(app=web) as web_url:
                async with async_playwright() as playwright:
                    browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                    try:
                        page = await browser.new_page()
                        await page.goto(web_url)
                        await page.get_by_label("Username").fill(ALICE[0])
                        await page.get_by_label("Password").fill(ALICE[1])
                        await page.get_by_role("button", name="Log in").click()
                        for journey in ("Login", "Search", "Cart", "Login"):
                            await page.get_by_role("link", name="New job").click()
                            await page.get_by_role("radio", name=journey).check()
                            await page.get_by_label(
                                "I own this target or am authorized to test it."
                            ).check()
                            await page.get_by_role("button", name="Start testing").click()
                            if worker.config["key_file"] == str(denied):
                                await page.get_by_text(
                                    "Error: provider_authentication_failed", exact=True
                                ).wait_for(timeout=30_000)
                                assert (
                                    "private-provider-fixture-marker"
                                    not in await page.inner_text("main")
                                )
                                account = Account(
                                    "live-demo", page.url.rsplit("/", 1)[1], "live-5000000"
                                )
                                assert BudgetLedger(database).totals(account) == (42_240, 53_240)
                                break
                            expected = 1 if journey == "Cart" else 0
                            await page.get_by_text(
                                f"Verified findings ({expected})", exact=True
                            ).wait_for(timeout=40_000)
                            assert "Model spend for this check:" in await page.inner_text("main")
                            if journey == "Cart":
                                await page.get_by_text(
                                    "Steps the verifier replayed", exact=True
                                ).click()
                                assert "cart.total_reflects_quantity" in await page.inner_text(
                                    "main"
                                )
                                worker.config["key_file"] = str(denied)
                    finally:
                        await browser.close()
