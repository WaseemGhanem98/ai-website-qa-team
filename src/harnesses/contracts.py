"""Harness-local types. The shared V1 API and proposed V2 schema remain separate."""

import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.control_plane.models import Assertion

type JsonObject = dict[str, object]

# C0 and C1 controls, DEL and the Unicode line and paragraph separators.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Assignment(Strict):
    job_id: UUID
    attempt: int = Field(ge=1)
    origin: str
    objective: str = Field(min_length=1, max_length=500)
    timeout_seconds: float = Field(gt=0, le=120, allow_inf_nan=False)


class Limits(Strict):
    turns: int = Field(default=8, ge=1, le=20)
    actions: int = Field(default=6, ge=1, le=20)
    cost_microusd: int = Field(default=0, ge=0)


class Observation(Strict):
    """The trusted gateway must remove secrets from model-visible text."""

    text: str = Field(min_length=1, max_length=1500)
    evidence_ref: str | None = Field(default=None, min_length=1, max_length=300)


class BrowserTools(Protocol):
    """Bound to one approved benchmark attempt by a trusted factory."""

    async def observe(self) -> Observation | dict[str, str | None]: ...
    async def activate(self, control: str) -> Observation | dict[str, str | None]: ...


type BrowserFactory = Callable[[Assignment], AbstractAsyncContextManager[BrowserTools]]


class ModelCall(Strict):
    name: str = Field(min_length=1, max_length=64)
    arguments: str = Field(max_length=4096)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class Pricing(Strict):
    """Conservative integer micro-USD rates for the configured model."""

    max_input_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)
    input_microusd_per_token: int = Field(ge=0)
    output_microusd_per_token: int = Field(ge=0)

    @property
    def reservation(self) -> int:
        return self.charge(self.max_input_tokens, self.max_output_tokens)

    def charge(self, input_tokens: int, output_tokens: int) -> int:
        return (
            input_tokens * self.input_microusd_per_token
            + output_tokens * self.output_microusd_per_token
        )


class Model(Protocol):
    @property
    def pricing(self) -> Pricing: ...

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall: ...


class HarnessError(Exception):
    """Only fixed diagnostic codes may cross the harness boundary."""


class Report(Strict):
    outcome: Literal["passed", "bug_candidate"]
    evidence_action: int = Field(ge=1)


type Operand = Literal["item", "quantity"]


class PropertyOffer(Strict):
    """One public property the harness may commit a finding to.

    The trusted side that builds the harness supplies these as data. The harness learns a
    property's name, the operands a report on it carries and one sentence for the model. It
    never learns how the property is checked or scored.
    """

    name: str = Field(pattern=r"^[a-z]+\.[a-z_]{1,48}$")
    says: str = Field(min_length=1, max_length=200)
    operands: tuple[Operand, ...] = ()

    @field_validator("operands")
    @classmethod
    def _each_operand_once(cls, operands: tuple[Operand, ...]) -> tuple[Operand, ...]:
        if len(set(operands)) != len(operands):
            raise ValueError("duplicate_operand")
        return operands


class AssertionReport(Assertion):
    """A report_assertion call: one property, its operands and the cited action.

    Which operands the property takes is checked against the offer, in `parse_report`.
    """

    evidence_action: int = Field(strict=True, ge=1)

    @field_validator("item")
    @classmethod
    def _no_control_characters(cls, item: str | None) -> str | None:
        if item is not None and _CONTROL_CHARACTERS.search(item):
            raise ValueError("control_character")
        return item


class AttemptResult(Strict):
    outcome: Literal["passed", "bug_candidate"]
    expected: str
    observed: str
    action_ids: tuple[int, ...]
    steps: tuple[str, ...]
    evidence_ref: str
    trace_ref: str
    cost_microusd: int
    input_tokens: int
    output_tokens: int
    assertion: Assertion | None = None
    verification: Literal["not_independently_verified"] = "not_independently_verified"
