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
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.responses import Response

from frontend.web.client import ApiError, ControlPlaneClient
from frontend.web.operators import valid_token
from frontend.web.users import LoginLimits, Session, UserStore

_COOKIE = "qa_session"
_DEFAULT_LIMITS = LoginLimits()
_JOB = re.compile(r"[0-9a-f]{32}")
_APPROVAL = re.compile(r"[0-9a-f]{32}")
_DECISIONS = ("approved", "denied")
_SCREENSHOT = re.compile(r"[A-Za-z0-9_-]{1,64}\.png")
_ACTIVE = {"PENDING", "RUNNING"}
_HEADERS = {
    "content-security-policy": "default-src 'self'; img-src 'self'; style-src 'unsafe-inline'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
}
_STYLE = """
body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1b1b1f;background:#fafafa}
header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #ddd;margin-bottom:1rem}
h1{font-size:1.4rem}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e3e3e3;padding:.4rem;text-align:left}
.tag{display:inline-block;padding:.05rem .5rem;border-radius:.6rem;background:#e8e8ef;font-size:.85rem}
.warn{background:#fff4d6;border:1px solid #f0d58a;padding:.6rem;border-radius:.4rem}
.err{color:#9b1c1c}button{font:inherit;padding:.35rem .9rem}img{max-width:100%;border:1px solid #ddd}
label{display:block;margin:.5rem 0}form.inline{display:inline}
nav{display:flex;gap:.8rem;align-items:center}select,input{font:inherit}
"""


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
    operator_tokens: Mapping[str, str] | None = None,
) -> FastAPI:
    api = ControlPlaneClient(api_url)
    operators = _operator_tokens(operator_tokens or {})
    if operators and not api.loopback:
        raise ValueError("operator_api_not_loopback")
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

    def current(request: Request) -> Session | None:
        return users.session(request.cookies.get(_COOKIE))

    def page(
        title: str, body: str, session: Session | None, *, status: int = 200, refresh: bool = False
    ) -> HTMLResponse:
        meta = '<meta http-equiv="refresh" content="2">' if refresh else ""
        nav = ""
        if session is not None:
            approvals = (
                '<a href="/approvals">Approvals</a> ' if session.user.username in operators else ""
            )
            nav = (
                f"<span>{escape(session.user.username)} · {escape(session.user.tenant)}</span>"
                f' <a href="/jobs">Jobs</a> <a href="/jobs/new">New job</a> {approvals}'
                f'<form class="inline" method="post" action="/logout">{_csrf(session)}'
                '<button type="submit">Log out</button></form>'
            )
        html = (
            f'<!doctype html><html lang="en"><head><meta charset="utf-8">{meta}'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(title)} · QA Team</title><style>{_STYLE}</style></head><body>"
            f"<header><strong>AI Website QA Team</strong><nav>{nav}</nav></header>"
            f"<main><h1>{escape(title)}</h1>{body}</main></body></html>"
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

    @app.get("/")
    def home(request: Request) -> Response:
        return RedirectResponse("/jobs" if current(request) else "/login", status_code=303)

    @app.get("/login")
    def login_form(request: Request) -> Response:
        return page("Log in", _LOGIN, current(request))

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
            return page("Log in", body, None, status=429)
        user = users.authenticate(username, form.get("password", ""))
        if user is None:
            users.record_login_failure(username, client, now, login_limits)
            body = '<p class="err" role="alert">Invalid username or password</p>' + _LOGIN
            return page("Log in", body, None, status=401)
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

    @app.get("/jobs")
    async def jobs(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        rows = []
        for job_id in users.jobs_for(session.user):
            try:
                job = await api.get(job_id)
                state = job["state"]
            except ApiError:
                state = "UNAVAILABLE"
            rows.append(
                f'<tr><td><a href="/jobs/{job_id}">{job_id[:12]}</a></td>'
                f'<td><span class="tag">{escape(state)}</span></td></tr>'
            )
        table = (
            "<table><tr><th>Job</th><th>State</th></tr>" + "".join(rows) + "</table>"
            if rows
            else '<p>No jobs yet. <a href="/jobs/new">Start one</a>.</p>'
        )
        return page("Jobs", table, session)

    @app.get("/jobs/new")
    def new_job(request: Request) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        body = (
            '<form method="post" action="/jobs">'
            f"{_csrf(session)}"
            f"<p>Target: <code>{escape(target_url)}</code> (fixed by the operator)</p>"
            '<label>Journey <select name="journey">'
            + "".join(f'<option value="{escape(j)}">{escape(j.title())}</option>' for j in journeys)
            + "</select></label>"
            '<label><input type="checkbox" name="authorized" value="yes" required> '
            "I own this target or am authorized to test it.</label>"
            '<button type="submit">Start testing</button></form>'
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
        journey = form.get("journey", "")
        if form.get("authorized") != "yes" or journey not in journeys:
            body = '<p class="err" role="alert">Confirm authorization and pick a journey.</p>'
            return page("New job", body, session, status=422)
        try:
            job = await api.create(target_url, journey)  # target never comes from the form
        except ApiError:
            return page(
                "Unavailable", "<p>The control plane refused the job.</p>", session, status=502
            )
        users.record_job(job["id"], session.user)
        return RedirectResponse(f"/jobs/{job['id']}", status_code=303)

    @app.get("/jobs/{job_id}")
    async def job_page(request: Request, job_id: str) -> Response:
        session = current(request)
        if session is None:
            return to_login()
        if not owned(session, job_id):
            return not_found(session)
        job = await api.get(job_id)
        report = await api.report(job_id) if job["state"] == "COMPLETED" else None
        # Keep refreshing until the verified report exists, not just until the job ends.
        waiting = job["state"] in _ACTIVE or (job["state"] == "COMPLETED" and report is None)
        # The reproduced findings lead. The detector's own result is context, not the answer.
        body = _job_summary(job, session) + _report_body(job, report) + _detector_body(job)
        return page(f"Job {job_id[:12]}", body, session, refresh=waiting)

    @app.get("/jobs/{job_id}/status.json")
    async def status(request: Request, job_id: str) -> Response:
        session = current(request)
        if session is None:
            return JSONResponse({"error": "unauthenticated"}, status_code=401)
        if not owned(session, job_id):
            return JSONResponse({"error": "not_found"}, status_code=404)
        job = await api.get(job_id)
        return JSONResponse({"state": job["state"], "attempt": job["attempt"]})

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
        except ApiError:
            pass  # already finished; the job page shows the real state
        return RedirectResponse(f"/jobs/{job_id}", status_code=303)

    @app.get("/jobs/{job_id}/artifacts/{name}")
    async def artifact(request: Request, job_id: str, name: str) -> Response:
        session = current(request)
        if session is None or not owned(session, job_id) or not _SCREENSHOT.fullmatch(name):
            return not_found(session)
        job = await api.get(job_id)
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
        job = await api.get(job_id)
        report = await api.report(job_id) if job["state"] == "COMPLETED" else None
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
    return refused(session, 502, "The approval service refused the request.")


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
        return "<h2>Verification</h2><p>Independent verification is running.</p>"
    if report.get("configured") is False:
        return "<h2>Verification</h2><p>Independent verification is not configured for this target.</p>"
    verified = report.get("verified", [])
    parts = [f"<h2>Verified findings ({len(verified)})</h2>"]
    if not verified:
        parts.append("<p>No finding was independently reproduced.</p>")
    for number, finding in enumerate(verified):
        steps = "".join(f"<li>{escape(step)}</li>" for step in finding["steps"])
        shots = "".join(
            f'<img alt="{who} screenshot {escape(Path(str(ref["path"])).name)}" '
            f'src="/jobs/{escape(job["id"])}/findings/{number}/evidence/{index}">'
            for index, (who, ref) in enumerate(_evidence(finding))
            if _shown(ref)
        )
        parts.append(
            f'<section><h3><span class="tag">{escape(finding["severity"].upper())}</span> '
            f"{escape(finding['title'])}</h3>"
            f"<p>Reproduced by oracle <code>{escape(finding['oracle_id'])}</code> "
            "in a fresh browser.</p>"
            f"<p>Expected: {escape(finding['expected'])}<br>"
            f"Observed: {escape(finding['observed'])}</p><ol>{steps}</ol>"
            f'<p class="warn">{escape(finding["claim"])}</p>{shots}</section>'
        )
    unresolved = report.get("unresolved", [])
    rejected = [item for item in unresolved if item["reason"] in _REJECTED]
    undecided = [item for item in unresolved if item["reason"] not in _REJECTED]
    if rejected:
        parts.append(
            f"<h2>Rejected by the verifier ({len(rejected)})</h2>"
            "<p>These claims failed reproduction or did not meet the evidence checks.</p>"
            + _claims(rejected, _REJECTED)
        )
    if undecided:
        parts.append(
            f"<h2>Not verified ({len(undecided)})</h2>"
            "<p>These claims got no reproduced verdict, so they are not findings.</p>"
            + _claims(undecided, _UNDECIDED)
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
        f'<br><span class="warn">{escape(item["claim"])}</span></li>'
        for item in items
    )
    return f"<ul>{rows}</ul>"


def _csrf(session: Session) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(session.csrf)}">'


def _job_summary(job: dict[str, Any], session: Session) -> str:
    state = job["state"]
    parts = [
        f'<p>State: <span class="tag">{escape(state)}</span> · attempt {int(job["attempt"])}</p>',
        f"<p>Target: <code>{escape(job['request']['target_url'])}</code> · journey "
        f"{escape(job['request']['journey'])}</p>",
    ]
    if state in _ACTIVE:
        parts.append(
            f'<form method="post" action="/jobs/{job["id"]}/cancel">{_csrf(session)}'
            '<button type="submit">Cancel</button></form>'
        )
    if job.get("error_code"):
        parts.append(f'<p class="err">Error: {escape(job["error_code"])}</p>')
    return "".join(parts)


def _detector_body(job: dict[str, Any]) -> str:
    parts = []
    result = job.get("result")
    if result:
        steps = "".join(f"<li>{escape(step)}</li>" for step in result["reproduction_steps"])
        shots = "".join(
            f'<img alt="Screenshot {escape(Path(a).name)}" '
            f'src="/jobs/{job["id"]}/artifacts/{escape(Path(a).name)}">'
            for a in result["artifacts"]
            if a.endswith(".png")
        )
        parts.append(
            f"<h2>Detector result: {escape(result['outcome'])}</h2>"
            '<p class="warn">Not independently verified. This is the detector\'s result, '
            "not a reproduced finding.</p>"
            f"<p>Severity: {escape(result['severity'])}</p>"
            f"<p>Expected: {escape(result['expected'])}<br>Observed: {escape(result['observed'])}"
            f"</p><ol>{steps}</ol>{shots}"
        )
    events = "".join(
        f"<li><code>{escape(e['utc'])}</code> {escape(e['event'])}</li>" for e in job["trace"]
    )
    parts.append(f"<h2>Timeline</h2><ul>{events}</ul>")
    return "".join(parts)


_LOGIN = (
    '<form method="post" action="/login">'
    '<label>Username <input name="username" autocomplete="username" required></label>'
    '<label>Password <input name="password" type="password" autocomplete="current-password" '
    "required></label>"
    '<button type="submit">Log in</button></form>'
)
