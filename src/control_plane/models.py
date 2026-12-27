from enum import StrEnum
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class State(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


Journey = Literal["login", "search", "cart"]


class JobRequest(StrictModel):
    target_url: str = Field(max_length=200)
    journey: Journey = "login"
    authorized: Literal[True]
    timeout_seconds: float = Field(default=20, ge=0.01, le=120, allow_inf_nan=False)

    @field_validator("target_url")
    @classmethod
    def local_benchmark_only(cls, value: str) -> str:
        url = urlsplit(value)
        if (
            url.scheme != "http"
            or url.hostname != "127.0.0.1"
            or url.username
            or url.password
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError("Only the configured local benchmark origin is supported")
        if url.port is None:
            raise ValueError("Explicit benchmark port required")
        return value.rstrip("/")


class Assertion(StrictModel):
    """A public property and the typed operands it needs, submitted by the detector.

    Which operands a property takes is decided on the trusted side, by the assertion suite.
    """

    property: str = Field(pattern=r"^[a-z]+\.[a-z_]{1,48}$")
    item: str | None = Field(default=None, min_length=1, max_length=60)
    quantity: int | None = Field(default=None, strict=True, ge=1, le=99)


class Finding(StrictModel):
    """A detector's candidate bug. Untrusted until the verifier reproduces it (Contract v2)."""

    finding_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    journey: Journey
    title: str = Field(min_length=1, max_length=120)
    claim: str = Field(default="", max_length=500)
    evidence_ref: str = Field(min_length=1, max_length=300)  # gateway "<path>#actions=a-b"
    assertion: Assertion | None = None


type DetectorLabel = Literal[
    "scripted, knows expected values",
    "AI model: OpenAI gpt-5.4-mini",
    "AI model: OpenAI gpt-5.4-nano",
    "AI model: OpenAI gpt-6-luna",
    "Codex CLI: OpenAI gpt-5.4-mini",
]


class Result(StrictModel):
    journey: Journey = "login"
    outcome: Literal["passed", "bug_candidate"]
    expected: str
    observed: str
    reproduction_steps: list[str] = Field(min_length=1)
    severity: Literal["none", "low", "medium", "high", "critical"]
    verification: Literal["not_independently_verified"] = "not_independently_verified"
    artifacts: list[str] = Field(min_length=1)
    # Contract v2: real usage. Stored v1 results (zero cost, no findings) still validate.
    cost_microusd: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    findings: list[Finding] = Field(default_factory=list, max_length=50)
    detector_label: DetectorLabel | None = None


class TraceEvent(StrictModel):
    event: str
    utc: str


class Job(StrictModel):
    id: str
    request: JobRequest
    state: State
    attempt: int
    worker: str | None
    error_code: str | None
    result: Result | None
    trace: list[TraceEvent]
