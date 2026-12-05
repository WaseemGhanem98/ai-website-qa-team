"""Per-finding receipt fields in the gate-built report (Study 3, gap G5).

Each finding names the public property it committed to. An unresolved finding also keeps the
verifier's verdict and the verifier's own reason, beside the gate's reason. A report stored
before these fields existed must still load.
"""

import json

from src.browser.gateway import EvidenceRef
from src.reporting.report import Report, UnresolvedFinding, build_report
from src.verification.gate import GateOutcome, Published, Unresolved
from src.verification.models import Assertion, Candidate, Verdict

JOB = "a" * 32


def _candidate(finding_id: str, prop: str | None) -> Candidate:
    return Candidate(
        job_id=JOB,
        attempt=1,
        finding_id=finding_id,
        journey="cart",
        title="Cart total",
        claim="The total ignores the quantity.",
        action_ids=(1,),
        evidence=(
            EvidenceRef(
                kind="screenshot",
                path=f"{JOB}/1/002-shot.png",
                sha256="0" * 64,
                job_id=JOB,
                attempt=1,
                action_id=2,
            ),
        ),
        assertion=Assertion(property=prop) if prop else None,
    )


def _verdict(finding_id: str, kind: str, reason: str | None = None) -> Verdict:
    return Verdict(
        job_id=JOB,
        attempt=1,
        finding_id=finding_id,
        verdict=kind,  # type: ignore[arg-type]
        reason=reason,
        oracle_id="cart.total_reflects_quantity" if kind == "reproduced" else None,
        verifier_job_id="b" * 32,
        utc="2026-12-05T00:00:00+00:00",
        signature="s",
    )


def test_each_finding_keeps_its_property_verdict_and_the_verifiers_reason(tmp_path):
    actions = tmp_path / JOB / "1" / "actions.jsonl"
    actions.parent.mkdir(parents=True)
    actions.write_text(json.dumps({"action_id": 1, "kind": "navigate", "path": "/cart"}) + "\n")
    published = _candidate("f1", "cart.line_quantity_total")
    unsure = _candidate("f2", "cart.prices_match_catalog")
    held = _candidate("f3", "cart.discount_applied_once")
    refused = _candidate("f4", None)
    outcome = GateOutcome(
        job_id=JOB,
        verified=(Published(candidate=published, verdict=_verdict("f1", "reproduced")),),
        unresolved=(
            Unresolved(
                candidate=unsure,
                verdict=_verdict("f2", "inconclusive", "replay_diverged"),
                reason="inconclusive",
            ),
            Unresolved(
                candidate=held, verdict=_verdict("f3", "not_reproduced"), reason="not_reproduced"
            ),
            Unresolved(candidate=refused, verdict=None, reason="not_verified"),
        ),
        credit_basis="replay_assertion",
    )
    report = build_report(outcome, detector_artifacts=tmp_path)
    (verified,) = report.verified
    assert verified.property == "cart.line_quantity_total"
    rows = [(u.property, u.reason, u.verdict, u.verifier_reason) for u in report.unresolved]
    assert rows == [
        ("cart.prices_match_catalog", "inconclusive", "inconclusive", "replay_diverged"),
        ("cart.discount_applied_once", "not_reproduced", "not_reproduced", None),
        (None, "not_verified", None, None),
    ]
    # Whether a property is a decoy is decided on the trusted side only, never in the report.
    assert "decoy" not in json.dumps(report.model_dump(mode="json"))


def test_an_unsigned_verdict_lends_the_report_neither_its_kind_nor_its_reason(tmp_path):
    forged = _candidate("f1", "cart.line_quantity_total")
    outcome = GateOutcome(
        job_id=JOB,
        verified=(),
        unresolved=(
            Unresolved(
                candidate=forged,
                verdict=_verdict("f1", "inconclusive", "replay_diverged"),
                reason="invalid_verdict_signature",
            ),
        ),
    )
    (item,) = build_report(outcome, detector_artifacts=tmp_path).unresolved
    assert (item.reason, item.verdict, item.verifier_reason) == (
        "invalid_verdict_signature",
        None,
        None,
    )


def test_a_report_stored_before_the_receipt_fields_still_loads():
    old = {
        "job_id": JOB,
        "generated_at": "2026-11-22T00:00:00+00:00",
        "verified": [
            {
                "finding_id": "f1",
                "journey": "cart",
                "title": "t",
                "severity": "high",
                "claim": "c",
                "steps": [],
                "expected": "x",
                "observed": "y",
                "oracle_id": "cart.total_reflects_quantity",
                "detector_evidence": [],
                "verifier_evidence": [],
            }
        ],
        "unresolved": [
            {"finding_id": "f2", "journey": "cart", "title": "t", "claim": "c", "reason": "x"}
        ],
        "counts": {"verified": 1, "unresolved": 1},
    }
    report = Report.model_validate(old)
    assert report.verified[0].property is None
    assert report.unresolved[0] == UnresolvedFinding(
        finding_id="f2", journey="cart", title="t", claim="c", reason="x"
    )
    assert (report.unresolved[0].verdict, report.unresolved[0].verifier_reason) == (None, None)
