"""Scoped browser gateway: the only way a QA worker touches a page.

The gateway owns the browser, the network policy and the authoritative action log.
Workers send typed `ActionRequest`s and receive bounded, untrusted observations.
Policy is enforced on every request the browser makes, including each redirect hop.
"""

import asyncio
import contextlib
import hashlib
import html
import json
import re
import shlex
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import IO, Literal, Self
from urllib.parse import unquote, urljoin, urlsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    Request,
    Route,
    WebSocketRoute,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator as PageLocator
from playwright.async_api import TimeoutError as PlaywrightTimeout
from pydantic import Field, field_validator, model_validator

from src.control_plane.models import JobRequest, StrictModel

OBSERVATION_LIMIT = 1500
# How long a page must go without network activity to count as settled, when a scope asks.
_QUIET_SECONDS = 0.5
_TRUNCATED = "\n[observation truncated]"
_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")
_LABEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_PATH = re.compile(r"/(?![/\\])[^\\\s]*")
# Defense in depth on top of the network policy. Matched against an element's visible name.
_DESTRUCTIVE = re.compile(
    r"\b(place order|pay|pay now|purchase|buy now|confirm payment|delete account|"
    r"close account|transfer funds)\b",
    re.IGNORECASE,
)
_KEYS = frozenset(
    {"Enter", "Tab", "Escape", "Backspace", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"}
)
_ROLES = frozenset(
    {
        "button",
        "link",
        "textbox",
        "searchbox",
        "checkbox",
        "radio",
        "combobox",
        "listbox",
        "option",
        "spinbutton",
        "heading",
        "tab",
        "menuitem",
        "row",
        "cell",
        "img",
        "list",
        "listitem",
        "status",
        "alert",
    }
)
_SAFE_METHODS = frozenset({"GET", "HEAD"})
_POST_TYPES = frozenset({"document", "xhr", "fetch"})
# Shared workers' requests never reach context routes, so policy could not see them.
# Every served document forbids workers. Policies only combine more strictly, and
# about:blank, srcdoc, data: and blob: documents inherit the policy of their creator.
_WORKER_POLICY = "worker-src 'none'"
# Routed requests are fetched by Playwright and fulfilled, so Chromium's own network stack
# never needs to send anything. Some requests skip context routes entirely (speculation-rules
# prefetch and prerender, audio worklets). Chromium is pointed at a per-gateway sink proxy,
# including for loopback, and the sink refuses and records every request it receives.
_SINK_REFUSAL = b"HTTP/1.1 403 Forbidden\r\ncontent-length: 0\r\nconnection: close\r\n\r\n"
_SINK_HEAD_LIMIT = 16 * 1024
_SINK_TIMEOUT_S = 5.0
_SINK_TARGET_LIMIT = 2048
_SINK_METHOD = re.compile(r"[A-Z]{1,16}")
# Closing a socket with unread input makes TCP send a reset, which can destroy the refusal
# before the client reads it. The sink half-closes and discards a bounded tail first.
_SINK_DISCARD_LIMIT = 4 * 1024 * 1024
_SINK_LINGER_S = 1.0

ActionKind = Literal["navigate", "click", "fill", "select", "press", "observe", "screenshot"]
Outcome = Literal["ok", "blocked", "error"]
_FIELDS: dict[str, frozenset[str]] = {
    "navigate": frozenset({"path"}),
    "click": frozenset({"locator"}),
    "fill": frozenset({"locator", "value", "secret_ref"}),
    "select": frozenset({"locator", "value"}),
    "press": frozenset({"key", "locator"}),
    "observe": frozenset(),
    "screenshot": frozenset({"label"}),
}
_REQUIRED: dict[str, frozenset[str]] = {
    "navigate": frozenset({"path"}),
    "click": frozenset({"locator"}),
    "fill": frozenset({"locator"}),
    "select": frozenset({"locator", "value"}),
    "press": frozenset({"key"}),
    "observe": frozenset(),
    "screenshot": frozenset({"label"}),
}


class Scope(StrictModel):
    """Trusted, operator-owned limits for one attempt. Never derived from page content."""

    origin: str
    denied_path_prefixes: tuple[str, ...] = ("/__bench/",)
    max_actions: int = Field(default=60, ge=1, le=500)
    max_redirects: int = Field(default=5, ge=0, le=10)
    action_timeout_ms: int = Field(default=5000, ge=100, le=30000)
    record_trace: bool = False
    # Page options for targets other than the benchmark shop. A real shop's pages run longer
    # than the default observation, and some update in place with JavaScript after a click.
    observation_limit: int = Field(default=OBSERVATION_LIMIT, ge=500, le=8000)
    wait_for_network_idle: bool = False

    @field_validator("origin")
    @classmethod
    def benchmark_origin(cls, value: str) -> str:
        # Reuse the loopback benchmark policy until external targets have egress isolation.
        return JobRequest(target_url=value, authorized=True).target_url

    @field_validator("denied_path_prefixes")
    @classmethod
    def absolute_prefixes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not prefix.startswith("/") for prefix in value):
            raise ValueError("denied prefixes must be absolute paths")
        return tuple(prefix.lower() for prefix in value)


