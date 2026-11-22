"""Build a verifier Candidate from a harness report's evidence reference.

Everything is resolved against the gateway's own records: the screenshot must be the logged
evidence of the cited gateway action, inside the attempt directory, and the cited actions are
the replayable gateway actions up to that screenshot. Nothing the model wrote decides which
actions or files are cited.
"""

import json
import re
from pathlib import Path

from pydantic import ValidationError

from src.browser.gateway import EvidenceRef
from src.verification.models import Candidate, Journey

_REFERENCE = re.compile(
    r"(?P<path>[0-9a-f]{32}/\d+/[0-9]{3}-[a-z0-9_-]{1,40}\.png)"
    r"#actions=(?P<first>\d+)-(?P<last>\d+)"
)
_REPLAYABLE = {"navigate", "click", "fill", "select", "press"}


class CandidateError(ValueError):
    pass


def candidate_from_evidence(
    *,
    artifacts: Path,
    job_id: str,
    attempt: int,
    finding_id: str,
    journey: Journey,
    title: str,
    claim: str,
    evidence_ref: str | None,
) -> Candidate:
    match = _REFERENCE.fullmatch(evidence_ref or "")
    if match is None:
        raise CandidateError("malformed_evidence_ref")
    if not match["path"].startswith(f"{job_id}/{attempt}/"):
        raise CandidateError("evidence_from_other_attempt")
    last = int(match["last"])
    log = artifacts.resolve() / job_id / str(attempt) / "actions.jsonl"
    try:
        entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    except OSError:
        raise CandidateError("action_log_missing") from None
    shot = next((e for e in entries if e["action_id"] == last), None)
    if shot is None or shot.get("kind") != "screenshot" or not shot.get("evidence"):
        raise CandidateError("evidence_not_logged")
    if shot["evidence"]["path"] != match["path"]:
        raise CandidateError("evidence_mismatch")
    cited = tuple(
        e["action_id"]
        for e in entries
        if e["action_id"] <= last and e["outcome"] == "ok" and e["kind"] in _REPLAYABLE
    )
    if not cited:
        raise CandidateError("no_replayable_actions")
    try:
        return Candidate(
            job_id=job_id,
            attempt=attempt,
            finding_id=finding_id,
            journey=journey,
            title=title[:120] or "Untitled finding",
            claim=claim[:500],
            action_ids=cited,
            evidence=(EvidenceRef.model_validate(shot["evidence"]),),
        )
    except ValidationError:
        raise CandidateError("invalid_candidate") from None
