"""Server-rendered web tier: login, tenant-scoped jobs, progress, cancel, result and screenshots.

Users never reach the control-plane API directly. This app authenticates them, records which
tenant owns each job, and answers 404 for anything another tenant owns. The target is fixed by
the operator; no form field can change it.
"""

import hashlib
import hmac
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.responses import Response

from frontend.web.client import ApiError, ControlPlaneClient
from frontend.web.users import LoginLimits, Session, UserStore

_COOKIE = "qa_session"
_DEFAULT_LIMITS = LoginLimits()
_JOB = re.compile(r"[0-9a-f]{32}")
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
.note{background:#e7f1fb;border:1px solid #b6d4f2;padding:.6rem;border-radius:.4rem}
figure{margin:1rem 0}figcaption{font-size:.9rem;color:#555;margin-bottom:.25rem}
details{margin:1rem 0}summary{cursor:pointer;font-weight:600}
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
) -> FastAPI:
    api = ControlPlaneClient(api_url)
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
            nav = (
                f"<span>{escape(session.user.username)} · {escape(session.user.tenant)}</span>"
                f' <a href="/jobs">Jobs</a> <a href="/jobs/new">New job</a> '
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

    def unavailable(session: Session | None, error: ApiError) -> HTMLResponse:
        if error.status == 404:
            return not_found(session)
        return page("Unavailable", "<p>The control plane is unavailable.</p>", session, status=502)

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

    async def job_with_report(job_id: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        job = await api.get(job_id)
        report = await api.report(job_id) if job["state"] == "COMPLETED" else None
        return job, report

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
                state = _display_state(job, report)
                journey = str(job["request"]["journey"]).title()
                started = _started(job)
                if report is not None and report.get("configured") is not False:
                    found = str(len(report.get("verified", [])))
            except ApiError:
                state = "UNAVAILABLE"
            rows.append(
                f'<tr><td><a href="/jobs/{job_id}">{job_id[:12]}</a></td>'
                f"<td>{escape(journey)}</td><td>{escape(started)}</td>"
                f'<td><span class="tag">{escape(state)}</span></td><td>{escape(found)}</td></tr>'
            )
        table = (
            "<table><tr><th>Job</th><th>Journey</th><th>Started</th><th>State</th>"
            "<th>Verified findings</th></tr>" + "".join(rows) + "</table>"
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
        try:
            job, report = await job_with_report(job_id)
        except ApiError as error:
            return unavailable(session, error)
        state = _display_state(job, report)
        waiting = state in _ACTIVE or state == "VERIFYING"
        notice = _NOTICES.get(request.query_params.get("notice", ""))
        body = (
            (f'<p class="note" role="status">{notice}</p>' if notice else "")
            + _job_summary(job, session, state)
            + _report_body(job, report)
            + _detector_body(job, report)
        )
        return page(f"Job {job_id[:12]}", body, session, refresh=waiting)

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
        return JSONResponse({"state": _display_state(job, report), "attempt": job["attempt"]})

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

    return app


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
        # The caption goes first, so it cannot read as the heading of the next screenshot.
        shots = "".join(
            f"<figure><figcaption>{who} screenshot</figcaption>"
            f'<a href="{src}"><img alt="{who} screenshot {escape(Path(str(ref["path"])).name)}" '
            f'src="{src}"></a></figure>'
            for index, (who, ref) in enumerate(_evidence(finding))
            if _shown(ref)
            for src in [f"/jobs/{escape(job['id'])}/findings/{number}/evidence/{index}"]
        )
        parts.append(
            f'<section><h3><span class="tag">{escape(finding["severity"].upper())}</span> '
            f"{escape(finding['title'])}</h3>"
            f"<p>Reproduced by oracle <code>{escape(finding['oracle_id'])}</code> "
            "in a fresh browser.</p>"
            f"<p>Expected: {escape(finding['expected'])}<br>"
            f"Observed: {escape(finding['observed'])}</p><ol>{steps}</ol>"
            f'<p class="warn">{_detector_note(finding["claim"])}</p>{shots}</section>'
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
        f'<br><span class="warn">{_detector_note(item["claim"])}</span></li>'
        for item in items
    )
    return f"<ul>{rows}</ul>"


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


def _display_state(job: dict[str, Any], report: dict[str, Any] | None) -> str:
    return "VERIFYING" if job["state"] == "COMPLETED" and report is None else str(job["state"])


def _job_summary(job: dict[str, Any], session: Session, state: str) -> str:
    parts = [
        "<p>Offline benchmark · scripted detector (no model calls).</p>",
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


def _detector_body(job: dict[str, Any], report: dict[str, Any] | None) -> str:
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
        outcome = escape(result["outcome"])
        details = (
            f"<p>Severity: {escape(result['severity'])}</p>"
            f"<p>Expected: {escape(result['expected'])}<br>Observed: {escape(result['observed'])}"
            f"</p><ol>{steps}</ol>{shots}"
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
                f"not a reproduced finding.</p>{details}"
            )
    events = "".join(
        f"<li><code>{escape(e['utc'])}</code> {escape(e['event'])}</li>" for e in job["trace"]
    )
    parts.append(f"<details><summary>Detector timeline</summary><ul>{events}</ul></details>")
    return "".join(parts)


_LOGIN = (
    '<form method="post" action="/login">'
    '<label>Username <input name="username" autocomplete="username" required></label>'
    '<label>Password <input name="password" type="password" autocomplete="current-password" '
    "required></label>"
    '<button type="submit">Log in</button></form>'
)