class Locator(StrictModel):
    """Semantic element reference. No CSS or XPath, so steps replay on a fresh page."""

    role: str | None = None
    name: str | None = Field(default=None, max_length=100)
    label: str | None = Field(default=None, max_length=100)
    text: str | None = Field(default=None, max_length=100)
    test_id: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def one_strategy(self) -> Self:
        chosen = [k for k in ("role", "label", "text", "test_id") if getattr(self, k) is not None]
        if len(chosen) != 1:
            raise ValueError("locator needs exactly one of role, label, text or test_id")
        if self.name is not None and self.role is None:
            raise ValueError("name is only valid with role")
        if self.role is not None and self.role not in _ROLES:
            raise ValueError("unsupported role")
        return self


class ActionRequest(StrictModel):
    kind: ActionKind
    path: str | None = Field(default=None, max_length=300)
    locator: Locator | None = None
    value: str | None = Field(default=None, max_length=200)
    secret_ref: str | None = None
    key: str | None = None
    label: str | None = None

    @model_validator(mode="after")
    def fields_match_kind(self) -> Self:
        present = {
            name
            for name in ("path", "locator", "value", "secret_ref", "key", "label")
            if getattr(self, name) is not None
        }
        if present - _FIELDS[self.kind] or _REQUIRED[self.kind] - present:
            raise ValueError("fields do not match action kind")
        if self.kind == "fill" and (self.value is None) == (self.secret_ref is None):
            raise ValueError("fill needs exactly one of value or secret_ref")
        if self.secret_ref is not None and not _NAME.fullmatch(self.secret_ref):
            raise ValueError("invalid secret_ref")
        if self.key is not None and self.key not in _KEYS:
            raise ValueError("unsupported key")
        if self.label is not None and not _LABEL.fullmatch(self.label):
            raise ValueError("invalid label")
        return self


class EvidenceRef(StrictModel):
    kind: Literal["screenshot", "trace"]
    path: str  # POSIX path relative to the artifacts root: <job>/<attempt>/<file>
    sha256: str
    job_id: str
    attempt: int
    action_id: int | None
    sensitive: bool = False  # traces record typed values, including synthetic secrets


class ActionResult(StrictModel):
    action_id: int
    kind: ActionKind
    outcome: Outcome
    reason: str | None = None
    url: str
    text: str = ""
    truncated: bool = False
    untrusted: Literal[True] = True
    evidence: EvidenceRef | None = None


