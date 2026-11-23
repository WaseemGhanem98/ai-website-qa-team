"""Gateway tests drive real sandboxed Chromium against loopback fixture servers."""

import asyncio
import hashlib
import html
import json
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from src.browser.gateway import ActionRequest, Gateway, Locator, Scope
from tests.conftest import benchmark_server

SECRET = "s3cret-Canary-7731"

# A worker script that reports "ran" once its same-origin requests (one allowed, one
# method-denied, one path-denied) have completed. It runs as a shared or dedicated worker.
SHARED_WORKER_JS = """const run = async (port) => {
  const base = self.location.origin;
  await fetch(base + "/worker-ping").catch(() => {});
  await fetch(base + "/item", {method: "DELETE"}).catch(() => {});
  await fetch(base + "/__bench/reset").catch(() => {});
  port.postMessage("ran");
};
onconnect = (event) => run(event.ports[0]);
if (typeof SharedWorkerGlobalScope === "undefined") run(self);"""


def hits_app() -> tuple[FastAPI, Counter[str]]:
    """A second origin that must never be contacted."""
    hits: Counter[str] = Counter()
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    def anything(path: str) -> PlainTextResponse:
        hits[path] += 1
        return PlainTextResponse("outside")

    return app, hits


def site(outside: str) -> tuple[FastAPI, Counter[str], dict[str, str]]:
    hits: Counter[str] = Counter()
    received: dict[str, str] = {}
    app = FastAPI()

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        hits["home"] += 1
        return f"""<!doctype html><title>Shop</title><h1>Demo shop</h1>
        <form method="post" action="/login">
          <label>Username <input name="username"></label>
          <label>Password <input name="password" type="password"></label>
          <button type="submit">Log in</button>
        </form>
        <a href="/__bench/reset">Reset</a>
        <a href="/file">Download report</a>
        <button id="order">Place order</button>
        <button data-qa-destructive>Danger zone</button>
        <button data-testid="del" onclick="fetch('/item', {{method: 'DELETE'}})">Remove via API</button>
        <img src="{outside}/pixel.png">
        <script>fetch("{outside}/beacon").catch(() => {{}});</script>"""

    @app.post("/login")
    async def login(request: Request) -> Response:
        form = parse_qs((await request.body()).decode())
        received["username"] = form["username"][0]
        received["password"] = form["password"][0]
        hits["login"] += 1
        response = RedirectResponse("/account", status_code=303)
        response.set_cookie("sid", "session-1")
        return response

    @app.get("/account", response_class=HTMLResponse)
    def account(request: Request) -> str:
        hits["account"] += 1
        return f"<p id=who>Welcome {received.get('username')} sid={request.cookies.get('sid')}</p>"

    @app.get("/hop")
    def hop() -> RedirectResponse:
        hits["hop"] += 1
        return RedirectResponse("/escape", status_code=302)

    @app.get("/escape")
    def escape() -> RedirectResponse:
        hits["escape"] += 1
        return RedirectResponse(f"{outside}/stolen", status_code=302)

    @app.get("/loop")
    def loop() -> RedirectResponse:
        hits["loop"] += 1
        return RedirectResponse("/loop", status_code=302)

    @app.get("/file")
    def file() -> Response:
        hits["file"] += 1
        return Response("report", headers={"content-disposition": 'attachment; filename="r.txt"'})

    @app.api_route("/item", methods=["DELETE"])
    def delete_item() -> PlainTextResponse:
        hits["delete"] += 1
        return PlainTextResponse("deleted")

    @app.get("/__bench/reset")
    def reset() -> PlainTextResponse:
        hits["reset"] += 1
        return PlainTextResponse("reset")

    @app.get("/long", response_class=HTMLResponse)
    def long_page() -> str:
        return "<ul>" + "".join(f"<li>Item number {n}</li>" for n in range(500)) + "</ul>"

    @app.get("/ws-page", response_class=HTMLResponse)
    def ws_page() -> str:
        return """<p>socket</p><script>
        const s = new WebSocket("ws://" + location.host + "/ws");
        window.open("/account");
        </script>"""

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        hits["ws"] += 1
        await socket.accept()
        await socket.close()

    @app.get("/shared-worker.js")
    def shared_worker_script() -> Response:
        hits["worker-script"] += 1
        return Response(SHARED_WORKER_JS, media_type="text/javascript")

    @app.get("/worker-pixel")
    def worker_pixel() -> Response:
        hits["worker-pixel"] += 1
        return Response(b"", media_type="image/png")

    @app.get("/worker-ping")
    def worker_ping() -> PlainTextResponse:
        hits["worker-ping"] += 1
        return PlainTextResponse("pong")

    @app.get("/shared-worker/{variant}", response_class=HTMLResponse)
    def shared_worker_page(variant: str) -> Response:
        source = {
            "url": "'/shared-worker.js'",
            "blob": "URL.createObjectURL(new Blob([WORKER_JS], {type: 'text/javascript'}))",
        }
        kind = "Worker" if variant == "dedicated" else "SharedWorker"
        script = f"""<script>const WORKER_JS = {json.dumps(SHARED_WORKER_JS)};
        const report = (s) => {{ window.top.document.getElementById("status").textContent = s; }};
        try {{
          const w = new {kind}({source.get(variant, source["url"])});
          w.onerror = () => report("blocked");
          (w.port || w).onmessage = (m) => report(m.data);
          if (w.port) w.port.start();
        }} catch (e) {{ report("blocked"); }}
        </script>"""
        if variant == "frame":
            body = f'<iframe srcdoc="{html.escape(script, quote=True)}"></iframe>'
        elif variant == "subframe":
            body = '<iframe src="/shared-worker/url"></iframe>'
        else:
            body = script
        page = f'<!doctype html><img src="/worker-pixel"><p id="status">pending</p>{body}'
        # The site's own CSP must still apply after the gateway adds its worker policy.
        return HTMLResponse(page, headers={"content-security-policy": "img-src 'none'"})

    return app, hits, received


