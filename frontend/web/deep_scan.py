"""Server-rendered mode picker and Deep Scan dashboard."""

from html import escape
from typing import Any

from frontend.web.job_errors import explain


def money(microusd: int) -> str:
    whole, remainder = divmod(microusd, 1_000_000)
    fraction = f"{remainder:06d}".rstrip("0").ljust(2, "0")
    return f"${whole:,}.{fraction}"


def _mode(value: str, title: str, detail: str, *, checked: bool = False) -> str:
    return (
        '<label class="choice mode-card">'
        f'<input type="radio" name="mode" value="{value}"{" checked" if checked else ""}>'
        f"<span><strong>{title}</strong><small>{detail}</small></span></label>"
    )


def launch(
    csrf: str,
    choices: str,
    config: dict[str, Any],
    solo_cap: int,
    solo_total_cap: int,
    specialists: tuple[str, ...],
) -> str:
    agents = "".join(
        f"<li><strong>{escape(agent['name'])}</strong>"
        f"<small>{escape(agent['responsibility'])}</small></li>"
        for agent in config["agents"]
    )
    swarm = "".join(f"<li>{escape(name)}</li>" for name in specialists)
    return (
        '<form method="post" action="/jobs" class="card stack run-launch">'
        f'{csrf}<fieldset class="run-modes"><legend>Execution mode</legend>'
        + _mode("solo", "Solo", "One agent. One journey.", checked=True)
        + _mode("deep-scan", "Deep Scan", "Multiple perspectives. One journey.")
        + _mode("swarm", "Swarm", "Three specialists. Full coverage.")
        + "</fieldset>"
        + f'<fieldset class="choices run-journey"><legend>Journey</legend>{choices}</fieldset>'
        + '<fieldset class="run-fleet"><legend>Fleet size</legend>'
        '<select name="fleet_size" aria-label="Fleet size"><option value="3">3 agents</option>'
        f'</select><ul class="run-roles">{agents}</ul></fieldset>'
        f'<ul class="run-roles run-swarm" aria-label="Swarm agents">{swarm}</ul>'
        '<section class="run-settings" aria-label="Run settings"><dl>'
        f"<div><dt>Model</dt><dd>{escape(config['model'])}</dd></div>"
        f"<div><dt>Authorized target</dt><dd><code>{escape(config['target'])}</code></dd></div>"
        "<div><dt>Spending limits</dt><dd>"
        f'<span class="solo-limit">{money(solo_cap)} per check · '
        f"{money(solo_total_cap)} total</span>"
        f'<span class="deep-limit">{money(config["scan_cap"])} shared per scan · '
        f"{money(config['total_cap'])} across scans</span>"
        f'<span class="swarm-limit">{money(solo_cap)} per specialist · '
        f"{money(solo_total_cap)} total</span>"
        "</dd></div></dl></section>"
        '<label class="consent"><input type="checkbox" name="authorized" value="yes" required>'
        " I am authorized to test this target.</label>"
        '<button type="submit" class="primary">Launch check</button></form>'
    )


def _duration(start: float | None, end: float | None) -> str:
    return f"{max(0, end - start):.1f} s" if start is not None and end is not None else "—"


def _agent(agent: dict[str, Any]) -> str:
    usage = agent["usage"]
    state = agent["state"]
    status = {
        "PENDING": "Queued",
        "RUNNING": "Running",
        "COMPLETED": "Completed",
        "FAILED": "Failed",
        "CANCELLED": "Cancelled",
        "TIMED_OUT": "Timed out",
    }[state]
    if agent["stopping"]:
        status = "Stopping"
    verification = agent.get("verification")
    if verification == "pending":
        status = "Verifying"
    elif verification == "unavailable":
        status = "Verification unavailable"
    actions = "".join(
        f"<li>{escape(action['description'])} · {escape(action['status'])}</li>"
        for action in agent["actions"]
    )
    details = (
        "<details><summary>Recorded browser actions "
        f'({len(agent["actions"])})</summary><ol class="steps">{actions}</ol></details>'
        if actions
        else ""
    )
    responsibility = agent.get("responsibility")
    role = f'<p class="scan-role muted">{escape(responsibility)}</p>' if responsibility else ""
    error = agent["error_code"]
    reason = f'<p class="muted">{escape(explain(error) or error)}</p>' if error else ""
    return (
        '<article class="card scan-agent">'
        f"<h3>{escape(agent['name'])}</h3>{role}"
        f'<p class="scan-status" data-state="{state.lower()}">{status}</p>'
        f"{reason}<dl><div><dt>Detection time</dt><dd>"
        f"{_duration(agent['started_at'], agent['finished_at'])}</dd></div>"
        f"<div><dt>Tokens in / out</dt><dd>{usage['input_tokens']:,} / "
        f"{usage['output_tokens']:,}</dd></div>"
        f"<div><dt>Settled cost</dt><dd>{money(usage['settled_microusd'])}</dd></div>"
        f"<div><dt>Outstanding holds</dt><dd>{money(usage['uncertain_microusd'])}</dd></div></dl>"
        f"{details}</article>"
    )


def _findings(scan_id: str, summary: dict[str, Any]) -> str:
    findings = []
    for group in summary["verified"]:
        assertion = group["assertion"]
        title = assertion["property"].split(".")[-1].replace("_", " ").capitalize()
        if assertion.get("item"):
            title += f" · {assertion['item']}"
        if assertion.get("quantity") is not None:
            title += f" × {assertion['quantity']}"
        sources = group["sources"]
        evidence = "".join(
            f'<li>{escape(source["agent"])} · <a href="/deep-scans/{scan_id}/evidence/'
            f'{source["job_id"]}/{escape(source["finding"]["finding_id"])}">Replay screenshot</a></li>'
            for source in sources
        )
        count = len({source["agent"] for source in sources})
        attribution = "One reporting agent" if count == 1 else f"{count} independent discoveries"
        findings.append(
            f'<article class="scan-finding"><h3>{escape(title)}</h3>'
            f'<p class="muted">{attribution}</p>'
            f"<dl><div><dt>Expected</dt><dd>{escape(group['expected'])}</dd></div>"
            f"<div><dt>Observed on replay</dt><dd>{escape(group['observed'])}</dd></div></dl>"
            f"<ul>{evidence}</ul></article>"
        )
    return "".join(findings) or '<p class="muted">No verified findings recorded.</p>'


