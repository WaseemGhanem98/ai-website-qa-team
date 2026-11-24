"""Verification contracts. Detector output is a candidate; only the verifier writes verdicts."""

import hashlib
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


CreditBasis = Literal["journey_oracle", "replay_assertion"]


class Assertion(StrictModel):
    """A public behavior property the detector commits to, with typed operands. Untrusted."""

    property: str = Field(pattern=r"^[a-z]+\.[a-z_]{1,48}$")
    item: str = Field(min_length=1, max_length=60)
    quantity: int = Field(ge=1, le=99)


class AssertionCheck(StrictModel):
    status: Literal["pass", "fail", "inconclusive"]
    expected: str = ""
    observed: str = ""
    reason: str | None = None


class AssertionSuite(Protocol):
    def supports(self, journey: str, prop: str) -> bool: ...
    def oracle_for(self, prop: str) -> str: ...
    def probe(self, assertion: Assertion, page_text: str) -> AssertionCheck: ...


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
    assertion: Assertion | None = None

    def replay_digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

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
    credit_basis: CreditBasis = "journey_oracle"
    assertion: Assertion | None = None  # signed: the exact assertion this verdict credits
    candidate_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    verifier_job_id: str
    evidence: tuple[EvidenceRef, ...] = ()
    utc: str
    signature: str = ""