class Denial(StrictModel):
    utc: str
    action_id: int | None
    reason: str
    method: str
    resource_type: str
    target: str  # scheme://host:port/path without query, or the scheme for opaque URLs


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Gateway:
    """One attempt's browser. Use as an async context manager."""

    def __init__(
        self,
        scope: Scope,
        *,
        job_id: str,
        attempt: int,
        artifacts: Path,
        secrets: Mapping[str, str] | None = None,
        isolate_network: bool = False,
    ):
        if not re.fullmatch(r"[0-9a-f]{32}", job_id) or attempt < 1:
            raise ValueError("invalid_attempt_identity")
        self.scope = scope
        self._isolate_network = isolate_network
        self.job_id = job_id
        self.attempt = attempt
        self.root = artifacts.resolve()
        self.directory = self.root / job_id / str(attempt)
        self._secrets = dict(secrets or {})
        if any(not _NAME.fullmatch(name) or not value for name, value in self._secrets.items()):
            raise ValueError("invalid_secrets")
        self._origin = urlsplit(scope.origin)
        self.denials: list[Denial] = []
        self.evidence: list[EvidenceRef] = []
        self._count = 0
        self._current: int | None = None
        self._document_denial: str | None = None
        self._redirects = 0
        self._redirect_pending = False
        self._landing: str | None = None
        self._secret_fields: list[PageLocator] = []
        self._background: set[asyncio.Task[None]] = set()
        self._in_flight = 0
        self._last_network = 0.0
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._actions: IO[str] | None = None
        self._network: IO[str] | None = None
        self._sink: asyncio.Server | None = None
        self._sink_tasks: set[asyncio.Task[None]] = set()
        self._egress_port: int | None = None
        self._chromium_home: TemporaryDirectory[str] | None = None

    # Lifecycle

    async def __aenter__(self) -> Self:
        self.directory.mkdir(parents=True, exist_ok=True)
        # Exclusive creation: an attempt's log is never overwritten or appended by a replay.
        self._actions = (self.directory / "actions.jsonl").open("x", encoding="utf-8")
        self._network = (self.directory / "network.jsonl").open("x", encoding="utf-8")
        try:
            self._sink = await asyncio.start_server(
                self._refuse_unrouted, "127.0.0.1", 0, limit=_SINK_HEAD_LIMIT
            )
            self._egress_port = self._sink.sockets[0].getsockname()[1]
            self._playwright = await async_playwright().start()
            # Raw switches, not Playwright's proxy option: that option would also send
            # route.fetch through the sink. "<-loopback>" removes Chromium's implicit bypass.
            wrapper_dir = None
            if self._isolate_network:
                self._chromium_home = TemporaryDirectory(prefix="qa-chromium-")
                wrapper_dir = self._chromium_home.name
            executable = None
            if wrapper_dir is not None:
                # Chromium keeps its native sandbox. Playwright's trusted route.fetch
                # stays outside this network namespace and fulfills allowed requests.
                executable = Path(wrapper_dir) / "chromium"
                target = shlex.quote(self._playwright.chromium.executable_path)
                executable.write_text(
                    "#!/bin/sh\nexec /usr/bin/unshare --user --map-current-user "
                    f'--net -- {target} "$@"\n',
                    encoding="utf-8",
                )
                executable.chmod(0o700)
            self._browser = await self._playwright.chromium.launch(
                executable_path=executable,
                env={"PATH": "/usr/bin:/bin", "HOME": wrapper_dir} if wrapper_dir else None,
                headless=True,
                chromium_sandbox=True,
                args=[
                    f"--proxy-server=http://127.0.0.1:{self._egress_port}",
                    "--proxy-bypass-list=<-loopback>",
                    # WebRTC's STUN/TURN is UDP, which no HTTP proxy sees. Forbid it.
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ],
            )
            context = await self._browser.new_context(
                service_workers="block", accept_downloads=False
            )
            self._context = context
            await context.route("**/*", self._route)
            await context.route_web_socket("**/*", self._websocket)
            if self.scope.record_trace:
                await context.tracing.start(screenshots=True, snapshots=True)
            self._page = await context.new_page()
            self._page.set_default_timeout(self.scope.action_timeout_ms)
            self._page.set_default_navigation_timeout(self.scope.action_timeout_ms)
            if self.scope.wait_for_network_idle:
                self._page.on("request", self._request_started)
                self._page.on("requestfinished", self._request_ended)
                self._page.on("requestfailed", self._request_ended)
            # Registered after the main page so only later pages count as popups.
            context.on("page", self._popup)
        except BaseException:
            await self._close()
            raise
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._close()

    async def _close(self) -> None:
        try:
            if self._background:
                await asyncio.gather(*self._background, return_exceptions=True)
            if self._context is not None and self.scope.record_trace:
                with _suppress_browser_errors():
                    path = self.directory / "trace.zip"
                    await self._context.tracing.stop(path=str(path))
                    self.evidence.append(self._evidence("trace", path, None, sensitive=True))
            if self._context is not None:
                with _suppress_browser_errors():
                    await self._context.close()
            if self._browser is not None:
                with _suppress_browser_errors():
                    await self._browser.close()
        finally:
            if self._playwright is not None:
                await self._playwright.stop()
            if self._sink is not None:
                self._sink.close()
                for task in self._sink_tasks:
                    task.cancel()
                await asyncio.gather(*self._sink_tasks, return_exceptions=True)
                self._sink = None
            for handle in (self._actions, self._network):
                if handle is not None:
                    handle.close()
            if self._chromium_home is not None:
                self._chromium_home.cleanup()
                self._chromium_home = None
            self._playwright = self._browser = self._context = self._page = None

    @property
    def open_pages(self) -> int:
        return len(self._context.pages) if self._context is not None else 0

    # Actions

    async def perform(self, request: ActionRequest) -> ActionResult:
        page = self._require_page()
        self._count += 1
        action_id = self._count
        self._current = action_id
        self._document_denial = None
        try:
            if self._count > self.scope.max_actions:
                result = self._result(request, "blocked", "action_budget_exhausted")
            else:
                result = await self._dispatch(page, request)
        finally:
            self._current = None
        if self._background:
            await asyncio.gather(*self._background, return_exceptions=True)
        self._log(request, result)
        return result

    async def _dispatch(self, page: Page, request: ActionRequest) -> ActionResult:
        try:
            match request.kind:
                case "navigate":
                    return await self._navigate(page, request)
                case "observe":
                    return await self._observe(page, request)
                case "screenshot":
                    return await self._screenshot(page, request)
                case _:
                    return await self._interact(page, request)
        except PlaywrightTimeout:
            return self._result(request, "error", "timeout")
        except PlaywrightError as error:
            code = "ambiguous_element" if "strict mode violation" in str(error) else "browser_error"
            return self._result(request, "error", code)

    async def _navigate(self, page: Page, request: ActionRequest) -> ActionResult:
        path = request.path or ""
        if not _PATH.fullmatch(path):
            return self._result(request, "blocked", "path_out_of_scope")
        target = urljoin(self.scope.origin + "/", path)
        if not self._in_scope(target):
            return self._result(request, "blocked", "path_out_of_scope")
        if self._denied(target):
            return self._result(request, "blocked", "path_denied")
        try:
            await page.goto(target, wait_until="domcontentloaded")
        except PlaywrightError:
            if self._document_denial is None:
                raise
        await self._settle(page)
        return self._after_navigation(request)

    async def _interact(self, page: Page, request: ActionRequest) -> ActionResult:
        assert request.locator is not None or request.kind == "press"
        element = self._element(page, request.locator) if request.locator else None
        if element is not None:
            try:
                await element.wait_for(state="visible")
            except PlaywrightTimeout:
                return self._result(request, "error", "element_not_found")
        match request.kind:
            case "click":
                assert element is not None
                if await self._destructive(element):
                    return self._result(request, "blocked", "destructive_control")
                await element.click()
            case "fill":
                assert element is not None
                if request.secret_ref is not None:
                    secret = self._secrets.get(request.secret_ref)
                    if secret is None:
                        return self._result(request, "blocked", "unknown_secret_ref")
                    # A secret may only enter a password input, never a field the page echoes.
                    if not await element.evaluate(
                        "e => e instanceof HTMLInputElement && e.type === 'password'"
                    ):
                        return self._result(request, "blocked", "secret_target_not_password")
                    await element.fill(secret)
                    self._secret_fields.append(element)
                else:
                    await element.fill(request.value or "")
            case "select":
                assert element is not None
                await element.select_option(label=request.value)
            case "press":
                assert request.key is not None
                if request.key == "Enter":
                    denial = await self._enter_denial(page, element)
                    if denial is not None:
                        return self._result(request, "blocked", denial)
                    # Press the inspected target through a locator: unlike the raw keyboard,
                    # it waits for a navigation the key starts, such as a form submit.
                    await page.locator(":focus").press(request.key)
                elif element is not None:
                    await element.press(request.key)
                else:
                    await page.keyboard.press(request.key)
        await self._settle(page)
        return self._after_navigation(request)

    def _request_started(self, _request: object) -> None:
        self._in_flight += 1
        self._last_network = asyncio.get_running_loop().time()

    def _request_ended(self, _request: object) -> None:
        self._in_flight = max(self._in_flight - 1, 0)
        self._last_network = asyncio.get_running_loop().time()

    async def _observe(self, page: Page, request: ActionRequest) -> ActionResult:
        await self._settle(page)
        text = self._redact(await page.locator("body").aria_snapshot())
        limit = self.scope.observation_limit
        truncated = len(text) > limit
        if truncated:
            text = text[: limit - len(_TRUNCATED)] + _TRUNCATED
        return self._result(request, "ok", text=text, truncated=truncated)

    async def _screenshot(self, page: Page, request: ActionRequest) -> ActionResult:
        await self._settle(page)
        assert self._current is not None
        path = self.directory / f"{self._current:03d}-{request.label}.png"
        await page.screenshot(path=str(path), mask=self._secret_fields)
        evidence = self._evidence("screenshot", path, self._current)
        self.evidence.append(evidence)
        return self._result(request, "ok", evidence=evidence)

    def _after_navigation(self, request: ActionRequest) -> ActionResult:
        if self._document_denial is not None:
            return self._result(request, "blocked", self._document_denial)
        return self._result(request, "ok")

    async def _settle(self, page: Page) -> None:
        """Wait until a gateway-mediated redirect chain has landed and its page has loaded.

        Serving the final document is not enough: the browser commits it a moment later, and
        an action sent in that gap interrupts the navigation (seen on Linux CI).
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.scope.action_timeout_ms / 1000
        try:
            while self._redirect_pending and loop.time() < deadline:
                await asyncio.sleep(0.02)
            landing = self._landing
            # Playwright treats a timeout of 0 as "no timeout", so keep at least 1 ms.
            remaining_ms = max((deadline - loop.time()) * 1000, 1.0)
            if landing is not None:
                await page.wait_for_url(
                    landing, wait_until="domcontentloaded", timeout=remaining_ms
                )
                if self._landing == landing:
                    self._landing = None
            else:
                await page.wait_for_load_state("domcontentloaded", timeout=remaining_ms)
            if self.scope.wait_for_network_idle:
                # The page may still be fetching, then rewriting itself (an in-place cart
                # update). Wait until no request has been open for a moment, within the same
                # deadline. Playwright's own "networkidle" state cannot be waited for twice.
                while loop.time() < deadline and (
                    self._in_flight or loop.time() - self._last_network < _QUIET_SECONDS
                ):
                    await asyncio.sleep(0.02)
        except PlaywrightError:
            pass  # best effort; the next action reports its own outcome
        if self._background:
            await asyncio.gather(*self._background, return_exceptions=True)

    def _element(self, page: Page, locator: Locator) -> PageLocator:
        if locator.role is not None:
            return page.get_by_role(locator.role, name=locator.name, exact=True)  # type: ignore[arg-type]
        if locator.label is not None:
            return page.get_by_label(locator.label, exact=True)
        if locator.text is not None:
            return page.get_by_text(locator.text, exact=True)
        assert locator.test_id is not None
        return page.get_by_test_id(locator.test_id)

    async def _enter_denial(self, page: Page, element: PageLocator | None) -> str | None:
        if element is not None:
            if await self._destructive(element):
                return "destructive_control"
            await element.focus()
        # Inspect the browser's actual target. Pressing on a locator can move focus to
        # another control, including the submitter of a form.
        focused = page.locator(":focus")
        if await focused.count() != 1:
            return "keyboard_target_missing"
        if await self._destructive(focused, implicit_submit=True):
            return "destructive_control"
        return None

    @staticmethod
    async def _destructive(element: PageLocator, *, implicit_submit: bool = False) -> bool:
        controls = await element.evaluate(
            """(e, implicit) => {
                const describe = control => [
                    control.hasAttribute('data-qa-destructive'),
                    [control.innerText, control.value, control.getAttribute('aria-label'),
                     control.getAttribute('title')].filter(Boolean).join(' ')
                ];
                const result = [describe(e)];
                // A form input may activate the first submit button associated with its form.
                if (implicit && e instanceof HTMLInputElement && e.form && !e.matches(
                    'input[type=submit], input[type=image]'
                )) {
                    const controls = e.ownerDocument.querySelectorAll(
                        'button, input[type=submit], input[type=image]'
                    );
                    const submitter = Array.from(controls).find(
                        control => control.form === e.form &&
                                   ['submit', 'image'].includes(control.type)
                    );
                    if (submitter) result.push(describe(submitter));
                }
                return result;
            }""",
            implicit_submit,
        )
        return any(marked or _DESTRUCTIVE.search(name) for marked, name in controls)

    # Network policy

    def _in_scope(self, url: str) -> bool:
        parts = urlsplit(url)
        return (
            parts.scheme == self._origin.scheme
            and parts.hostname == self._origin.hostname
            and parts.port == self._origin.port
            and parts.username is None
            and parts.password is None
        )

    def _denied(self, url: str) -> bool:
        # The server decodes percent escapes that the browser forwards unchanged.
        path = unquote(urlsplit(url).path).lower()
        return any(path.startswith(prefix) for prefix in self.scope.denied_path_prefixes)

    async def _route(self, route: Route) -> None:
        request = route.request
        # Context routes can receive a new page's first navigation before its
        # Page event (and sometimes before its Frame object). Deny before fetch.
        try:
            owned = request.frame.page is self._page
        except PlaywrightError:
            owned = False
        if not owned:
            self._deny("popup_closed", request.method, request.resource_type, request.url)
            with _suppress_browser_errors():
                await route.abort("blockedbyclient")
            return
        reason = self._request_denial(request)
        if reason is not None:
            await self._refuse(route, reason)
            return
        try:
            response = await route.fetch(max_redirects=0, timeout=self.scope.action_timeout_ms)
        except PlaywrightError:
            with _suppress_browser_errors():
                await route.abort("failed")
            return
        try:
            if 300 <= response.status < 400:
                await self._redirect(route, response.headers.get("location"), response)
                return
            headers = response.headers
            if request.resource_type == "document":
                site_policy = headers.get("content-security-policy")
                headers["content-security-policy"] = (
                    f"{site_policy}, {_WORKER_POLICY}" if site_policy else _WORKER_POLICY
                )
                disposition = response.headers.get("content-disposition", "")
                if disposition.strip().lower().startswith("attachment"):
                    await self._refuse(route, "download_blocked")
                    return
                if self._main_frame(request):
                    self._redirects = 0
                    if self._redirect_pending:
                        self._landing = request.url
                    self._redirect_pending = False
            await route.fulfill(response=response, headers=headers)
        finally:
            with _suppress_browser_errors():
                await response.dispose()

    def _request_denial(self, request: Request) -> str | None:
        if not self._in_scope(request.url):
            return "origin_out_of_scope"
        if self._denied(request.url):
            return "path_denied"
        method = request.method.upper()
        if method in _SAFE_METHODS:
            return None
        if method == "POST" and request.resource_type in _POST_TYPES:
            return None
        return "method_denied"

    async def _redirect(self, route: Route, location: str | None, response: object) -> None:
        request = route.request
        target = urljoin(request.url, location) if location else None
        if target is None or not self._in_scope(target):
            await self._refuse(route, "redirect_out_of_scope")
            return
        if self._denied(target):
            await self._refuse(route, "path_denied")
            return
        if request.resource_type != "document":
            # A subresource redirect would be followed by the browser without routing.
            await self._refuse(route, "subresource_redirect_blocked")
            return
        if self._redirects >= self.scope.max_redirects:
            await self._refuse(route, "redirect_limit")
            return
        self._redirects += 1
        if self._main_frame(request):
            self._redirect_pending = True
            self._landing = None
        # The browser would follow a fulfilled 3xx without routing the next hop.
        # A refresh page turns the hop into a new navigation that passes this policy again.
        headers = {"content-type": "text/html; charset=utf-8", "cache-control": "no-store"}
        cookies = [
            header["value"]
            for header in getattr(response, "headers_array", [])
            if header["name"].lower() == "set-cookie"
        ]
        if cookies:
            headers["set-cookie"] = "\n".join(cookies)
        body = (
            "<!doctype html><meta http-equiv=refresh "
            f'content="0;url={html.escape(target, quote=True)}">'
        )
        await route.fulfill(status=200, headers=headers, body=body)

    async def _refuse(self, route: Route, reason: str) -> None:
        request = route.request
        self._deny(reason, request.method, request.resource_type, request.url)
        if request.resource_type == "document":
            if self._main_frame(request):
                self._document_denial = self._document_denial or reason
                self._redirect_pending = False
                self._landing = None
            # 204 keeps the current page instead of committing a browser error page.
            await route.fulfill(status=204, body="")
        else:
            await route.abort("blockedbyclient")

    @staticmethod
    def _main_frame(request: Request) -> bool:
        try:
            return request.is_navigation_request() and request.frame.parent_frame is None
        except PlaywrightError:
            return False

    async def _websocket(self, socket: WebSocketRoute) -> None:
        # Never call connect_to_server(): the socket stays local and is closed.
        self._deny("websocket_denied", "GET", "websocket", socket.url)
        await socket.close()

    async def _refuse_unrouted(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._sink_tasks.add(task)
            task.add_done_callback(self._sink_tasks.discard)
        try:
            try:
                head = await asyncio.wait_for(
                    reader.readuntil(b"\r\n\r\n"), timeout=_SINK_TIMEOUT_S
                )
            except asyncio.IncompleteReadError as error:
                head = error.partial
            except asyncio.LimitOverrunError:
                head = await reader.read(_SINK_HEAD_LIMIT)
            except TimeoutError:
                head = b""
            if head:
                method, target = _unrouted_request(head)
                self._deny("unrouted_request", method, "unrouted", target)
            writer.write(_SINK_REFUSAL)
            await writer.drain()
            if writer.can_write_eof():
                writer.write_eof()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(_discard(reader, _SINK_DISCARD_LIMIT), _SINK_LINGER_S)
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError, OSError):
                await writer.wait_closed()

    def _popup(self, page: Page) -> None:
        self._deny("popup_closed", "GET", "page", page.url)
        task = asyncio.ensure_future(_close_page(page))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    # Records

    def _deny(self, reason: str, method: str, resource_type: str, url: str) -> None:
        parts = urlsplit(url)
        target = (
            f"{parts.scheme}://{parts.netloc}{parts.path}" if parts.netloc else f"{parts.scheme}:"
        )
        denial = Denial(
            utc=_now(),
            action_id=self._current,
            reason=reason,
            method=method,
            resource_type=resource_type,
            target=self._redact(target),
        )
        self.denials.append(denial)
        if self._network is not None:
            self._network.write(denial.model_dump_json() + "\n")
            self._network.flush()

    def _result(
        self,
        request: ActionRequest,
        outcome: Outcome,
        reason: str | None = None,
        *,
        text: str = "",
        truncated: bool = False,
        evidence: EvidenceRef | None = None,
    ) -> ActionResult:
        assert self._current is not None
        return ActionResult(
            action_id=self._current,
            kind=request.kind,
            outcome=outcome,
            reason=reason,
            url=self._page_url(),
            text=text,
            truncated=truncated,
            evidence=evidence,
        )

    def _page_url(self) -> str:
        if self._page is None:
            return "closed"
        url = self._page.url
        if url == "about:blank":
            return url
        if not self._in_scope(url):
            return "outside-scope"
        parts = urlsplit(url)
        # A page can reflect typed secrets into its URL; the agent sees the reference only.
        return self._redact(parts.path + (f"?{parts.query}" if parts.query else ""))

    def _log(self, request: ActionRequest, result: ActionResult) -> None:
        assert self._actions is not None
        entry = {
            "utc": _now(),
            "job_id": self.job_id,
            "attempt": self.attempt,
            **request.model_dump(mode="json"),
            **result.model_dump(mode="json", exclude={"text", "kind", "untrusted"}),
        }
        self._actions.write(self._redact(json.dumps(entry)) + "\n")
        self._actions.flush()

    def _redact(self, text: str) -> str:
        for name, value in self._secrets.items():
            text = text.replace(value, f"[secret:{name}]")
        return text

    def _evidence(
        self, kind: Literal["screenshot", "trace"], path: Path, action_id: int | None, **extra: bool
    ) -> EvidenceRef:
        return EvidenceRef(
            kind=kind,
            path=path.relative_to(self.root).as_posix(),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            job_id=self.job_id,
            attempt=self.attempt,
            action_id=action_id,
            **extra,
        )

    def _require_page(self) -> Page:
        if self._page is None:
            raise RuntimeError("gateway_not_open")
        return self._page


def _unrouted_request(head: bytes) -> tuple[str, str]:
    """Method and URL from a proxy request line, bounded and never trusted."""
    line = head.split(b"\r\n", 1)[0][:_SINK_TARGET_LIMIT].decode("latin-1")
    parts = line.split(" ")
    method = parts[0] if parts and _SINK_METHOD.fullmatch(parts[0]) else "INVALID"
    target = parts[1] if len(parts) == 3 else ""
    if method == "CONNECT" and target:
        return method, f"tunnel://{target}"
    if target.startswith(("http://", "https://", "ws://", "wss://")):
        return method, target
    return method, "invalid:"


async def _discard(reader: asyncio.StreamReader, limit: int) -> None:
    """Read and drop input until EOF or until limit bytes have been dropped."""
    while limit > 0:
        chunk = await reader.read(min(limit, 64 * 1024))
        if not chunk:
            return
        limit -= len(chunk)


async def _close_page(page: Page) -> None:
    with _suppress_browser_errors():
        await page.close()


class _suppress_browser_errors:
    def __enter__(self) -> None:
        return None

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        return kind is not None and issubclass(kind, PlaywrightError)