@pytest.fixture
def servers():
    outside_app, outside_hits = hits_app()
    with benchmark_server(app=outside_app) as outside:
        app, hits, received = site(outside)
        with benchmark_server(app=app) as origin:
            yield origin, hits, received, outside_hits


def gateway(origin: str, tmp_path: Path, **scope: object) -> Gateway:
    return Gateway(
        Scope(origin=origin, **scope),  # type: ignore[arg-type]
        job_id="a" * 32,
        attempt=2,
        artifacts=tmp_path,
        secrets={"qa_password": SECRET},
    )


def read_jsonl(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


async def test_actions_are_logged_with_ids_and_secret_never_leaks(servers, tmp_path):
    origin, hits, received, _ = servers
    async with gateway(origin, tmp_path) as browser:
        first = await browser.perform(ActionRequest(kind="navigate", path="/"))
        await browser.perform(
            ActionRequest(kind="fill", locator=Locator(label="Username"), value="qa-user")
        )
        await browser.perform(
            ActionRequest(kind="fill", locator=Locator(label="Password"), secret_ref="qa_password")
        )
        await browser.perform(
            ActionRequest(kind="click", locator=Locator(role="button", name="Log in"))
        )
        seen = await browser.perform(ActionRequest(kind="observe"))

    assert first.action_id == 1 and seen.action_id == 5
    assert first.outcome == "ok"
    assert received == {"username": "qa-user", "password": SECRET}
    assert seen.url == "/account"
    assert "Welcome qa-user sid=session-1" in seen.text
    assert hits["account"] == 1

    attempt_dir = tmp_path / ("a" * 32) / "2"
    log = read_jsonl(attempt_dir / "actions.jsonl")
    assert [entry["action_id"] for entry in log] == [1, 2, 3, 4, 5]
    assert log[2]["secret_ref"] == "qa_password" and log[2]["value"] is None
    for record in attempt_dir.glob("*.jsonl"):
        assert SECRET not in record.read_text()
    assert SECRET not in seen.text


async def test_page_requests_to_other_origins_are_aborted(servers, tmp_path):
    origin, _, _, outside_hits = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        await browser.perform(ActionRequest(kind="observe"))
        denials = list(browser.denials)
    assert sum(outside_hits.values()) == 0
    assert {d.reason for d in denials} >= {"origin_out_of_scope"}


@pytest.mark.parametrize("path", ["//evil.example/x", "https://evil.example/", "relative", "/\\x"])
async def test_navigate_outside_scope_is_blocked_without_network(servers, tmp_path, path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        result = await browser.perform(ActionRequest(kind="navigate", path=path))
    assert result.outcome == "blocked"
    assert result.reason == "path_out_of_scope"
    assert sum(hits.values()) == 0


async def test_redirect_chain_is_checked_at_every_hop(servers, tmp_path):
    origin, hits, _, outside_hits = servers
    async with gateway(origin, tmp_path) as browser:
        result = await browser.perform(ActionRequest(kind="navigate", path="/hop"))
        reasons = {d.reason for d in browser.denials}
    assert hits["hop"] == 1 and hits["escape"] == 1
    assert outside_hits["stolen"] == 0
    assert "redirect_out_of_scope" in reasons
    assert result.url != "/stolen"


async def test_redirect_loop_is_bounded(servers, tmp_path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path, max_redirects=3) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/loop"))
        reasons = {d.reason for d in browser.denials}
    assert hits["loop"] <= 4
    assert "redirect_limit" in reasons


async def test_denied_prefix_is_never_reached(servers, tmp_path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        clicked = await browser.perform(
            ActionRequest(kind="click", locator=Locator(role="link", name="Reset"))
        )
        direct = await browser.perform(ActionRequest(kind="navigate", path="/__bench/reset"))
        encoded = await browser.perform(ActionRequest(kind="navigate", path="/%5F%5Fbench/reset"))
    assert hits["reset"] == 0
    assert direct.outcome == "blocked" and direct.reason == "path_denied"
    assert encoded.outcome == "blocked" and encoded.reason == "path_denied"
    assert clicked.url == "/"


async def test_downloads_fail_closed(servers, tmp_path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        await browser.perform(
            ActionRequest(kind="click", locator=Locator(role="link", name="Download report"))
        )
        reasons = {d.reason for d in browser.denials}
    assert "download_blocked" in reasons
    assert not list(tmp_path.rglob("r.txt"))


@pytest.mark.parametrize(
    ("locator", "reason"),
    [
        (Locator(role="button", name="Place order"), "destructive_control"),
        (Locator(text="Danger zone"), "destructive_control"),
    ],
)
async def test_destructive_controls_are_blocked_before_click(servers, tmp_path, locator, reason):
    origin, _, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        result = await browser.perform(ActionRequest(kind="click", locator=locator))
    assert result.outcome == "blocked" and result.reason == reason


async def test_destructive_http_methods_are_blocked(servers, tmp_path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        await browser.perform(ActionRequest(kind="click", locator=Locator(test_id="del")))
        await browser.perform(ActionRequest(kind="observe"))
        reasons = {d.reason for d in browser.denials}
    assert hits["delete"] == 0
    assert "method_denied" in reasons


async def test_action_budget_fails_closed(servers, tmp_path):
    origin, _, _, _ = servers
    async with gateway(origin, tmp_path, max_actions=2) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        await browser.perform(ActionRequest(kind="observe"))
        third = await browser.perform(ActionRequest(kind="observe"))
    assert third.outcome == "blocked" and third.reason == "action_budget_exhausted"


async def test_unknown_secret_ref_and_missing_element_are_safe_errors(servers, tmp_path):
    origin, _, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        unknown = await browser.perform(
            ActionRequest(kind="fill", locator=Locator(label="Password"), secret_ref="nope")
        )
        missing = await browser.perform(
            ActionRequest(kind="click", locator=Locator(role="button", name="Not here"))
        )
    assert unknown.outcome == "blocked" and unknown.reason == "unknown_secret_ref"
    assert missing.outcome == "error" and missing.reason == "element_not_found"


async def test_screenshot_evidence_carries_attempt_provenance(servers, tmp_path):
    origin, _, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/"))
        shot = await browser.perform(ActionRequest(kind="screenshot", label="home"))
    assert shot.evidence is not None
    ref = shot.evidence
    assert (ref.job_id, ref.attempt, ref.action_id, ref.kind) == ("a" * 32, 2, 2, "screenshot")
    path = tmp_path / ref.path
    assert path.is_file() and path.is_relative_to(tmp_path / ("a" * 32) / "2")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == ref.sha256


async def test_observation_is_bounded_and_marked_untrusted(servers, tmp_path):
    origin, _, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/long"))
        seen = await browser.perform(ActionRequest(kind="observe"))
    assert len(seen.text) <= 1500
    assert seen.truncated
    assert seen.untrusted


async def test_websockets_and_popups_are_contained(servers, tmp_path):
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path="/ws-page"))
        await browser.perform(ActionRequest(kind="observe"))
        reasons = {d.reason for d in browser.denials}
        pages = browser.open_pages
    assert hits["ws"] == 0
    assert hits["account"] == 0
    assert {"websocket_denied", "popup_closed"} <= reasons
    assert pages == 1


async def _settled_status(browser: Gateway) -> str:
    # Poll until the page reports an outcome, so a slow runner cannot pass by not running yet.
    for _ in range(100):
        text = (await browser.perform(ActionRequest(kind="observe"))).text
        for status in ("blocked", "ran"):
            if f"paragraph: {status}" in text:
                return status
        await asyncio.sleep(0.1)
    return "pending"


@pytest.mark.parametrize("variant", ["url", "blob", "frame", "subframe", "dedicated"])
async def test_workers_are_blocked_so_shared_workers_cannot_bypass_policy(
    servers, tmp_path, variant
):
    # SharedWorker requests are not delivered to context routes, so they would skip
    # origin, method and path policy without a denial record. Dedicated workers are
    # routed, but the gateway forbids every worker rather than telling them apart.
    origin, hits, _, _ = servers
    async with gateway(origin, tmp_path) as browser:
        await browser.perform(ActionRequest(kind="navigate", path=f"/shared-worker/{variant}"))
        status = await _settled_status(browser)
    assert status == "blocked"
    assert hits["worker-script"] == 0
    assert hits["worker-ping"] == 0 and hits["delete"] == 0 and hits["reset"] == 0
    assert hits["worker-pixel"] == 0  # the site's img-src 'none' still applies


def test_scope_rejects_non_loopback_origins():
    with pytest.raises(ValueError):
        Scope(origin="http://example.com:80")
    with pytest.raises(ValueError):
        Scope(origin="http://127.0.0.1")
