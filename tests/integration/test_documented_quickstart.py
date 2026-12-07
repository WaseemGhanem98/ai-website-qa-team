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
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path

from playwright.async_api import async_playwright

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "WEB_FRONTEND.md"
DOC_PORTS = ("8000", "8001", "8002", "8003")
PACKAGES = ("src", "benchmark", "frontend", "scripts")
# What each documented server must answer, so readiness never mistakes one for another.
READY = {
    "8000": ("/health", "local-benchmark-only"),  # API
    "8001": ("/", "· QA Shop</title>"),  # shop
    "8002": ("/health", '"defects"'),  # shop admin
    "8003": ("/login", 'name="username"'),  # web tier
}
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


def _free_ports(count: int) -> list[str]:
    """Distinct free ports: every probe stays bound until all of them are chosen."""
    with ExitStack() as stack:
        probes = [stack.enter_context(socket.socket()) for _ in range(count)]
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [str(probe.getsockname()[1]) for probe in probes]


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


def _wait_http(
    url: str,
    deadline: float,
    *,
    expect: str,
    servers: Sequence[tuple[subprocess.Popen[bytes], Path]] = (),
) -> None:
    """Wait until `url` answers with `expect` in its body: the right server, not just any.

    Stops at once, with that server's log, if any of `servers` has exited.
    """
    seen = "nothing"
    while time.monotonic() < deadline:
        for process, log in servers:
            if process.poll() is not None:
                raise AssertionError(f"a server exited while waiting for {url}:\n{log.read_text()}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                body = response.read().decode(errors="replace")
        except urllib.error.HTTPError as error:
            body = error.read().decode(errors="replace")
        except OSError:
            time.sleep(0.2)
            continue
        if expect in body:
            return
        seen = body[:200]
        time.sleep(0.2)
    raise AssertionError(f"{url} never answered with {expect!r}; last answer: {seen!r}")


@contextmanager
def _documented_stack(workdir: Path, password: str) -> Iterator[str]:
    commands, page = _quickstart()
    ports = dict(zip(DOC_PORTS, _free_ports(len(DOC_PORTS)), strict=True))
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
        for doc_port, (path, expect) in READY.items():
            url = f"http://127.0.0.1:{ports[doc_port]}{path}"
            _wait_http(url, deadline, expect=expect, servers=servers)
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
                await page.get_by_role("radio", name="Cart").check()
                await page.get_by_label("I own this target or am authorized to test it.").check()
                await page.get_by_role("button", name="Start testing").click()
                # The job page refreshes itself until the verified report exists or the job
                # fails, whichever comes first.
                await page.wait_for_function(
                    "words => words.some(w => document.body.innerText.includes(w))",
                    arg=list(FINISHED),
                    timeout=150_000,
                )
                await page.get_by_text("Steps the verifier replayed", exact=True).click()
                text = await page.inner_text("main")
                assert await page.locator(
                    "figcaption", has_text="Detector screenshot"
                ).first.is_visible()
                assert await page.locator(
                    "figcaption", has_text="Verifier screenshot"
                ).first.is_visible()
                loaded = await page.eval_on_selector_all(
                    "img[alt^='Verifier screenshot']",
                    "images => images.map(i => i.complete && i.naturalWidth > 0)",
                )
            finally:
                await browser.close()
    assert "Verified findings (1)" in text, text
    assert "Offline benchmark · scripted detector (no model calls)." in text
    assert "cart.total_reflects_quantity" in text
    assert "Expected: Total: $24.00" in text and "Observed: Total: $12.00" in text
    # The detector section is titled "Detector result" before verification reports and
    # "Detector's raw output" after (web/detector-section-label). Either way it follows.
    detector = "Detector's raw output" if "Detector's raw output" in text else "Detector result"
    assert text.index("Verified findings") < text.index(detector)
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


def test_quickstart_ports_are_distinct():
    # Probing one port at a time and releasing it can hand out the same port twice.
    for _ in range(50):
        assert len(set(_free_ports(len(DOC_PORTS)))) == len(DOC_PORTS)


def test_readiness_refuses_a_server_that_is_not_the_expected_one(tmp_path):
    # A CI run timed out filling "Username" on a page that was not the login form, so some
    # other server answered on the web tier's port. Readiness must check who answered.
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Other(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status": "ok", "defects": 1}')

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/login"
        try:
            _wait_http(url, time.monotonic() + 1, expect='name="username"')
        except AssertionError as error:
            assert url in str(error)
        else:
            raise AssertionError("readiness accepted a server without the login form")
    finally:
        server.shutdown()
        server.server_close()


def test_readiness_stops_as_soon_as_a_server_has_exited(tmp_path):
    # A server that fails to bind exits at once. Waiting out the deadline hid that for 90s.
    log = tmp_path / "server.log"
    with log.open("wb") as out:
        crashed = subprocess.Popen(
            [sys.executable, "-c", "print('address already in use')"], stdout=out
        )
    crashed.wait(timeout=30)
    started = time.monotonic()
    try:
        _wait_http(
            f"http://127.0.0.1:{_free_ports(1)[0]}/login",
            started + 60,
            expect='name="username"',
            servers=[(crashed, log)],
        )
    except AssertionError as error:
        assert "address already in use" in str(error)
    else:
        raise AssertionError("readiness waited on a server that had exited")
    assert time.monotonic() - started < 10
