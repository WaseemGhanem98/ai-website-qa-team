"""Exercise the foreground launcher against real loopback services and Chromium."""

import asyncio
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from frontend.web.users import UserStore

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="start.sh requires uv on PATH")

REPO = Path(__file__).resolve().parents[2]
PORT_FLAGS = ("--api-port", "--shop-port", "--admin-port", "--web-port")


@contextmanager
def _reserved_ports():
    with ExitStack() as stack:
        listeners = [stack.enter_context(socket.socket()) for _ in PORT_FLAGS]
        for listener in listeners:
            listener.bind(("127.0.0.1", 0))
        yield listeners


def _command(tmp_path, ports):
    pair = [
        value for flag, port in zip(PORT_FLAGS, ports, strict=True) for value in (flag, str(port))
    ]
    return ["/bin/sh", str(REPO / "start.sh"), "--state-dir", str(tmp_path), *pair]


def _environment():
    # Ensure this test launches the same environment that supplied pytest.
    return {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "UV_PROJECT_ENVIRONMENT": sys.prefix,
        **(
            {"PLAYWRIGHT_BROWSERS_PATH": os.environ["PLAYWRIGHT_BROWSERS_PATH"]}
            if "PLAYWRIGHT_BROWSERS_PATH" in os.environ
            else {}
        ),
    }


def test_occupied_port_fails_before_launching_and_leaves_owner_alive(tmp_path):
    with _reserved_ports() as listeners:
        listeners[0].listen()
        ports = [listener.getsockname()[1] for listener in listeners]
        result = subprocess.run(
            _command(tmp_path, ports),
            cwd=tmp_path,
            env=_environment(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode != 0
        assert f"API port {ports[0]} cannot be bound on 127.0.0.1" in result.stderr
        assert "Web application ready" not in result.stdout
        with socket.create_connection(("127.0.0.1", ports[0]), timeout=1):
            connection, _ = listeners[0].accept()
            connection.close()


async def test_launcher_starts_and_stops_a_verified_local_cart_workflow(tmp_path):
    with _reserved_ports() as listeners:
        ports = [listener.getsockname()[1] for listener in listeners]
    api_port, _, _, web_port = ports
    password = secrets.token_urlsafe(24)
    UserStore(str(tmp_path / "web.sqlite3")).add("startup-tester", password, "startup")
    with (tmp_path / "launcher.log").open("w+") as log:
        process = subprocess.Popen(
            [*_command(tmp_path, ports), "--seed-cart"],
            cwd=tmp_path,
            env={
                **_environment(),
                # Neither ambient configuration nor synthetic secret-bearing values should
                # reach the launched services.
                "QA_BENCHMARK_KIND": "invalid-environment-canary",
                "OPENAI_API_KEY": "synthetic-startup-canary",
            },
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
                try:
                    address = f"http://127.0.0.1:{web_port}"
                    page = await browser.new_page()
                    # Use the readiness announcement, which follows all four HTTP probes.

                    async with asyncio.timeout(45):
                        while True:
                            log.seek(0)
                            startup = log.read()
                            if f"Web application ready at {address}" in startup:
                                break
                            assert process.poll() is None, startup
                            await asyncio.sleep(0.1)
                    duplicate = subprocess.run(
                        _command(tmp_path, ports),
                        cwd=tmp_path,
                        env=_environment(),
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    assert duplicate.returncode != 0
                    assert "already uses this state directory" in duplicate.stderr

                    await page.goto(address + "/login")
                    await page.get_by_label("Username").fill("startup-tester")
                    await page.get_by_label("Password").fill(password)
                    await page.get_by_role("button", name="Log in").click()
                    await page.get_by_role("link", name="New job").click()
                    await page.get_by_role("radio", name="Cart").check()
                    await page.get_by_label(
                        "I own this target or am authorized to test it."
                    ).check()
                    await page.get_by_role("button", name="Start testing").click()
                    await page.get_by_text("Verified findings (1)", exact=True).wait_for(
                        timeout=90_000
                    )
                    job_id = page.url.rsplit("/", 1)[-1]
                    assert re.fullmatch(r"[0-9a-f]{32}", job_id)
                    report = await page.request.get(
                        f"http://127.0.0.1:{api_port}/jobs/{job_id}/report"
                    )
                    assert report.ok
                    finding = (await report.json())["verified"][0]
                    assert finding["oracle_id"] == "cart.total_reflects_quantity"
                finally:
                    await browser.close()
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=2)
                    raise
        assert process.returncode == 0
        log.seek(0)
        assert "Stopped local QA services." in log.read()

    for port in ports:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
    for path in (tmp_path / "logs").glob("*.log"):
        assert "synthetic-startup-canary" not in path.read_text()
