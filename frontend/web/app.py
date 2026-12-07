"""Server-rendered web tier: login, tenant-scoped jobs, progress, cancel, result and screenshots,
and, for configured operators, the control plane's approval queue (#7).

Users never reach the control-plane API directly. This app authenticates them, records which
tenant owns each job, and answers 404 for anything another tenant owns. The target is fixed by
the operator; no form field can change it.

Operators are the users named in `operator_tokens`, each with their own API bearer token, so the
API's audit names the person who decided. The token stays on this server: the browser only ever
holds the session cookie and the CSRF token. Before every approval page or decision, the web tier
asks the API whose token it is, and goes on only if that tenant and actor are the logged-in user's
tenant and username. The API must then be a fixed loopback origin.
"""

import hashlib
import hmac
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.responses import Response

from benchmark.shop.controls import SHOP_CONTROLS, Control
from frontend.web.client import ApiError, ControlPlaneClient
from frontend.web.deep_scan import dashboard, launch, money
from frontend.web.job_errors import explain
from frontend.web.operators import valid_token
from frontend.web.users import LoginLimits, Session, UserStore
from src.reporting.report import describe_action

_COOKIE = "qa_session"
_DEFAULT_LIMITS = LoginLimits()
_JOB = re.compile(r"[0-9a-f]{32}")
_APPROVAL = re.compile(r"[0-9a-f]{32}")
_DECISIONS = ("approved", "denied")
_SCREENSHOT = re.compile(r"[A-Za-z0-9_-]{1,64}\.png")
_ACTIVE = {"PENDING", "RUNNING"}
# Rehearsals saw the report 3 to 12 s after the detector; two minutes means the verifier
# is stuck, so the page stops promising a result that is not coming.
_VERIFICATION_LIMIT_SECONDS = 120.0
type Detector = Literal["scripted", "ai-model"]
_AI_MODEL = "OpenAI gpt-5.4-mini"
_AI_JOB_SECONDS = 90
_HEADERS = {
    "content-security-policy": "default-src 'self'; img-src 'self'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
}
_STYLE = (Path(__file__).parent / "style.css").read_text()


async def _form(request: Request) -> dict[str, str]:
    fields = parse_qs((await request.body()).decode("utf-8", "replace"), keep_blank_values=True)
    return {key: values[0] for key, values in fields.items()}


