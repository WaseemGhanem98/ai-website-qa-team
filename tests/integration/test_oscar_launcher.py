"""`start.sh --site oscar` end to end: real Oscar, API, web, verifier and Chromium.

Skipped unless `uv run python -m scripts.setup_oscar` has installed the shop into var/oscar.
The launcher copies the seeded database into its state directory, so the installed one is
never written to.
"""

import asyncio
import secrets
import signal
import subprocess

import pytest
from playwright.async_api import async_playwright

from benchmark.oscar import serve
from benchmark.oscar.detector import SCRIPTS
from frontend.web.users import UserStore
from tests.control_plane.test_offline_startup import _command, _environment, _reserved_ports

pytestmark = pytest.mark.skipif(not serve.installed(), reason="Oscar shop not installed")


async def test_the_launcher_checks_search_and_the_cart_of_a_real_oscar_shop(tmp_path):
    with _reserved_ports() as listeners:
        ports = [listener.getsockname()[1] for listener in listeners]
    api_port, shop_port, _, web_port = ports
    password = secrets.token_urlsafe(24)
    UserStore(str(tmp_path / "web.sqlite3")).add("oscar-tester", password, "oscar")
    seeded = (serve.STATE / "db.sqlite3").stat().st_mtime_ns
    with (tmp_path / "launcher.log").open("w+") as log:
        process = subprocess.Popen(
            [*_command(tmp_path, ports), "--site", "oscar"],
            cwd=tmp_path,
            env=_environment(),
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            address = f"http://127.0.0.1:{web_port}"
            async with asyncio.timeout(60):
                while True:
                    log.seek(0)
                    if f"Web application ready at {address}" in (startup := log.read()):
                        break
                    assert process.poll() is None, startup
                    await asyncio.sleep(0.1)
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    page = await browser.new_page()
                    shop = await page.request.get(f"http://127.0.0.1:{shop_port}/basket/")
                    assert shop.ok and "Oscar test shop" in await shop.text()
                    await page.goto(address + "/login")
                    await page.get_by_label("Username").fill("oscar-tester")
                    await page.get_by_label("Password").fill(password)
                    await page.get_by_role("button", name="Log in").click()
                    for journey in ("search", "cart"):
                        await page.get_by_role("link", name="New job").click()
                        await page.get_by_role("radio", name=journey.title()).check()
                        await page.get_by_label(
                            "I own this target or am authorized to test it."
                        ).check()
                        await page.get_by_role("button", name="Start testing").click()
                        await page.get_by_text("No problem confirmed", exact=True).wait_for(
                            timeout=120_000
                        )
                        job_id = page.url.rsplit("/", 1)[-1]
                        report = await page.request.get(
                            f"http://127.0.0.1:{api_port}/jobs/{job_id}/report"
                        )
                        result = await page.request.get(
                            f"http://127.0.0.1:{api_port}/jobs/{job_id}/result"
                        )
                        counts = (await report.json())["counts"]
                        assert counts == {"verified": 0, "unresolved": 0}
                        body = await result.json()
                        assert body["outcome"] == "passed"
                        assert body["reproduction_steps"] == list(SCRIPTS[journey])
                finally:
                    await browser.close()
        finally:
            process.send_signal(signal.SIGINT)
            process.wait(timeout=20)
    assert (serve.STATE / "db.sqlite3").stat().st_mtime_ns == seeded
