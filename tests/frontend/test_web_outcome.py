"""The job page's summary names its outcome in words and marks it for styling.

Outside-user session P1 found the UI boring. The summary panel is now coloured by outcome, so
the answer reads at a glance. The colour is never the only signal: the panel's label says the
same thing in words. The one animation, on the current progress stage, stops for people who
ask for reduced motion.
"""

import re

import pytest
from playwright.async_api import async_playwright

from frontend.web.app import _verdict, create_web
from frontend.web.users import UserStore
from tests.conftest import benchmark_server
from tests.frontend.test_web import ALICE, _fake_jobs_api, _reported, _timed_job, _verified
from tests.frontend.test_web_layout import _signed_in

JOB = "a" * 32
_REJECTED = {"title": "Cart total ignores quantity", "reason": "not_reproduced", "claim": "x"}


def _summary(state: str, report: dict | None) -> tuple[str, str]:
    html = _verdict(_timed_job(JOB, state), report, state)
    found = re.search(
        r'<section class="summary" data-outcome="([a-z]+)" aria-label="Summary">'
        r'<p class="eyebrow">([^<]*)</p><p class="verdict">',
        html,
    )
    assert found, f"no outcome on the summary: {html[:160]}"
    return found.group(1), found.group(2)


@pytest.mark.parametrize(
    ("state", "report", "outcome", "label"),
    [
        ("COMPLETED", _reported(_verified()), "found", "Problem found"),
        ("COMPLETED", _reported(_verified(), _verified()), "found", "Problems found"),
        ("COMPLETED", _reported(unresolved=(_REJECTED,)), "clear", "No problem confirmed"),
        ("COMPLETED", _reported(), "clear", "No problem confirmed"),
        ("PENDING", None, "waiting", "In progress"),
        ("RUNNING", None, "waiting", "In progress"),
        ("VERIFYING", None, "waiting", "In progress"),
        ("UNVERIFIED", None, "unverified", "Not verified"),
        (
            "COMPLETED",
            {"configured": False, "verified": [], "unresolved": []},
            "unverified",
            "Not verified",
        ),
        ("FAILED", None, "none", "No result"),
        ("TIMED_OUT", None, "none", "No result"),
    ],
)
def test_the_summary_names_its_outcome_in_words(state, report, outcome, label):
    assert _summary(state, report) == (outcome, label)


@pytest.mark.parametrize(
    ("state", "reduce", "expected"),
    [("VERIFYING", False, ["now"]), ("VERIFYING", True, []), ("COMPLETED", False, [])],
)
async def test_only_the_current_stage_moves_and_it_stops_for_reduced_motion(
    tmp_path, state, reduce, expected
):
    # A finished job has nothing left to wait for, so its last stage is still.
    jobs = {JOB: _timed_job(JOB, state)}
    reports = {JOB: _reported(_verified())} if state == "COMPLETED" else {}
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(JOB, users.add(*ALICE))
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with benchmark_server(app=web) as address:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    page = await _signed_in(
                        browser,
                        address,
                        viewport={"width": 1280, "height": 900},
                        reduced_motion="reduce" if reduce else "no-preference",
                    )
                    await page.goto(f"{address}/jobs/{JOB}")
                    moving = await page.evaluate(
                        """() => [...document.querySelectorAll('*')].flatMap(e =>
                          ['', '::before', '::after'].map(p => [e, getComputedStyle(e, p || null)])
                        ).filter(([, s]) => s.animationName !== 'none')
                         .map(([e]) => e.matches('.progress li.now') ? 'now' : e.tagName)"""
                    )
                finally:
                    await browser.close()
    assert moving == expected


# Composites each text's colour over every translucent background between it and the first
# opaque one, then takes the WCAG contrast ratio. Returns [selector, ratio] for every text
# inside the summary.
_CONTRAST = """() => {
  const rgba = c => {
    const n = (c.match(/[\\d.]+/g) || []).map(Number);
    return n.length < 3 ? [0, 0, 0, 0] : [n[0], n[1], n[2], n.length > 3 ? n[3] : 1];
  };
  const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3]));
  const backdrop = el => {
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) break;
    }
    return layers.reverse().reduce((under, top) => over(top, under), [255, 255, 255]);
  };
  const lum = c => c.map(v => {
    v /= 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  }).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const ratio = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);
  return ['.summary .eyebrow', '.verdict', '.tile b', '.tile span'].flatMap(sel =>
    [...document.querySelectorAll(sel)].map(el => {
      const bg = backdrop(el);
      return [sel, ratio(over(rgba(getComputedStyle(el).color), bg), bg)];
    }));
}"""


@pytest.mark.parametrize(
    ("state", "report"),
    [
        ("COMPLETED", _reported(_verified())),
        ("COMPLETED", _reported(unresolved=({**_REJECTED, "journey": "cart"},))),
        ("VERIFYING", None),
        ("UNVERIFIED", None),
        ("FAILED", None),
    ],
)
async def test_every_summary_text_meets_wcag_aa_contrast_in_light_and_dark(tmp_path, state, report):
    # The summary is a solid slab in its outcome's colour with white text on it, and the
    # tiles and label sit on translucent layers. Small text needs 4.5:1 (WCAG 2.1 AA).
    jobs = {JOB: _timed_job(JOB, state)}
    reports = {JOB: report} if report else {}
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.record_job(JOB, users.add(*ALICE))
    ratios = {}
    with benchmark_server(app=_fake_jobs_api(jobs, reports)) as api_url:
        web = create_web(users=users, api_url=api_url, target_url=api_url, artifacts=tmp_path)
        with benchmark_server(app=web) as address:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    for scheme in ("light", "dark"):
                        page = await _signed_in(
                            browser,
                            address,
                            viewport={"width": 1280, "height": 900},
                            color_scheme=scheme,
                        )
                        await page.goto(f"{address}/jobs/{JOB}")
                        for selector, ratio in await page.evaluate(_CONTRAST):
                            key = (scheme, selector)
                            ratios[key] = min(ratio, ratios.get(key, ratio))
                finally:
                    await browser.close()
    assert ratios, "no summary text found"
    low = {key: round(ratio, 2) for key, ratio in ratios.items() if ratio < 4.5}
    assert not low, f"below 4.5:1 for {state}: {low}"