def create_web(
    *,
    users: UserStore,
    api_url: str,
    target_url: str,
    artifacts: Path,
    session_ttl_seconds: float = 8 * 3600,
    secure_cookies: bool = False,
    journeys: tuple[str, ...] = ("login",),
    verification_artifacts: Path | None = None,
    clock: Callable[[], float] = time.time,
    login_limits: LoginLimits = _DEFAULT_LIMITS,
    verification_timeout_seconds: float = _VERIFICATION_LIMIT_SECONDS,
    operator_tokens: Mapping[str, str] | None = None,
    controls: Mapping[str, Mapping[str, Control]] = SHOP_CONTROLS,
    site_name: str = "Offline benchmark",
    detector: Detector = "scripted",
    deep_scan_token: str | None = None,
    ai_job_cap: int = 500_000,
    ai_total_cap: int = 5_000_000,
) -> FastAPI:
    api = ControlPlaneClient(api_url)
    operators = _operator_tokens(operator_tokens or {})
    if operators and not api.loopback:
        raise ValueError("operator_api_not_loopback")
    if deep_scan_token and (not valid_token(deep_scan_token) or not api.loopback):
        raise ValueError("invalid_deep_scan_web_configuration")
    root = artifacts.resolve()
    # The API's shop verifier writes under <artifacts>/verification (src/api/app.py).
    verifier_root = (verification_artifacts or artifacts / "verification").resolve()
    app = FastAPI(title="AI Website QA Team", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in _HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    def shown_state(job: dict[str, Any], report: dict[str, Any] | None) -> str:
        return _display_state(job, report, now=clock(), limit=verification_timeout_seconds)

    def current(request: Request) -> Session | None:
        return users.session(request.cookies.get(_COOKIE))

    def page(
        title: str,
        body: str,
        session: Session | None,
        *,
        status: int = 200,
        refresh: bool = False,
        heading: str | None = None,
        eyebrow: str = "",
        narrow: bool = False,
    ) -> HTMLResponse:
        meta = '<meta http-equiv="refresh" content="2">' if refresh else ""
        nav = ""
        if session is not None:
            current_runs = ' aria-current="page"' if title == "Jobs" else ""
            on_launch = title in {"New job", "New check"}
            launch_link = ' aria-current="page"' if on_launch else ' class="nav-primary"'
            approval_current = ' aria-current="page"' if title.startswith("Approval") else ""
            approvals = (
                f'<a href="/approvals"{approval_current}>Approvals</a>'
                if session.user.username in operators
                else ""
            )
            nav = (
                '<nav class="workspace" aria-label="Workspace">'
                f'<a href="/jobs"{current_runs}>Jobs</a>'
                f'<a href="/jobs/new"{launch_link}>New job</a>{approvals}'
                f'<span class="who">{escape(session.user.username)} · '
                f"{escape(session.user.tenant)}</span>"
                f'<form class="inline" method="post" action="/logout">{_csrf(session)}'
                '<button type="submit">Log out</button></form></nav>'
            )
        kicker = f'<p class="eyebrow">{escape(eyebrow)}</p>' if eyebrow else ""
        html = (
            f'<!doctype html><html lang="en"><head><meta charset="utf-8">{meta}'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta name="color-scheme" content="light dark">'
            f"<title>{escape(title)} · QA Team</title><style>{_STYLE}</style></head><body>"
            '<a class="skip" href="#main">Skip to content</a>'
            '<header class="top"><div class="top-inner"><a class="brand" href="/jobs">'
            '<span class="mark" aria-hidden="true">QA</span>AI Website QA Team</a>'
            f"{nav}</div></header>"
            f'<main id="main" class="{"narrow" if narrow else "wide"}">'
            f'<div class="page-heading">{kicker}<h1>{escape(heading or title)}</h1></div>'
            f"{body}</main></body></html>"
        )
        return HTMLResponse(html, status_code=status)

    def to_login() -> RedirectResponse:
        return RedirectResponse("/login", status_code=303)

    def csrf_ok(session: Session, form: dict[str, str]) -> bool:
        return hmac.compare_digest(form.get("csrf", ""), session.csrf)

    def owned(session: Session, job_id: str) -> bool:
        return bool(_JOB.fullmatch(job_id)) and users.owns(session.user, job_id)

    def not_found(session: Session | None) -> HTMLResponse:
        return page("Not found", "<p>No such job.</p>", session, status=404)

    def unavailable(session: Session | None, error: ApiError) -> HTMLResponse:
        if error.status == 404:
            return not_found(session)
        return page("Unavailable", "<p>The control plane is unavailable.</p>", session, status=502)

    @app.get("/")
    def home(request: Request) -> Response:
        return RedirectResponse("/jobs" if current(request) else "/login", status_code=303)

    @app.get("/login")
    def login_form(request: Request) -> Response:
        return page("Log in", _LOGIN, current(request), narrow=True)

    @app.post("/login")
    async def login(request: Request) -> Response:
        form = await _form(request)
        username = form.get("username", "")
        # Behind a reverse proxy every client shares the proxy's address (see WEB_FRONTEND.md).
        client = request.client.host if request.client else "unknown"
        now = clock()
        if users.login_blocked(username, client, now, login_limits):
            # Refuse before checking the password, so a locked account cannot be guessed.
            body = '<p class="err" role="alert">Too many attempts. Try again later.</p>' + _LOGIN
            return page("Log in", body, None, status=429, narrow=True)
        user = users.authenticate(username, form.get("password", ""))
        if user is None:
            users.record_login_failure(username, client, now, login_limits)
            body = '<p class="err" role="alert">Invalid username or password</p>' + _LOGIN
            return page("Log in", body, None, status=401, narrow=True)
        users.clear_login_failures(user.username)
        token = users.start_session(user, session_ttl_seconds)
        response = RedirectResponse("/jobs", status_code=303)
        response.set_cookie(
            _COOKIE,
            token,
            httponly=True,
            samesite="strict",
            secure=secure_cookies,
            max_age=int(session_ttl_seconds),
        )
        return response

    @app.post("/logout")
    async def logout(request: Request) -> Response:
        session = current(request)
        if session is not None and csrf_ok(session, await _form(request)):
            users.end_session(request.cookies.get(_COOKIE))
        response = to_login()
        response.delete_cookie(_COOKIE)
        return response

    async def job_with_report(job_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        job = await api.get(job_id)
        report = await api.report(job_id) if job["state"] == "COMPLETED" else None
        return job, report

    async def deep(
        session: Session, path: str, method: str = "GET", body: dict[str, Any] | None = None
    ) -> Any:
        if deep_scan_token is None:
            raise ApiError(404)
        return await api.deep_scan(
            method, path, tenant=session.user.tenant, token=deep_scan_token, body=body
        )

    @app.get("/jobs")
    async def jobs(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        rows = []
        for job_id in users.jobs_for(session.user):
            journey = started = found = "—"
            try:
                job, report = await job_with_report(job_id)
                state = shown_state(job, report)
                journey = str(job["request"]["journey"]).title()
                started = _started(job)
                if report is not None and report.get("configured") is not False:
                    found = str(len(report.get("verified", [])))
            except ApiError:
                state = "UNAVAILABLE"
            cells = (
                f'<a href="/jobs/{job_id}">{job_id[:12]}</a>',
                escape(journey),
                escape(started),
                _badge(state),
                escape(found),
            )
            rows.append(
                '<tr role="row">'
                + "".join(
                    f'<td role="cell"><span class="row-label" aria-hidden="true">{label}</span>{value}</td>'
                    for label, value in zip(_HISTORY_COLUMNS, cells, strict=True)
                )
                + "</tr>"
            )
        headers = "".join(
            f'<th role="columnheader" scope="col">{label}</th>' for label in _HISTORY_COLUMNS
        )
        table = (
            '<div class="table-wrap" role="region" tabindex="0" aria-label="Individual jobs">'
            '<table class="jobs" role="table"><thead role="rowgroup">'
            f'<tr role="row">{headers}</tr></thead><tbody role="rowgroup">'
            + "".join(rows)
            + "</tbody></table></div>"
            if rows
            else '<div class="empty"><p>No checks yet. Each check runs one journey on the '
            'operator\'s test site.</p><a class="button" href="/jobs/new">Start your first check</a>'
            "</div>"
        )
        history = ""
        if deep_scan_token:
            try:
                scans = await deep(session, "")
                links = "".join(
                    f'<li><a href="/deep-scans/{escape(scan)}">Deep Scan {escape(scan[:12])}</a></li>'
                    for scan in scans
                )
                if links:
                    history = (
                        '<section class="card scan-section scan-history"><h2>Deep Scans</h2>'
                        f'<ul class="history-links">{links}</ul></section>'
                    )
            except ApiError:
                history = '<p class="muted">Deep Scan history is unavailable.</p>'
        return page(
            "Jobs",
            f'<p class="purpose">{_PURPOSE}</p>'
            f'<section class="run-history" aria-label="Job history">{table}</section>{history}',
            session,
        )

    swarm_offered = all(journey in journeys for journey in _SWARM)

    @app.get("/jobs/new")
    async def new_job(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        scan_config = None
        if deep_scan_token and swarm_offered:
            try:
                config = await deep(session, "/config")
                if config["available"] and config["target"] == target_url:
                    scan_config = config
            except ApiError:
                pass
        descriptions = (
            {
                "login": "Sign-in and account access",
                "search": "Catalogue and query behavior",
                "cart": "Items, quantities and totals",
            }
            if scan_config
            else _JOURNEYS
        )
        choices = "".join(
            f'<label class="choice"><input type="radio" name="journey" value="{escape(j)}"'
            f"{' checked' if (scan_config or len(journeys) == 1) and j == journeys[0] else ''} "
            f"required><span><strong>{escape(j.title())}</strong>"
            f"<small>{escape(descriptions.get(j, 'Runs the ' + j + ' journey.'))}</small></span></label>"
            for j in journeys
        )
        if scan_config:
            return page(
                "New check",
                launch(
                    _csrf(session),
                    choices,
                    scan_config,
                    ai_job_cap,
                    ai_total_cap,
                    tuple(_SPECIALISTS[journey] for journey in _SWARM),
                ),
                session,
            )
        body = (
            '<form method="post" action="/jobs" class="card stack">'
            f"{_csrf(session)}"
            f'<p class="meta"><span class="eyebrow">Target</span> <code>{escape(target_url)}</code>'
            ' <span class="muted">fixed by the operator</span></p>'
            f'<fieldset class="choices"><legend>Journey</legend>{choices}</fieldset>'
            '<label class="consent"><input type="checkbox" name="authorized" value="yes" required> '
            "I own this target or am authorized to test it.</label>"
            '<button type="submit" class="primary">Start testing</button>'
            + (_SWARM_BUTTON if swarm_offered else "")
            + "</form>"
        )
        return page("New job", body, session)

    @app.post("/jobs")
    async def create(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        form = await _form(request)
        if not csrf_ok(session, form):
            return page(
                "Forbidden", "<p>Your form expired. Reload and try again.</p>", session, status=403
            )
        mode = form.get("mode", "solo")
        if mode == "swarm" and form.get("authorized") == "yes":
            return await create_swarm(request)
        journey = form.get("journey", "")
        if form.get("authorized") != "yes" or journey not in journeys:
            body = '<p class="err" role="alert">Confirm authorization and pick a journey.</p>'
            return page("New job", body, session, status=422)
        if mode == "deep-scan":
            if form.get("fleet_size") != "3":
                return page(
                    "New check", "<p>Choose the three-agent fleet.</p>", session, status=422
                )
            try:
                scan = await deep(
                    session,
                    "",
                    "POST",
                    {
                        "target_url": target_url,
                        "journey": journey,
                        "authorized": True,
                        "fleet_size": 3,
                    },
                )
            except ApiError as error:
                if error.status == 409:
                    return page(
                        "Deep Scan busy",
                        "<p>Another Deep Scan is in progress.</p>",
                        session,
                        status=409,
                    )
                return unavailable(session, error)
            return RedirectResponse(f"/deep-scans/{scan['id']}", status_code=303)
        if mode != "solo":
            return page("New check", "<p>Choose an execution mode.</p>", session, status=422)
        try:
            # The target never comes from the form. A model takes several seconds a turn.
            timeout = _AI_JOB_SECONDS if detector == "ai-model" else None
            job = await api.create(target_url, journey, timeout)
        except ApiError:
            return page(
                "Unavailable", "<p>The control plane refused the job.</p>", session, status=502
            )
        users.record_job(job["id"], session.user, ai_model=detector == "ai-model")
        return RedirectResponse(f"/jobs/{job['id']}", status_code=303)

    @app.post("/swarm")
    async def create_swarm(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        form = await _form(request)
        if not csrf_ok(session, form):
            return page(
                "Forbidden", "<p>Your form expired. Reload and try again.</p>", session, status=403
            )
        if not swarm_offered:
            body = (
                '<p class="err" role="alert">A Swarm needs the Login, Search and Cart journeys.</p>'
            )
            return page("New job", body, session, status=422)
        if form.get("authorized") != "yes":
            body = '<p class="err" role="alert">Confirm authorization to run the Swarm.</p>'
            return page("New job", body, session, status=422)
        try:
            timeout = _AI_JOB_SECONDS if detector == "ai-model" else None
            batch = await api.create_batch(target_url, list(_SWARM), timeout)
        except ApiError:
            return page(
                "Unavailable", "<p>The control plane refused the Swarm.</p>", session, status=502
            )
        # The jobs exist once the API answers, and may be paid. Record every well-formed id,
        # so the user can always see and cancel what is running, even if the answer is odd.
        batch_id = str(batch.get("id", ""))
        jobs = batch.get("jobs")
        listed = (
            [str(job.get("id", "")) for job in jobs if isinstance(job, dict)]
            if isinstance(jobs, list)
            else []
        )
        job_ids = [job for job in listed if _JOB.fullmatch(job)]
        if _JOB.fullmatch(batch_id):
            users.record_batch(batch_id, job_ids, session.user)
            return RedirectResponse(f"/swarm/{batch_id}", status_code=303)
        for job_id in job_ids:
            users.record_job(job_id, session.user)
        body = (
            f'<p class="err" role="alert">The control plane started a Swarm but named it '
            f"<code>{escape(batch_id)}</code>, which is not a batch id, so there is no Swarm "
            f"page. Its {len(job_ids)} jobs are on the "
            '<a href="/jobs">Jobs page</a>, where each can be opened and cancelled.</p>'
        )
        return page("Unavailable", body, session, status=502)

    def owned_batch(session: Session, batch_id: str) -> bool:
        return bool(_JOB.fullmatch(batch_id)) and users.owns_batch(session.user, batch_id)

    async def batch_jobs(session: Session, batch_id: str) -> list[dict[str, Any]]:
        """The batch's jobs this tenant owns, in Login, Search, Cart order."""
        listed = (await api.batch(batch_id))["jobs"]
        mine = [job for job in listed if owned(session, str(job["id"]))]
        return sorted(mine, key=lambda job: _SWARM.index(job["journey"]))

    @app.get("/swarm/{batch_id}")
    async def swarm_page(request: Request, batch_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not owned_batch(session, batch_id):
            return page("Not found", "<p>No such Swarm.</p>", session, status=404)
        cards = []
        waiting = False
        try:
            for item in await batch_jobs(session, batch_id):
                job, report = await job_with_report(str(item["id"]))
                state = shown_state(job, report)
                waiting = waiting or state in _ACTIVE or state == "VERIFYING"
                cards.append(_swarm_card(job, report, state, verification_timeout_seconds))
        except ApiError as error:
            return unavailable(session, error)
        active = any(card.active for card in cards)
        cancel = (
            f'<form class="actions" method="post" action="/swarm/{batch_id}/cancel">'
            f'{_csrf(session)}<button type="submit">Cancel all</button></form>'
            if active
            else ""
        )
        body = (
            f'<p class="purpose">{_SWARM_PURPOSE}</p>{cancel}'
            f'<div class="swarm">{"".join(card.html for card in cards)}</div>'
        )
        return page(
            f"Swarm {batch_id[:12]}",
            body,
            session,
            refresh=waiting,
            heading="Swarm",
            eyebrow=f"Swarm {batch_id[:12]} · three specialists, one job each",
        )

    @app.post("/swarm/{batch_id}/cancel")
    async def cancel_swarm(request: Request, batch_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not owned_batch(session, batch_id):
            return page("Not found", "<p>No such Swarm.</p>", session, status=404)
        if not csrf_ok(session, await _form(request)):
            return page("Forbidden", "<p>Your form expired.</p>", session, status=403)
        try:
            for job in await batch_jobs(session, batch_id):
                if job["state"] in _ACTIVE:
                    try:
                        await api.cancel(str(job["id"]))
                    except ApiError as error:
                        if error.status != 409:  # 409: it finished before the click arrived
                            raise
        except ApiError as error:
            return unavailable(session, error)
        return RedirectResponse(f"/swarm/{batch_id}", status_code=303)

    @app.get("/deep-scans/{scan_id}")
    async def scan_page(request: Request, scan_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not _JOB.fullmatch(scan_id):
            return not_found(session)
        try:
            scan = await deep(session, f"/{scan_id}")
        except ApiError as error:
            return unavailable(session, error)
        comparisons = []
        solo = None
        selected = request.query_params.get("solo", "")
        candidates = users.ai_solo_jobs_for(session.user) if not scan["pending"] else []
        for job_id in candidates:
            try:
                job = await api.get(job_id)
                result = job.get("result") or {}
                if (
                    job["request"]["journey"] != scan["journey"]
                    or job["request"]["target_url"] != scan["target"]
                ):
                    continue
                comparisons.append(job_id)
                selected = selected or job_id
                if job_id == selected:
                    report = await api.report(job_id) if job["state"] == "COMPLETED" else None
                    elapsed = _detector_seconds(job)
                    solo = {
                        "Agents": 1,
                        "Verified findings": len(report["verified"])
                        if report and "verified" in report
                        else "—",
                        "Duplicate findings": 0 if report and "verified" in report else "—",
                        "Detection time": f"{elapsed:.1f} s" if elapsed is not None else "—",
                        "Settled cost": money(result["cost_microusd"])
                        if "cost_microusd" in result
                        else "—",
                        "Completed": int(job["state"] == "COMPLETED"),
                        "Failed": int(job["state"] in {"FAILED", "TIMED_OUT"}),
                    }
            except ApiError:
                continue
        return page(
            "Deep Scan",
            dashboard(scan, _csrf(session), solo, comparisons, selected=selected),
            session,
            refresh=scan["pending"],
            eyebrow=f"Run {scan_id[:12]}",
        )

    @app.post("/deep-scans/{scan_id}/cancel")
    async def scan_cancel(request: Request, scan_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not _JOB.fullmatch(scan_id):
            return not_found(session)
        if not csrf_ok(session, await _form(request)):
            return page("Forbidden", "<p>Your form expired.</p>", session, status=403)
        try:
            await deep(session, f"/{scan_id}/cancel", "POST")
        except ApiError as error:
            return unavailable(session, error)
        return RedirectResponse(f"/deep-scans/{scan_id}", status_code=303)

    @app.get("/deep-scans/{scan_id}/evidence/{job_id}/{finding_id}")
    async def scan_evidence(
        request: Request, scan_id: str, job_id: str, finding_id: str
    ) -> Response:
        session = current(request)
        if session is None or not _JOB.fullmatch(scan_id) or not _JOB.fullmatch(job_id):
            return not_found(session)
        try:
            scan = await deep(session, f"/{scan_id}")
        except ApiError as error:
            return unavailable(session, error)
        for group in scan["summary"]["verified"]:
            for source in group["sources"]:
                finding = source["finding"]
                if source["job_id"] == job_id and finding["finding_id"] == finding_id:
                    for who, ref in _evidence(finding):
                        if who == "Verifier":
                            content = _read_evidence(
                                ref, root / "deep-scan" / "verification", job_id, who
                            )
                            if content is not None:
                                return Response(content, media_type="image/png")
        return not_found(session)

    @app.get("/jobs/{job_id}")
    async def job_page(request: Request, job_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not owned(session, job_id):
            return not_found(session)
        try:
            job, report = await job_with_report(job_id)
        except ApiError as error:
            return unavailable(session, error)
        state = shown_state(job, report)
        waiting = state in _ACTIVE or state == "VERIFYING"
        notice = _NOTICES.get(request.query_params.get("notice", ""))
        body = (
            (f'<p class="note" role="status">{notice}</p>' if notice else "")
            + _job_summary(job, session, state, site_name, detector)
            + _verdict(job, report, state, limit=verification_timeout_seconds)
            + _report_body(job, report)
            + _about(job, detector)
            + _detector_body(job, report, controls)
        )
        return page(
            f"Job {job_id[:12]}",
            body,
            session,
            refresh=waiting,
            heading=f"{str(job['request']['journey']).title()} check",
            eyebrow=f"Job {job_id[:12]} · started {_started(job)} · attempt {int(job['attempt'])}",
        )

    @app.get("/jobs/{job_id}/status.json")
    async def status(request: Request, job_id: str) -> Response:
        session = current(request)
        if session is None:
            return JSONResponse({"error": "unauthenticated"}, status_code=401)
        if not owned(session, job_id):
            return JSONResponse({"error": "not_found"}, status_code=404)
        try:
            job, report = await job_with_report(job_id)
        except ApiError as error:
            if error.status == 404:
                return JSONResponse({"error": "not_found"}, status_code=404)
            return JSONResponse({"error": "unavailable"}, status_code=502)
        return JSONResponse({"state": shown_state(job, report), "attempt": job["attempt"]})

    @app.post("/jobs/{job_id}/cancel")
    async def cancel(request: Request, job_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not owned(session, job_id):
            return not_found(session)
        if not csrf_ok(session, await _form(request)):
            return page("Forbidden", "<p>Your form expired.</p>", session, status=403)
        try:
            await api.cancel(job_id)
        except ApiError as error:
            if error.status == 409:  # it finished before the click arrived
                return RedirectResponse(f"/jobs/{job_id}?notice=already_finished", status_code=303)
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    @app.get("/jobs/{job_id}/artifacts/{name}")
    async def artifact(request: Request, job_id: str, name: str) -> Response:
        session = current(request)
        if session is None or not owned(session, job_id) or not _SCREENSHOT.fullmatch(name):
            return not_found(session)
        try:
            job = await api.get(job_id)
        except ApiError as error:
            return unavailable(session, error)
        result = job.get("result") or {}
        job_root = root / job_id
        for reference in result.get("artifacts", []):
            path = Path(reference).resolve()
            if path.name == name and path.is_relative_to(job_root) and path.is_file():
                return FileResponse(path, media_type="image/png")
        return not_found(session)

    @app.get("/jobs/{job_id}/findings/{finding}/evidence/{index}")
    async def evidence(request: Request, job_id: str, finding: int, index: int) -> Response:
        session = current(request)
        if session is None or not owned(session, job_id):
            return not_found(session)
        try:
            _, report = await job_with_report(job_id)
        except ApiError as error:
            return unavailable(session, error)
        verified = (report or {}).get("verified", [])
        if not 0 <= finding < len(verified):
            return not_found(session)
        refs = _evidence(verified[finding])
        if not 0 <= index < len(refs):
            return not_found(session)
        who, ref = refs[index]
        content = _read_evidence(ref, root if who == "Detector" else verifier_root, job_id, who)
        if content is None:
            return not_found(session)
        return Response(content, media_type="image/png")

    if operators:
        _approval_routes(app, api, users, operators, page, to_login, csrf_ok, clock)
    return app


def _operator_tokens(configured: Mapping[str, str]) -> dict[str, str]:
    """Username -> that operator's own API bearer token. Same token rules as the API's."""
    tokens = dict(configured)
    for username, token in tokens.items():
        if not username or not valid_token(token):
            raise ValueError("invalid_operator_token")
    return tokens


def _approval_routes(
    app: FastAPI,
    api: ControlPlaneClient,
    users: UserStore,
    operators: Mapping[str, str],
    page: Callable[..., HTMLResponse],
    to_login: Callable[[], RedirectResponse],
    csrf_ok: Callable[[Session, dict[str, str]], bool],
    clock: Callable[[], float],
) -> None:
    """The operator queue. Every decision goes through the API with the operator's own token."""

    def refused(session: Session, status: int, message: str) -> HTMLResponse:
        return page(
            "Approvals",
            f'<p class="err" role="alert">{escape(message)}</p>',
            session,
            status=status,
        )

    def misconfigured(session: Session) -> HTMLResponse:
        # The token is someone else's, or another tenant's: show nothing, decide nothing.
        return refused(session, 502, "The approval service is misconfigured for your account.")

    async def bound(session: Session, bearer: str) -> bool:
        """True only if the API maps this token to the logged-in user's tenant and username."""
        identity = await api.identity(bearer)
        return identity == {"tenant": session.user.tenant, "actor": session.user.username}

    async def pending(session: Session, bearer: str) -> list[dict[str, Any]] | None:
        """The operator's pending approvals, or None if the token isn't theirs."""
        if not await bound(session, bearer):
            return None
        items = await api.pending_approvals(bearer)
        if any(item["scope"]["tenant"] != session.user.tenant for item in items):
            return None  # the API disagrees with its own identity answer
        return items

    def operator(request: Request) -> tuple[Session | None, str | None]:
        session = users.session(request.cookies.get(_COOKIE))
        if session is None:
            return None, None
        return session, operators.get(session.user.username)

    @app.get("/approvals")
    async def approvals(request: Request) -> Response:
        session, bearer = operator(request)
        if session is None:
            return to_login()
        if bearer is None:
            return page("Not found", "<p>No such page.</p>", session, status=404)
        try:
            items = await pending(session, bearer)
        except ApiError:
            return refused(session, 502, "The approval service is unavailable.")
        if items is None:
            return misconfigured(session)
        return page("Approvals", _pending_body(items, session, users, clock()), session)

    @app.post("/approvals/{key}/decision")
    async def decide(request: Request, key: str) -> Response:
        session, bearer = operator(request)
        if session is None:
            return to_login()
        if bearer is None or not _APPROVAL.fullmatch(key):
            return page("Not found", "<p>No such approval.</p>", session, status=404)
        form = await _form(request)
        if not csrf_ok(session, form):
            return refused(session, 403, "Your form expired. Reload and try again.")
        decision = form.get("decision", "")
        if decision not in _DECISIONS:
            return refused(session, 422, "Choose approve or deny.")
        try:
            # The API decides as the token's identity, so check that identity before acting.
            if not await bound(session, bearer):
                return misconfigured(session)
            decided = await api.decide(bearer, key, decision)
        except ApiError as error:
            return _decision_error(error, session, refused)
        if decided["scope"]["tenant"] != session.user.tenant:
            return misconfigured(session)
        return RedirectResponse(f"/approvals/{key}", status_code=303)

    @app.get("/approvals/{key}")
    async def history(request: Request, key: str) -> Response:
        session, bearer = operator(request)
        if session is None:
            return to_login()
        if bearer is None or not _APPROVAL.fullmatch(key):
            return page("Not found", "<p>No such approval.</p>", session, status=404)
        try:
            if not await bound(session, bearer):
                return misconfigured(session)
            events = await api.approval_history(bearer, key)
        except ApiError as error:
            if error.status == 404:
                return page("Not found", "<p>No such approval.</p>", session, status=404)
            return refused(session, 502, "The approval service is unavailable.")
        rows = "".join(
            f"<tr><td>{escape(event['event'])}</td><td>{escape(event['actor'])}</td>"
            f"<td><code>{_utc(event['utc_epoch'])}</code></td></tr>"
            for event in events
        )
        body = (
            "<table><tr><th>Event</th><th>By</th><th>When (UTC)</th></tr>"
            f'{rows}</table><p><a href="/approvals">Back to approvals</a></p>'
        )
        return page(f"Approval {key[:12]}", body, session)


def _decision_error(
    error: ApiError, session: Session, refused: Callable[[Session, int, str], HTMLResponse]
) -> HTMLResponse:
    if error.status == 404:
        return refused(session, 404, "No such approval.")
    if error.status == 403 and error.detail == "requester_cannot_approve":
        return refused(session, 403, "You requested this action, so someone else must approve it.")
    if error.status == 409:
        message = {
            "expired": "This request expired before your decision.",
            "attempt_inactive": "The job's attempt is no longer running, so the request was "
            "withdrawn.",
        }.get(error.detail, "This request was already decided.")
        return refused(session, 409, message)
    # No answer, or one we don't know: the decision may or may not have been recorded.
    return refused(
        session,
        502,
        "The approval service did not confirm your decision. "
        "Check this request's history before deciding again.",
    )


def _pending_body(
    items: list[dict[str, Any]], session: Session, users: UserStore, now: float
) -> str:
    if not items:
        return "<p>No approvals are waiting.</p>"
    rows = []
    for item in items:
        scope = item["scope"]
        key = escape(item["id"])
        job = escape(scope["job"])
        job_cell = (
            f'<a href="/jobs/{job}">{job[:12]}</a>'
            if _JOB.fullmatch(scope["job"]) and users.owns(session.user, scope["job"])
            else f"<code>{job[:12]}</code>"
        )
        remaining = int(item["expires_at"] - now)
        expiry = f"expires in {remaining} s" if remaining > 0 else "expired"
        buttons = "".join(
            f'<form class="inline" method="post" action="/approvals/{key}/decision">'
            f'{_csrf(session)}<input type="hidden" name="decision" value="{value}">'
            f'<button type="submit">{"Approve" if value == "approved" else "Deny"}</button></form>'
            for value in _DECISIONS
        )
        rows.append(
            f'<tr><td><a href="/approvals/{key}">{key[:12]}</a></td><td>{job_cell}</td>'
            f"<td>{escape(scope['worker'])} · attempt {int(scope['attempt'])}</td>"
            f"<td><code>{escape(scope['action'])}</code> on <code>{escape(scope['resource'])}"
            f"</code></td><td>${int(scope['amount_microusd']) / 1_000_000:.6f}</td>"
            f"<td>{expiry}</td><td>{buttons}</td></tr>"
        )
    return (
        "<p>Each decision is recorded under your name. Requests expire on their own.</p>"
        "<table><tr><th>Request</th><th>Job</th><th>Worker</th><th>Action</th>"
        "<th>Amount</th><th>Expiry</th><th></th></tr>" + "".join(rows) + "</table>"
    )


def _utc(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch), UTC).strftime("%Y-%m-%d %H:%M:%S")


def _evidence(finding: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Detector then verifier evidence, indexed the same way by the page and the route."""
    return [("Detector", ref) for ref in finding.get("detector_evidence", [])] + [
        ("Verifier", ref) for ref in finding.get("verifier_evidence", [])
    ]


def _shown(ref: dict[str, Any]) -> bool:
    # Traces record typed values, so only plain screenshots are ever shown.
    return (
        ref.get("kind") == "screenshot"
        and not ref.get("sensitive", True)
        and str(ref.get("path", "")).endswith(".png")
    )


def _read_evidence(ref: dict[str, Any], base: Path, job_id: str, who: str) -> bytes | None:
    if not _shown(ref) or (who == "Detector" and ref.get("job_id") != job_id):
        return None
    path = (base / str(ref["path"])).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        return None
    content = path.read_bytes()
    # Serve only the bytes the signed verdict and report refer to.
    if not hmac.compare_digest(hashlib.sha256(content).hexdigest(), str(ref.get("sha256", ""))):
        return None
    return content


def _report_body(job: dict[str, Any], report: dict[str, Any] | None) -> str:
    if job["state"] != "COMPLETED":
        return ""
    if report is None:
        return ""  # the verdict says verification is running
    if report.get("configured") is False:
        return "<h2>Verification</h2><p>Independent verification is not configured for this target.</p>"
    verified = report.get("verified", [])
    parts = [f"<h2>Verified findings ({len(verified)})</h2>"]
    if not verified:
        parts.append("<p>No finding was independently reproduced.</p>")
    for number, finding in enumerate(verified):
        steps = "".join(f"<li>{escape(step)}</li>" for step in finding["steps"])
        parts.append(
            '<section class="finding">'
            f"<h3>{_severity_badge(finding['severity'])} {escape(finding['title'])}</h3>"
            f'<div class="compare"><p class="expected">Expected: {escape(finding["expected"])}</p>'
            f'<p class="observed">Observed: {escape(finding["observed"])}</p></div>'
            f'<div class="shots">{_figures(str(job["id"]), number, finding)}</div>'
            f'<details><summary>Steps the verifier replayed</summary><ol class="replay">{steps}</ol>'
            f"<p>Reproduced by oracle <code>{escape(finding['oracle_id'])}</code> in a fresh browser.</p>"
            f'<p class="aside">{_detector_note(finding["claim"])}</p></details></section>'
        )
    unresolved = report.get("unresolved", [])
    rejected = [item for item in unresolved if item["reason"] in _REJECTED]
    undecided = [item for item in unresolved if item["reason"] not in _REJECTED]
    if rejected:
        parts.append(
            f"<details><summary>Rejected by the verifier ({len(rejected)})</summary>"
            "<p>These claims failed reproduction or did not meet the evidence checks.</p>"
            + _claims(rejected, _REJECTED)
            + "</details>"
        )
    if undecided:
        parts.append(
            f"<details><summary>Not verified ({len(undecided)})</summary>"
            "<p>These claims got no reproduced verdict, so they are not findings.</p>"
            + _claims(undecided, _UNDECIDED)
            + "</details>"
        )
    return "".join(parts)


# Verdicts where the verifier decided the claim is wrong.
_REJECTED = {
    "not_reproduced": "The claimed issue did not reproduce in a fresh browser.",
    "rejected_evidence": "Its evidence was missing, modified or from another attempt.",
}
# Everything else that kept a claim out of the report.
_UNDECIDED = {
    "inconclusive": "The verifier could not decide.",
    "infra_error": "Verification failed for an infrastructure reason.",
    "not_verified": "No verdict was recorded.",
    "invalid_verdict_signature": "The verdict's signature did not check out.",
    "duplicate_finding_identity": "Two claims used the same finding id.",
    "wrong_job": "The claim belongs to another job.",
    "candidate_mismatch": "The verdict belongs to a different candidate.",
    "assertion_mismatch": "The verdict covers a different assertion.",
    "credit_basis_mismatch": "The verdict uses a different verification policy.",
}


def _claims(items: list[dict[str, Any]], reasons: dict[str, str]) -> str:
    rows = "".join(
        f"<li><strong>{escape(item['title'])}</strong> ({escape(item['journey'])}): "
        f"{escape(reasons.get(item['reason'], 'Reason: ' + item['reason']))}"
        f'<span class="aside">{_detector_note(item["claim"])}</span></li>'
        for item in items
    )
    return f'<ul class="claims">{rows}</ul>'


_UNTRUSTED = "[untrusted detector claim] "
_NOTICES = {"already_finished": "This job had already finished, so there was nothing to cancel."}


def _detector_note(claim: str) -> str:
    """The report marks the detector's own words as untrusted; say that in plain words."""
    text = claim.removeprefix(_UNTRUSTED)
    return f"Detector's note (not independently checked): {escape(text)}"


def _started(job: dict[str, Any]) -> str:
    trace = job.get("trace") or []
    if not trace:
        return "—"
    try:
        return datetime.fromisoformat(str(trace[0]["utc"])).strftime("%H:%M:%S UTC")
    except (KeyError, ValueError):
        return "—"


def _csrf(session: Session) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(session.csrf)}">'


def _display_state(
    job: dict[str, Any], report: dict[str, Any] | None, *, now: float, limit: float
) -> str:
    """The web tier's own states: VERIFYING while the report is pending, UNVERIFIED once it
    is overdue. A late report still wins, because it is fetched on every load."""
    if job["state"] != "COMPLETED" or report is not None:
        return str(job["state"])
    finished = _completed_at(job)
    return "UNVERIFIED" if finished is not None and now - finished > limit else "VERIFYING"


def _completed_at(job: dict[str, Any]) -> float | None:
    for event in job.get("trace") or []:
        if event.get("event") == "completed":
            try:
                return datetime.fromisoformat(str(event["utc"])).timestamp()
            except (KeyError, ValueError):
                return None
    return None


def _job_summary(
    job: dict[str, Any],
    session: Session,
    state: str,
    site_name: str = "Offline benchmark",
    detector: Detector = "scripted",
) -> str:
    mode = (
        f"AI model ({_AI_MODEL}) · paid model calls, capped."
        if detector == "ai-model"
        else "scripted detector (no model calls)."
    )
    parts = [
        f'<p class="meta"><span>State: {_badge(state)}</span>'
        f"<span>Target: <code>{escape(job['request']['target_url'])}</code></span></p>",
        f'<p class="mode">{escape(site_name)} · {mode}</p>',
    ]
    result = job.get("result") or {}
    if detector == "ai-model" and result.get("cost_microusd") is not None:
        parts.append(
            f'<p class="mode">Model spend for this check: '
            f"${result['cost_microusd'] / 1_000_000:.4f} "
            f"({result.get('input_tokens', 0):,} input and "
            f"{result.get('output_tokens', 0):,} output tokens, at a rate above list price).</p>"
        )
    parts.append(_progress(state))
    if state in _ACTIVE:
        parts.append(
            f'<form class="actions" method="post" action="/jobs/{job["id"]}/cancel">'
            f'{_csrf(session)}<button type="submit">Cancel</button></form>'
        )
    if job.get("error_code"):
        parts.append(f'<p class="err">Error: {escape(job["error_code"])}</p>')
    return "".join(parts)


def _readable_steps(
    journey: str, steps: list[str], site: Mapping[str, Mapping[str, Control]] = SHOP_CONTROLS
) -> list[str]:
    """Detector steps that name a control of the target site, written out as its actions.

    The scripted detector reports control names and model harnesses report
    "Activate <control>"; both read as code to a participant. Anything that is not a
    control of this job's journey is shown as written.
    """
    controls = site.get(journey, {})
    readable: list[str] = []
    for step in steps:
        control = controls.get(step.removeprefix("Activate "))
        if control is None:
            readable.append(step)
        else:
            readable.extend(describe_action(action.model_dump()) for action in control)
    return readable


def _detector_body(
    job: dict[str, Any],
    report: dict[str, Any] | None,
    controls: Mapping[str, Mapping[str, Control]] = SHOP_CONTROLS,
) -> str:
    parts = []
    result = job.get("result")
    if result:
        journey = str(job.get("request", {}).get("journey", ""))
        steps = "".join(
            f"<li>{escape(step)}</li>"
            for step in _readable_steps(journey, result["reproduction_steps"], controls)
        )
        shots = "".join(
            f'<img alt="Screenshot {escape(Path(a).name)}" '
            f'src="/jobs/{job["id"]}/artifacts/{escape(Path(a).name)}">'
            for a in result["artifacts"]
            if a.endswith(".png")
        )
        outcome = escape(result["outcome"])
        details = (
            f"<p>Severity: {escape(result['severity'])}</p>"
            f"<p>Expected: {escape(result['expected'])}<br>Observed: {escape(result['observed'])}"
            f'</p><ol>{steps}</ol><div class="strip">{shots}</div>'
        )
        if report is not None and report.get("configured") is not False:
            # Once the verifier has reported, the detector's internal steps are reference
            # material, and a warning here would read as the tool being unsure.
            parts.append(
                f"<details><summary>Detector's raw output: {outcome}</summary>"
                "<p>Kept for reference. Only the verified findings above were independently "
                f"checked.</p>{details}</details>"
            )
        else:
            parts.append(
                f"<h2>Detector result: {outcome}</h2>"
                '<p class="warn">Not independently verified. This is the detector\'s result, '
                "not a reproduced finding.</p>"
                f"<details><summary>Detector details</summary>{details}</details>"
            )
    events = "".join(
        f"<li><code>{escape(e['utc'])}</code> {escape(e['event'])}</li>" for e in job["trace"]
    )
    parts.append(f"<details><summary>Detector timeline</summary><ul>{events}</ul></details>")
    return "".join(parts)


_LOGIN = (
    '<p class="muted">Sign in with the account your operator gave you.</p>'
    '<form method="post" action="/login" class="card stack">'
    '<label>Username <input name="username" autocomplete="username" required></label>'
    '<label>Password <input name="password" type="password" autocomplete="current-password" '
    "required></label>"
    '<button type="submit" class="primary">Log in</button></form>'
)


# What each journey does, in the words a newcomer would use (benchmark/shop/detector.py).
# What the tool is for, said once on the job list (issue #98).
_PURPOSE = (
    "This tool looks for bugs in a website you are authorized to test. Each check walks "
    "through one journey on the site, such as signing in or using the cart. A detector "
    "explores and reports what looks wrong. An independent verifier then replays each "
    "report in a fresh browser, and only the problems it reproduces count as findings."
)


def _about(job: dict[str, Any], detector: Detector = "scripted") -> str:
    """What this check does and where its result comes from, at every stage (issue #98)."""
    request = job.get("request", {})
    journey = str(request.get("journey", ""))
    does = _JOURNEYS.get(journey, f"Runs the {journey} journey.")
    target = escape(str(request.get("target_url", "")))
    return (
        '<details class="about" aria-label="About this check"><summary>About this check</summary><dl>'
        f"<dt>What this check does</dt><dd>{escape(does)}</dd>"
        "<dt>Where the result comes from</dt>"
        f"<dd>{_explorer(detector, target)} An independent verifier replays anything it reports in a fresh "
        "browser. Only problems the verifier reproduces are listed as verified findings, with "
        "its expected and observed values and screenshots.</dd>"
        "</dl></details>"
    )


def _explorer(detector: Detector, target: str) -> str:
    if detector == "ai-model":
        return (
            f"An AI model ({_AI_MODEL}) chose which preauthorized controls to use on "
            f"<code>{target}</code> in a sandboxed browser, and what to report."
        )
    return (
        f"A scripted detector, not an AI model, explored <code>{target}</code> in a "
        "sandboxed browser."
    )


_HISTORY_COLUMNS = ("Job", "Journey", "Started", "State", "Verified findings")
_JOURNEYS = {
    "login": "Tries the sign-in form with a wrong and then a right password.",
    "search": "Searches the catalogue with matching, mixed-case, blank and unmatched queries.",
    "cart": "Adds items to the cart, changes a quantity and applies a discount code.",
}
# A Swarm runs one specialist per journey, at once, each its own job.
_SWARM = ("login", "search", "cart")
_SPECIALISTS = {
    "login": "Authentication Agent",
    "search": "Search Agent",
    "cart": "Commerce Agent",
}
_SWARM_BUTTON = (
    '<button type="submit" formaction="/swarm" formnovalidate>Run all three (Swarm)</button>'
    '<p class="muted">Swarm covers '
    + ", ".join(f"{_SPECIALISTS[journey]} ({journey.title()})" for journey in _SWARM)
    + " in three separate jobs.</p>"
)
_SWARM_PURPOSE = "Three specialists each run one journey. The Independent Verifier checks each report separately."
_SEVERITIES = ("critical", "high", "medium", "low")
# The summary's outcome, named in words so colour is never the only signal.
_OUTCOMES = {
    "found": "Problem found",
    "clear": "No problem confirmed",
    "waiting": "In progress",
    "unverified": "Not verified",
    "none": "No result",
}

_STAGES = (
    ("PENDING", "Queued"),
    ("RUNNING", "Detector exploring"),
    ("VERIFYING", "Independent check"),
    ("COMPLETED", "Done"),
)


def _badge(state: str) -> str:
    slug = re.sub(r"[^a-z_]", "", state.lower())
    return f'<span class="badge st-{slug}">{escape(state)}</span>'


def _severity_badge(severity: object) -> str:
    level = str(severity).lower()
    kind = level if level in _SEVERITIES else "other"
    return f'<span class="sev sev-{kind}">{escape(str(severity).upper())}</span>'


def _rank(finding: dict[str, Any]) -> int:
    level = str(finding.get("severity", "")).lower()
    return _SEVERITIES.index(level) if level in _SEVERITIES else len(_SEVERITIES)


def _progress(state: str) -> str:
    """Where the job is, as four stages; nothing for jobs that ended without a result."""
    names = [name for name, _ in _STAGES]
    if state not in names:
        return ""
    now = names.index(state)
    steps = "".join(
        f'<li class="now" aria-current="step">{label}</li>'
        if number == now
        else f'<li class="done">{label}</li>'
        if number < now
        else f"<li>{label}</li>"
        for number, (_, label) in enumerate(_STAGES)
    )
    return f'<ol class="progress" aria-label="Progress">{steps}</ol>'


def _duration(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        minutes = int(seconds // 60)
        return f"{minutes} {_noun(minutes, 'minute')}"
    return f"{seconds:g} {_noun(1 if seconds == 1 else 2, 'second')}"


def _noun(count: int, word: str) -> str:
    return word if count == 1 else word + "s"


def _detector_seconds(job: dict[str, Any]) -> float | None:
    trace = job.get("trace") or []
    try:
        start = datetime.fromisoformat(str(trace[0]["utc"]))
        end = next(
            datetime.fromisoformat(str(event["utc"]))
            for event in trace
            if event.get("event") == "completed"
        )
    except (IndexError, KeyError, ValueError, StopIteration):
        return None
    return (end - start).total_seconds()


def _verdict(
    job: dict[str, Any],
    report: dict[str, Any] | None,
    state: str,
    *,
    limit: float = _VERIFICATION_LIMIT_SECONDS,
) -> str:
    """The page's answer in one plain sentence, then the numbers behind it."""
    journey = escape(str(job.get("request", {}).get("journey", "")).title())
    tiles = ""
    outcome = "none"
    if state in _ACTIVE or state == "VERIFYING":
        outcome = "waiting"
    elif state == "UNVERIFIED" or (
        state == "COMPLETED" and report is not None and report.get("configured") is False
    ):
        outcome = "unverified"
    elif state == "COMPLETED" and report is not None:
        outcome = "found" if report.get("verified") else "clear"
    if state == "PENDING":
        text = f"The {journey} check is queued and starts in a moment. This page updates by itself."
    elif state in _ACTIVE:
        text = f"The detector is exploring the {journey} journey. This page updates by itself."
    elif state == "VERIFYING":
        text = (
            "The detector has finished. Independent verification is running: a fresh, "
            "independent browser is replaying what it found."
        )
    elif state == "UNVERIFIED":
        text = (
            f"The detector finished, but independent verification did not finish within "
            f"{_duration(limit)}. Nothing on this page is confirmed. Reload this page to check "
            "again, or ask the operator to check the verifier."
        )
    elif state != "COMPLETED" or report is None:
        text = f"This job ended without a result ({escape(state)})."
        reason = explain(job.get("error_code"))
        if reason:
            text = f"{text} {escape(reason)}"
    elif report.get("configured") is False:
        text = (
            "The detector finished, but nothing on this page is confirmed: independent "
            "verification is not configured for this target."
        )
    else:
        verified = report.get("verified", [])
        unresolved = report.get("unresolved", [])
        if len(verified) == 1:
            text = f"1 confirmed problem: {escape(verified[0]['title'])}."
        elif verified:
            top = min(verified, key=_rank)
            text = f"{len(verified)} confirmed problems. The most severe: {escape(top['title'])}."
        else:
            rejected = sum(item["reason"] in _REJECTED for item in unresolved)
            undecided = len(unresolved) - rejected
            if rejected and undecided:
                detail = (
                    f"The verifier rejected {rejected} of the detector's claims, "
                    f"and {undecided} could not be checked."
                )
            elif rejected:
                detail = f"The verifier rejected {rejected} of the detector's claims."
            elif undecided:
                detail = f"{undecided} of the detector's claims could not be checked."
            else:
                detail = "The detector reported nothing to check."
            text = f"No confirmed problems. {detail}"
        claims = len(verified) + len(unresolved)
        worst = escape(str(min(verified, key=_rank)["severity"]).upper()) if verified else "—"
        cells = [
            (str(len(verified)), _noun(len(verified), "verified finding")),
            (worst, "worst severity"),
            (str(claims), _noun(claims, "detector claim")),
        ]
        seconds = _detector_seconds(job)
        if seconds is not None:
            cells.append((f"{seconds:.1f} s", "detector run time"))
        tiles = (
            '<div class="tiles">'
            + "".join(
                f'<div class="tile"><b>{value}</b><span>{caption}</span></div>'
                for value, caption in cells
            )
            + "</div>"
        )
    label = _OUTCOMES[outcome]
    if outcome == "found" and report is not None and len(report.get("verified", [])) > 1:
        label = "Problems found"
    return (
        f'<section class="summary" data-outcome="{outcome}" aria-label="Summary">'
        f'<p class="eyebrow">{label}</p><p class="verdict">{text}</p>{tiles}</section>'
    )


@dataclass(frozen=True)
class _Card:
    html: str
    active: bool


def _swarm_card(
    job: dict[str, Any], report: dict[str, Any] | None, state: str, limit: float
) -> _Card:
    journey = str(job["request"]["journey"])
    name = _SPECIALISTS.get(journey, journey.title())
    job_id = escape(str(job["id"]))
    result = job.get("result") or {}
    usage = (
        '<dl class="swarm-usage"><div><dt>Settled cost</dt>'
        f"<dd>{money(result['cost_microusd'])}</dd></div>"
        f"<div><dt>Tokens in / out</dt><dd>{result.get('input_tokens', 0):,} / "
        f"{result.get('output_tokens', 0):,}</dd></div></dl>"
        if "cost_microusd" in result
        else ""
    )
    html = (
        '<article class="card swarm-card">'
        f'<p class="eyebrow">{escape(journey.title())}</p><h2>{escape(name)}</h2>'
        f'<p class="meta"><a href="/jobs/{job_id}">Job {job_id[:12]}</a>'
        f"<span>State: {_badge(state)}</span></p>"
        f"{_verdict(job, report, state, limit=limit)}{usage}</article>"
    )
    return _Card(html, job["state"] in _ACTIVE)


def _figures(job_id: str, number: int, finding: dict[str, Any]) -> str:
    """The verifier's screenshots first, the first one large; the detector's after, small.

    Each keeps its index in the report, which is how the evidence route finds it.
    """
    shown = [
        (index, who, ref) for index, (who, ref) in enumerate(_evidence(finding)) if _shown(ref)
    ]
    # Verifier first, and within it the oracle's own failure screenshot: it shows the state
    # the expected and observed values come from. The replay of the detector's steps can
    # differ (a model may add other items), so it follows under its own caption.
    shown.sort(
        key=lambda item: (
            item[1] != "Verifier",
            not str(item[2].get("path", "")).endswith("-oracle-failure.png"),
        )
    )  # stable: report order otherwise
    figures = []
    for position, (index, who, ref) in enumerate(shown):
        lead = position == 0 and who == "Verifier"
        replay = who == "Verifier" and str(ref.get("path", "")).endswith("-replay.png")
        caption = (
            "Verifier replay of the detector's steps"
            if replay and not lead
            else f"{who} screenshot"
        )
        src = f"/jobs/{escape(job_id)}/findings/{number}/evidence/{index}"
        hint = (
            '<p class="hint">Top left of the page, at full size. '
            "Select it to open the whole screenshot.</p>"
            if lead
            else ""
        )
        # The caption goes first, so it cannot read as the heading of the next screenshot.
        figures.append(
            f'<figure class="{"lead" if lead else "thumb"}">'
            f"<figcaption>{escape(caption)}</figcaption>"
            f'<a href="{src}"><img alt="{who} screenshot {escape(Path(str(ref["path"])).name)}" '
            f'src="{src}"></a>{hint}</figure>'
        )
    return "".join(figures)