def _claims(items: list[dict[str, Any]], title: str) -> str:
    rows = "".join(
        f"<li><strong>{escape(item['agent'])}</strong> · "
        f"{escape(str(item['finding'].get('reason', 'missing verification evidence')).replace('_', ' '))}"
        f"<p>{escape(item['finding'].get('claim', ''))}</p></li>"
        for item in items
    )
    return (
        f"<details><summary>{title} ({len(items)})</summary><ul>{rows}</ul></details>"
        if rows
        else ""
    )


def dashboard(
    scan: dict[str, Any],
    csrf: str,
    solo: dict[str, Any] | None,
    comparisons: list[str],
    *,
    selected: str = "",
) -> str:
    summary = scan["summary"]
    agents = scan["agents"]
    scan_id = scan["id"]
    active = any(agent["state"] in {"PENDING", "RUNNING"} for agent in agents)
    completed = sum(agent["state"] == "COMPLETED" for agent in agents)
    failed = sum(agent["state"] in {"FAILED", "TIMED_OUT"} for agent in agents)
    cancelled = sum(agent["state"] == "CANCELLED" for agent in agents)
    starts = [agent["started_at"] for agent in agents if agent["started_at"] is not None]
    ends = [agent["finished_at"] for agent in agents if agent["finished_at"] is not None]
    elapsed = (
        _duration(min(starts), max(ends))
        if starts and len(starts) == len(ends) and not active
        else "—"
    )
    cost = money(scan["usage"]["settled_microusd"])
    holds = money(scan["usage"]["uncertain_microusd"])
    if active:
        status = "Running" if starts else "Queued"
    elif any(agent["stopping"] for agent in agents):
        status = "Stopping"
    elif scan["pending"]:
        status = "Verifying"
    elif cancelled == len(agents):
        status = "Cancelled"
    elif failed or cancelled:
        status = "Finished with incomplete checks"
    else:
        status = "Completed"
    cancel = (
        f'<form method="post" action="/deep-scans/{scan_id}/cancel">{csrf}'
        '<button type="submit">Cancel scan</button></form>'
        if active
        else ""
    )
    counts = (
        ("Agents", len(agents)),
        ("Verified findings", len(summary["verified"])),
        ("Duplicate findings", summary["duplicate_count"]),
        ("Rejected", len(summary["rejected"])),
        ("Unresolved", len(summary["unresolved"])),
        ("Completed", completed),
        ("Failed", failed),
        ("Cancelled", cancelled),
        ("Detection time", elapsed),
        ("Settled cost", cost),
        ("Outstanding holds", holds),
        ("Shared limit", money(scan["scan_cap"])),
    )
    metrics = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in counts)
    return (
        '<section class="card scan-overview"><div class="scan-header"><div>'
        f"<h2>{escape(scan['journey'].title())} journey</h2>"
        f'<p class="scan-status" role="status">{status} · {escape(scan["model"])}</p></div>{cancel}</div>'
        f'<dl class="scan-metrics">{metrics}</dl></section>'
        '<section class="scan-section"><h2>Agents</h2><div class="scan-agents">'
        + "".join(_agent(agent) for agent in agents)
        + '</div></section><section class="card scan-section"><h2>Verified findings</h2>'
        '<p class="muted">The Independent Verifier replays each reported claim.</p>'
        + _findings(scan_id, summary)
        + _claims(summary["rejected"], "Rejected claims")
        + _claims(summary["unresolved"], "Unresolved claims")
        + "</section>"
        + _comparison(counts, solo, comparisons, selected)
    )


def _comparison(
    counts: tuple[tuple[str, Any], ...],
    solo: dict[str, Any] | None,
    ids: list[str],
    selected: str,
) -> str:
    base = (
        '<section class="card scan-section"><h2>Compare with Solo</h2>'
        '<p class="muted">Informal comparison of runs on this journey. A controlled study '
        "would require equivalent scenarios, model versions and verification rules, repeated "
        "trials, and equal total budgets.</p>"
    )
    if not ids:
        return base + "<p>Launch a Solo check on this journey to compare.</p></section>"
    options = "".join(
        f'<option value="{escape(job)}"{" selected" if job == selected else ""}>'
        f"{escape(job[:12])}</option>"
        for job in ids
    )
    form = (
        '<form method="get" class="scan-compare" aria-label="Choose a Solo run">'
        f'<label>Solo run <select name="solo">{options}</select></label>'
        '<button type="submit">Compare</button></form>'
    )
    if solo is None:
        return base + form + "</section>"
    keys = (
        "Agents",
        "Verified findings",
        "Duplicate findings",
        "Detection time",
        "Settled cost",
        "Completed",
        "Failed",
    )
    rows = "".join(
        f'<tr><th scope="row">{key}</th><td>{solo[key]}</td><td>{value}</td></tr>'
        for key, value in counts
        if key in keys
    )
    return (
        base + form + '<p class="muted">Solo uses journey-level verification. Deep Scan uses '
        'assertion replay.</p><div class="table-wrap"><table><thead><tr><th>Metric</th>'
        "<th>Solo</th><th>Deep Scan</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div></section>"
    )
