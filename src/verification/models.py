"""Verification contracts. Detector output is a candidate; only the verifier writes verdicts."""

import re
from typing import Literal, Protocol

from pydantic import Field, field_validator

from src.browser.gateway import EvidenceRef, Gateway
from src.control_plane.models import StrictModel

Journey = Literal["login", "search", "cart"]
Severity = Literal["critical", "high", "medium", "low"]
VerdictKind = Literal[
    "reproduced", "not_reproduced", "inconclusive", "rejected_evidence", "infra_error"
]


class OracleVerdict(StrictModel):
    oracle: str
    status: Literal["pass", "fail", "inconclusive"]
    expected: str
    observed: str
    action_ids: tuple[int, ...]

    @property
    def passed(self) -> bool:
        return self.status == "pass"


class OracleSuite(Protocol):
    def for_journey(self, journey: str) -> tuple[str, ...]: ...
    def severity(self, oracle: str) -> Severity: ...
    async def run(self, oracle: str, gateway: Gateway) -> OracleVerdict: ...


class Candidate(StrictModel):
    """A detector's claim. Every text field is untrusted."""

    job_id: str
    attempt: int = Field(ge=1)
    finding_id: str
    journey: Journey
    title: str = Field(min_length=1, max_length=120)
    claim: str = Field(default="", max_length=500)
    action_ids: tuple[int, ...] = Field(min_length=1, max_length=200)
    evidence: tuple[EvidenceRef, ...] = Field(min_length=1, max_length=20)

    @field_validator("job_id")
    @classmethod
    def hex_job(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{32}", value):
            raise ValueError("invalid job id")
        return value

    @field_validator("finding_id")
    @classmethod
    def simple_id(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", value):
            raise ValueError("invalid finding id")
        return value


class Verdict(StrictModel):
    job_id: str
    attempt: int
    finding_id: str
    verdict: VerdictKind
    reason: str | None = None
    oracle_id: str | None = None
    severity: Severity | None = None
    expected: str = ""
    observed: str = ""
    oracles_run: tuple[str, ...] = ()  # "oracle:status" for every oracle the verifier ran
    replay_status: Literal["replayed", "replay_diverged", "not_run"] = "not_run"
    verifier_job_id: str
    evidence: tuple[EvidenceRef, ...] = ()
    utc: str
    signature: str = ""
