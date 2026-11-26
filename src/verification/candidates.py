"""Build a verifier Candidate from a harness report's evidence reference.

Everything is resolved against the gateway's own records: the screenshot must be the logged
evidence of the cited gateway action, inside the attempt directory, and the cited actions are
the replayable gateway actions up to that screenshot. Nothing the model wrote decides which
actions or files are cited.
"""

import re
from hashlib import file_digest
from pathlib import Path

from pydantic import ValidationError

from src.browser.gateway import EvidenceRef
from src.control_plane.evidence import EvidenceError, attempt_file, read_attempt_actions
from src.verification.models import Assertion, Candidate, Journey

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
    assertion: Assertion | None = None,
) -> Candidate:
    if not evidence_ref or len(evidence_ref) > 300:
        raise CandidateError("malformed_evidence_ref")
    match = _REFERENCE.fullmatch(evidence_ref)
    if match is None:
        raise CandidateError("malformed_evidence_ref")
    if not match["path"].startswith(f"{job_id}/{attempt}/"):
        raise CandidateError("evidence_from_other_attempt")
    first, last = int(match["first"]), int(match["last"])
    if not 1 <= first <= last:
        raise CandidateError("invalid_action_range")
    try:
        entries = read_attempt_actions(artifacts, job_id, attempt)
        path = attempt_file(artifacts, job_id, attempt, artifacts / match["path"])
        shot = entries.get(last)
        if first not in entries or shot is None or shot["kind"] != "screenshot":
            raise CandidateError("evidence_not_logged")
        proof = EvidenceRef.model_validate(shot.get("evidence"))
        if (
            proof.path,
            proof.job_id,
            proof.attempt,
            proof.kind,
            proof.action_id,
            proof.sensitive,
        ) != (
            match["path"],
            job_id,
            attempt,
            "screenshot",
            last,
            False,
        ):
            raise CandidateError("evidence_mismatch")
        with path.open("rb") as handle:
            if file_digest(handle, "sha256").hexdigest() != proof.sha256:
                raise CandidateError("evidence_modified")
    except (EvidenceError, OSError, ValidationError):
        raise CandidateError("invalid_attempt_evidence") from None
    cited = tuple(
        e["action_id"]
        for e in entries.values()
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
            evidence=(proof,),
            assertion=assertion,
        )
    except ValidationError:
        raise CandidateError("invalid_candidate") from None
