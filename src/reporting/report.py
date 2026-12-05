"""Evidence report built only from gate output. The reporter cannot change a verdict."""

import json
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from src.browser.gateway import EvidenceRef
from src.control_plane.models import StrictModel
from src.verification.gate import GateOutcome, Unresolved
from src.verification.models import Candidate, CreditBasis, Severity, Verdict, VerdictKind

UNTRUSTED = "[untrusted detector claim] "

# Gate reasons where the verifier decided the claim is wrong. The web tier keeps an identical
# copy (frontend/web/app.py), checked by a test, because it imports nothing from src.
REJECTED_REASONS = {
    "not_reproduced": "The claimed issue did not reproduce in a fresh browser.",
    "rejected_evidence": "Its evidence was missing, modified or from another attempt.",
}
# Every other reason that kept a claim out of the verified findings.
UNDECIDED_REASONS = {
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


class ReportFinding(StrictModel):
    finding_id: str
    journey: str
    title: str
    severity: Severity
    claim: str
    steps: tuple[str, ...]
    expected: str
    observed: str
    oracle_id: str
    detector_evidence: tuple[EvidenceRef, ...]
    verifier_evidence: tuple[EvidenceRef, ...]
    property: str | None = None  # the public property the finding committed to, if any


class UnresolvedFinding(StrictModel):
    finding_id: str
    journey: str
    title: str
    claim: str
    reason: str  # the gate's reason: a verdict kind, or why the gate refused the verdict
    property: str | None = None
    # The signed verdict's kind and the verifier's own reason, when the gate had one.
    verdict: VerdictKind | None = None
    verifier_reason: str | None = None


class Report(StrictModel):
    job_id: str
    generated_at: str
    verified: tuple[ReportFinding, ...]
    unresolved: tuple[UnresolvedFinding, ...]
    counts: dict[str, int]
    credit_basis: CreditBasis = "journey_oracle"


def build_report(outcome: GateOutcome, *, detector_artifacts: Path) -> Report:
    root = detector_artifacts.resolve()
    verified = tuple(
        ReportFinding(
            finding_id=item.candidate.finding_id,
            journey=item.candidate.journey,
            title=item.candidate.title,
            severity=item.verdict.severity or "medium",
            claim=UNTRUSTED + item.candidate.claim,
            steps=_steps(root, item.candidate),
            expected=item.verdict.expected,
            observed=item.verdict.observed,
            oracle_id=item.verdict.oracle_id or "",
            detector_evidence=item.candidate.evidence,
            verifier_evidence=item.verdict.evidence,
            property=_property(item.candidate),
        )
        for item in outcome.verified
    )
    unresolved = tuple(
        UnresolvedFinding(
            finding_id=item.candidate.finding_id,
            journey=item.candidate.journey,
            title=item.candidate.title,
            claim=UNTRUSTED + item.candidate.claim,
            reason=item.reason,
            property=_property(item.candidate),
            verdict=signed.verdict if (signed := _signed(item)) else None,
            verifier_reason=signed.reason if signed else None,
        )
        for item in outcome.unresolved
    )
    return Report(
        job_id=outcome.job_id,
        generated_at=datetime.now(UTC).isoformat(),
        verified=verified,
        unresolved=unresolved,
        counts={"verified": len(verified), "unresolved": len(unresolved)},
        credit_basis=outcome.credit_basis,
    )


def _property(candidate: Candidate) -> str | None:
    return candidate.assertion.property if candidate.assertion is not None else None


def _signed(item: Unresolved) -> Verdict | None:
    """The verdict, unless the gate refused it for a bad signature: nothing unsigned is kept."""
    return item.verdict if item.reason != "invalid_verdict_signature" else None


def _steps(root: Path, candidate: Candidate) -> tuple[str, ...]:
    log = root / candidate.job_id / str(candidate.attempt) / "actions.jsonl"
    cited = set(candidate.action_ids)
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return tuple(describe_action(e) for e in entries if e["action_id"] in cited)


def _target(locator: dict[str, str | None]) -> str:
    if locator.get("role"):
        name = locator.get("name")
        return f'{locator["role"]} "{name}"' if name else str(locator["role"])
    if locator.get("label"):
        return f'"{locator["label"]}"'
    if locator.get("text"):
        return f'text "{locator["text"]}"'
    return f"test id {locator.get('test_id')}"


def describe_action(entry: dict[str, object]) -> str:
    """One gateway action as a sentence, as the verified report shows replay steps."""
    kind = entry["kind"]
    locator = entry.get("locator") or {}
    assert isinstance(locator, dict)
    if kind == "navigate":
        return f"Navigate to {entry['path']}"
    if kind == "click":
        return f"Click {_target(locator)}"
    if kind == "fill":
        if entry.get("secret_ref"):
            return f"Fill {_target(locator)} with secret {entry['secret_ref']}"
        return f'Fill {_target(locator)} with "{entry.get("value")}"'
    if kind == "select":
        return f'Select "{entry.get("value")}" in {_target(locator)}'
    if kind == "press":
        suffix = f" in {_target(locator)}" if locator else ""
        return f"Press {entry.get('key')}{suffix}"
    if kind == "screenshot":
        return f"Take screenshot {entry.get('label')}"
    return "Observe the page"


def render_markdown(report: Report) -> str:
    rejected = [item for item in report.unresolved if item.reason in REJECTED_REASONS]
    undecided = [item for item in report.unresolved if item.reason not in REJECTED_REASONS]
    lines = [
        f"# QA report for job {report.job_id}",
        "",
        f"Generated {report.generated_at}. Verified: {report.counts['verified']}. "
        f"Rejected: {len(rejected)}. Not verified: {len(undecided)}.",
        "",
        "## Verified findings",
        "",
    ]
    if not report.verified:
        lines += ["None.", ""]
    for finding in report.verified:
        lines += [
            f"### [{finding.severity.upper()}] {_md(finding.title)}",
            "",
            f"- Journey: {finding.journey}. Oracle: `{finding.oracle_id}`.",
            f"- Expected: {_md(finding.expected)}",
            f"- Observed: {_md(finding.observed)}",
            f"- Claim: {_md(finding.claim)}",
            "",
            "Steps to reproduce:",
            "",
            *[f"{n}. {_md(step)}" for n, step in enumerate(finding.steps, start=1)],
            "",
            "Evidence: "
            + ", ".join(
                f"`{ref.path}`" for ref in finding.detector_evidence + finding.verifier_evidence
            ),
            "",
        ]
    for heading, items, reasons in (
        ("Rejected by the verifier", rejected, REJECTED_REASONS),
        ("Not verified", undecided, UNDECIDED_REASONS),
    ):
        if items:
            lines += [f"## {heading}", ""]
        for item in items:
            why = reasons.get(item.reason, f"Reason: {item.reason}.")
            lines.append(f"- {_md(item.title)} ({item.journey}): {_md(why)} {_md(item.claim)}")
        if items:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _md(text: str) -> str:
    # Untrusted text stays on one line and cannot open HTML or links.
    flat = escape(" ".join(text.split()), quote=False)
    for char in "[]()":
        flat = flat.replace(char, "\\" + char)
    return flat
