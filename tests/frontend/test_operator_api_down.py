"""Operator approval pages when the API is down, slow or drops a reply (#7).

The API here is either a closed loopback port (connection refused) or a real loopback HTTP server
that answers the identity check and then stalls or hangs up. Every approval page must answer with
its own 502 page, never a 500. A decision whose reply is lost is sent once, not retried, and
never shown as approved.
"""

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response

import frontend.web.app as web_app
from frontend.web.app import create_web
from frontend.web.client import ControlPlaneClient
from frontend.web.users import UserStore

PASSWORD = "operator-test-password"
TOKEN = "alice-operator-token-".ljust(40, "x")
KEY = "0123456789abcdef0123456789abcdef"
TIMEOUT = 0.3  # the web tier's API timeout in these tests, in seconds


def closed_port() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}"  # nothing listens here now


@contextmanager
def api(behaviour: str) -> Iterator[tuple[str, list[str]]]:
    """A loopback API. `hang` stalls every request; `stall`/`drop` lose only the decision reply."""
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def answer(self) -> None:
            seen.append(f"{self.command} {self.path}")
            length = int(self.headers.get("content-length") or 0)
            if length:
                self.rfile.read(length)
            identity = self.path == "/operator/identity"
            if behaviour == "hang" or (behaviour == "stall" and not identity):
                time.sleep(TIMEOUT * 5)
                return
            if behaviour == "drop" and not identity:
                self.close_connection = True
                return  # hang up without a status line
            body = json.dumps({"tenant": "team-a", "actor": "alice"}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = answer  # noqa: N815

        def log_message(self, *args: object) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", seen
    finally:
        httpd.shutdown()
        httpd.server_close()


@contextmanager
def web(tmp_path: Path, api_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(web_app, "ControlPlaneClient", partial(ControlPlaneClient, timeout=TIMEOUT))
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.add("alice", PASSWORD, "team-a")
    app = create_web(
        users=users,
        api_url=api_url,
        target_url="http://127.0.0.1:8001",
        artifacts=tmp_path / "artifacts",
        operator_tokens={"alice": TOKEN},
    )
    # A 500 must show up as a status here, not as an exception raised into the test.
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/login", data={"username": "alice", "password": PASSWORD}, follow_redirects=False
        )
        assert response.status_code == 303, response.text
        yield client


def csrf(client: TestClient) -> str:
    text = client.get("/jobs/new").text
    marker = 'name="csrf" value="'
    assert marker in text, "page has no CSRF token"
    return text.split(marker, 1)[1].split('"', 1)[0]


def routes(client: TestClient) -> dict[str, Response]:
    token = csrf(client)
    return {
        "list": client.get("/approvals"),
        "history": client.get(f"/approvals/{KEY}"),
        "decision": client.post(
            f"/approvals/{KEY}/decision",
            data={"decision": "approved", "csrf": token},
            follow_redirects=False,
        ),
    }


def test_a_refused_connection_gives_every_approval_page_a_502(tmp_path, monkeypatch):
    with web(tmp_path, closed_port(), monkeypatch) as client:
        for name, response in routes(client).items():
            assert response.status_code == 502, (name, response.status_code)
            assert 'role="alert"' in response.text, name


def test_an_api_that_never_answers_gives_every_approval_page_a_502(tmp_path, monkeypatch):
    with api("hang") as (url, _), web(tmp_path, url, monkeypatch) as client:
        started = time.monotonic()
        for name, response in routes(client).items():
            assert response.status_code == 502, (name, response.status_code)
            assert 'role="alert"' in response.text, name
        assert time.monotonic() - started < TIMEOUT * 20  # each call gave up at the timeout


@pytest.mark.parametrize("behaviour", ["stall", "drop"])
def test_a_lost_decision_reply_is_sent_once_and_never_shown_as_approved(
    tmp_path, monkeypatch, behaviour
):
    with api(behaviour) as (url, seen), web(tmp_path, url, monkeypatch) as client:
        token = csrf(client)
        response = client.post(
            f"/approvals/{KEY}/decision",
            data={"decision": "approved", "csrf": token},
            follow_redirects=False,
        )
        assert response.status_code == 502
        assert "location" not in response.headers  # no redirect to a decided history page
        assert seen.count(f"POST /operator/approvals/{KEY}/decision") == 1  # not retried
        alert = response.text.split('role="alert">', 1)[1].split("</p>", 1)[0]
        assert "approved" not in alert.lower()
        # The decision may have reached the API, so the page must not claim it was refused.
        assert "refused" not in alert.lower()
        assert "history" in alert.lower()
