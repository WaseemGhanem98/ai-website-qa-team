"""An outside user's first run: the web tier's documented quickstart, executed as written.

The commands come from the `bash` block under "Run it" in docs/WEB_FRONTEND.md. Only the
fixed ports are swapped for free ones and `uv run` for this interpreter. They run from a
throwaway checkout (symlinks to the code packages), as the doc says to run them from the
repository root, so the documented default paths (var/...) land in the test's directory. A
real Chromium then does what the doc tells the reader to do: log in and start a Cart job. If
the docs and the code drift apart, this test fails.
"""

import os
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.async_api import async_playwright

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "WEB_FRONTEND.md"
DOC_PORTS = ("8000", "8001", "8002", "8003")
PACKAGES = ("src", "benchmark", "frontend", "scripts")
FINISHED = ("Verified findings", "FAILED", "TIMED_OUT", "CANCELLED", "refused the job")


def _quickstart() -> tuple[list[str], str]:
    text = DOC.read_text()
    section = text[text.index("## Run it") :]
    block = re.search(r"```bash\n(.*?)```", section, re.S)
    assert block, "WEB_FRONTEND.md has no bash block under 'Run it'"
    commands = [line for line in block.group(1).splitlines() if line.strip()]
    page = re.search(r"Open (http://127\.0\.0\.1:\d+)", section)
    assert page, "WEB_FRONTEND.md does not say which address to open"
    return commands, page.group(1)


def _free_port() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return str(probe.getsockname()[1])


def _localize(command: str, ports: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    words = [
        re.sub(r"\b(800[0-3])\b", lambda m: ports[m.group(1)], w) for w in shlex.split(command)
    ]
    env: dict[str, str] = {}
    while words and re.fullmatch(r"[A-Z_][A-Z0-9_]*=.*", words[0]):
        name, value = words.pop(0).split("=", 1)
        env[name] = value
    assert words[:2] == ["uv", "run"], f"unexpected quickstart command: {command}"
    words = words[2:]
    if words[0] == "python":
        return env, [sys.executable, *words[1:]]
    return env, [sys.executable, "-m", *words]  # e.g. `uv run uvicorn ...`


def _wait_http(url: str, deadline: float) -> None:
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except urllib.error.HTTPError:
            return  # the server answered
        except OSError:
            time.sleep(0.2)
    raise AssertionError(f"{url} never came up")


@contextmanager
def _documented_stack(workdir: Path, password: str) -> Iterator[str]:
    commands, page = _quickstart()
    ports = {doc_port: _free_port() for doc_port in DOC_PORTS}
    base_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("QA_", "BENCHMARK_"))  # only what the doc sets
    }
    # The control plane starts workers with `python -m` and an allowlisted environment, so
    # code is found only from the repository root. Mirror one instead of setting PYTHONPATH.
    for package in PACKAGES:
        (workdir / package).symlink_to(REPO / package, target_is_directory=True)
    servers: list[tuple[subprocess.Popen[bytes], Path]] = []
    try:
        for number, command in enumerate(commands):
            env, argv = _localize(command, ports)
            log = workdir / f"step-{number}.log"
            with log.open("wb") as out:
                # A new session has no controlling terminal, so getpass reads stdin.
                process = subprocess.Popen(
                    argv,
                    cwd=workdir,
                    env=base_env | env,
                    stdin=subprocess.PIPE,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            if "frontend.web.users" in argv:
                process.communicate(f"{password}\n".encode(), timeout=60)
                assert process.returncode == 0, log.read_text()
            else:
                servers.append((process, log))
        deadline = time.monotonic() + 90
        for doc_port in DOC_PORTS:
            _wait_http(f"http://127.0.0.1:{ports[doc_port]}/", deadline)
        for process, log in servers:
            assert process.poll() is None, log.read_text()
        yield re.sub(r"\b(800[0-3])\b", lambda m: ports[m.group(1)], page)
    finally:
        for process, _ in servers:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process, _log in servers:
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


async def test_documented_quickstart_reaches_a_verified_cart_finding(tmp_path):
    password = secrets.token_urlsafe(18)
    with _documented_stack(tmp_path, password) as address:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
            try:
                page = await browser.new_page()
                await page.goto(address)
                await page.get_by_label("Username").fill("alice")  # the user the doc adds
                await page.get_by_label("Password").fill(password)
                await page.get_by_role("button", name="Log in").click()
                await page.get_by_role("link", name="New job").click()
                await page.get_by_label("Journey").select_option(label="Cart")
                await page.get_by_label("I own this target or am authorized to test it.").check()
                await page.get_by_role("button", name="Start testing").click()
                # The job page refreshes itself until the verified report exists or the job
                # fails, whichever comes first.
                await page.wait_for_function(
                    "words => words.some(w => document.body.innerText.includes(w))",
                    arg=list(FINISHED),
                    timeout=150_000,
                )
                text = await page.inner_text("main")
                loaded = await page.eval_on_selector_all(
                    "img[alt^='Verifier screenshot']",
                    "images => images.map(i => i.complete && i.naturalWidth > 0)",
                )
            finally:
                await browser.close()
    assert "Verified findings (1)" in text, text
    assert "cart.total_reflects_quantity" in text
    assert "Expected: Total: $24.00" in text and "Observed: Total: $12.00" in text
    assert text.index("Verified findings") < text.index("Detector result")
    assert loaded and all(loaded)


async def test_documented_web_login_throttles_in_chromium(tmp_path):
    password = secrets.token_urlsafe(18)
    with _documented_stack(tmp_path, password) as address:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
            try:
                page = await browser.new_page()
                await page.goto(f"{address}/login")
                for value, expected in [(password + "-wrong", 401)] * 5 + [(password, 429)]:
                    await page.get_by_label("Username").fill("alice")
                    await page.get_by_label("Password").fill(value)
                    async with page.expect_response(
                        lambda response: (
                            response.url == f"{address}/login" and response.request.method == "POST"
                        )
                    ) as submitted:
                        await page.get_by_role("button", name="Log in").click()
                    assert (await submitted.value).status == expected
                await (
                    page.get_by_role("alert")
                    .get_by_text("Too many attempts", exact=False)
                    .wait_for()
                )
            finally:
                await browser.close()
