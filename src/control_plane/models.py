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


class JobRequest(StrictModel):
    target_url: str = Field(max_length=200)
    journey: Literal["login"] = "login"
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


class Result(StrictModel):
    journey: Literal["login"] = "login"
    outcome: Literal["passed", "bug_candidate"]
    expected: str
    observed: str
    reproduction_steps: list[str] = Field(min_length=1)
    severity: Literal["none", "high"]
    verification: Literal["not_independently_verified"] = "not_independently_verified"
    artifacts: list[str] = Field(min_length=1)
    cost_microusd: Literal[0] = 0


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
