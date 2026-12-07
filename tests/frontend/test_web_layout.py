"""The web tier's pages in a real Chromium: phone width, dark mode and the lead screenshot.

The pages are served by the real web tier over a fake control-plane API, so the layout is
checked without a benchmark run. No network beyond loopback, and no model calls.
"""

import hashlib
import re
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from frontend.web.app import create_web
from frontend.web.users import UserStore
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, _fake_jobs_api, _timed_job, _verified

JOB = "a" * 32
# A tall, wide PNG, so the lead screenshot is larger than any phone or laptop column.
_PNG_SIZE = (1280, 720)


def _png(width: int, height: int) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + b"\xff\xff\xff" * width
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def _stack(tmp_path: Path, *, ai_model: bool = False):
    shot = _png(*_PNG_SIZE)
    digest = hashlib.sha256(shot).hexdigest()
    (tmp_path / JOB / "1").mkdir(parents=True)
    (tmp_path / JOB / "1" / "010-set_mug_quantity_two.png").write_bytes(shot)
    (tmp_path / "verification" / "v" / "1").mkdir(parents=True)
    (tmp_path / "verification" / "v" / "1" / "005-replay.png").write_bytes(shot)
    finding = _verified()
    finding["detector_evidence"] = [
        {
            **finding["detector_evidence"][0],
            "sha256": digest,
            "path": f"{JOB}/1/010-set_mug_quantity_two.png",
            "job_id": JOB,
        }
    ]
    finding["verifier_evidence"] = [{**finding["verifier_evidence"][0], "sha256": digest}]
    jobs = {JOB: _timed_job(JOB, "COMPLETED")}
    reports = {JOB: {"verified": [finding], "unresolved": []}}
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(JOB, users.add(*ALICE), ai_model=ai_model)
    return jobs, reports, users


async def _signed_in(browser, address: str, **context):
    page = await (await browser.new_context(**context)).new_page()
    await page.goto(f"{address}/login")
    await page.get_by_label("Username").fill(ALICE[0])
    await page.get_by_label("Password").fill(ALICE[1])
    await page.get_by_role("button", name="Log in").click()
    await page.wait_for_url(re.compile(r".*/jobs$"))
    return page


@pytest.mark.parametrize("path", ["/jobs", "/jobs/new", f"/jobs/{JOB}"])
async def test_pages_fit_a_phone_without_sideways_scrolling(tmp_path, path):
    jobs, reports, users = _stack(tmp_path)
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(
            users=users,
            api_url=api_url,
            target_url=api_url,
            artifacts=tmp_path,
            journeys=("login", "search", "cart"),
        )
        with benchmark_server(app=web) as address:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    page = await _signed_in(
                        browser, address, viewport={"width": 375, "height": 812}
                    )
                    await page.goto(f"{address}{path}")
                    await page.wait_for_load_state("load")
                    width = await page.evaluate("document.documentElement.scrollWidth")
                finally:
                    await browser.close()
    assert width <= 375, f"{path} is {width}px wide on a 375px phone"


async def test_lead_screenshot_fits_frame_and_dark_mode_applies(tmp_path):
    jobs, reports, users = _stack(tmp_path)
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with benchmark_server(app=web) as address:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    light = await _signed_in(
                        browser, address, viewport={"width": 1280, "height": 900}
                    )
                    await light.goto(f"{address}/jobs/{JOB}")
                    lead = light.locator("figure.lead img")
                    await lead.wait_for()
                    natural, shown, shown_height = await lead.evaluate(
                        "i => [i.naturalWidth, i.clientWidth, i.clientHeight]"
                    )
                    link = light.locator("figure.lead a")
                    box = await link.bounding_box()
                    assert await link.get_attribute("href") == await lead.get_attribute("src")
                    light_bg = await light.evaluate(
                        "getComputedStyle(document.body).backgroundColor"
                    )
                    dark = await _signed_in(
                        browser,
                        address,
                        color_scheme="dark",
                        viewport={"width": 1280, "height": 900},
                    )
                    await dark.goto(f"{address}/jobs/{JOB}")
                    dark_bg = await dark.evaluate("getComputedStyle(document.body).backgroundColor")
                    dark_ink = await dark.evaluate("getComputedStyle(document.body).color")
                finally:
                    await browser.close()
    assert natural == _PNG_SIZE[0] and 0 < shown < natural
    assert abs(shown / shown_height - _PNG_SIZE[0] / _PNG_SIZE[1]) < 0.02
    assert box is not None and box["width"] >= shown and box["height"] >= shown_height
    assert light_bg != dark_bg
    assert _luminance(dark_bg) < 0.1 < 0.8 < _luminance(dark_ink)


def _luminance(css: str) -> float:
    red, green, blue = (int(part) / 255 for part in re.findall(r"\d+", css)[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue
