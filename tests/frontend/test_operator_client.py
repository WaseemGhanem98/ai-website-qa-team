"""The web tier's API client never lets an operator's bearer token leave the fixed loopback API.

Each case runs a real loopback HTTP server as the API and a second one as the place a token must
never reach: a redirect target, or a proxy named in the environment.
"""

import json
import threading
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from frontend.web.client import ApiError, ControlPlaneClient

TOKEN = "client-test-operator-token-".ljust(40, "q")


@contextmanager
def server(status: int, headers: dict[str, str] | None = None) -> Iterator[tuple[str, list]]:
    seen: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append({"path": self.path, **{k.lower(): v for k, v in self.headers.items()}})
            body = json.dumps({"tenant": "team-a", "actor": "alice"}).encode()
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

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


def call(base: str) -> object:
    return ControlPlaneClient(base)._call("GET", "/operator/identity", bearer=TOKEN)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_refused_before_the_token_is_forwarded(status):
    with (
        server(200) as (elsewhere, received),
        server(status, {"location": elsewhere + "/x"}) as (
            api,
            _,
        ),
    ):
        with pytest.raises(ApiError) as raised:
            call(api)
        assert raised.value.status == status
        assert received == []  # the redirect target never saw a request, let alone the token


def test_an_environment_proxy_is_ignored(monkeypatch):
    with server(200) as (proxy, through_proxy), server(200) as (api, direct):
        # urllib caches the opener (and the proxies it read) on first use; start from none.
        monkeypatch.setattr(urllib.request, "_opener", None)
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)
        for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy)
        assert call(api) == {"tenant": "team-a", "actor": "alice"}
        assert through_proxy == []
        assert [request["authorization"] for request in direct] == [f"Bearer {TOKEN}"]


@pytest.mark.parametrize(
    "base", ["http://localhost:1", "http://192.0.2.1:1", "https://127.0.0.1:1", "http://127.0.0.1"]
)
def test_a_bearer_is_only_ever_sent_to_a_fixed_loopback_origin(base):
    with pytest.raises(ValueError, match="operator_api_not_loopback"):
        call(base)
