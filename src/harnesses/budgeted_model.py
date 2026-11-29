"""Bind a model request path to operator-provisioned durable budget accounts."""

from __future__ import annotations

import asyncio
import hashlib
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.policy_db import identifier
from src.harnesses.contracts import HarnessError, JsonObject, Model, ModelCall, Pricing

if TYPE_CHECKING:
    from src.control_plane.model_run import ModelRunApproval


@dataclass(frozen=True)
class ReservedCall:
    key: str
    model: object
    task: asyncio.Task[object] | None
    ledger: BudgetLedger

    def bind_provider_request(self, request_id: str) -> None:
        try:
            identifier(request_id)
            digest = hashlib.sha256(request_id.encode("ascii")).hexdigest()
            self.ledger.bind_provider_request(self.key, digest)
        except BudgetError as error:
            raise HarnessError(str(error)) from None
        except ValueError:
            raise HarnessError("invalid_provider_request_id") from None


_reservation: ContextVar[ReservedCall | None] = ContextVar(
    "durable_model_reservation", default=None
)


def consume_reserved_call(model: object) -> ReservedCall:
    authorization = _reservation.get()
    if (
        authorization is None
        or authorization.model is not model
        or authorization.task is not asyncio.current_task()
    ):
        raise HarnessError("durable_budget_required")
    _reservation.set(None)
    return authorization


class BudgetedModel:
    def __init__(
        self,
        model: Model,
        ledger: BudgetLedger,
        account: Account,
        rates: RateCard,
        *,
        attempt: Attempt | None = None,
        approval: ModelRunApproval | None = None,
    ):
        declared_card = getattr(model, "rate_card", None)
        if declared_card is not None and declared_card != rates:
            raise ValueError("rate_card_mismatch")
        policy = model.pricing
        if (rates.input_rate, rates.output_rate) != (
            policy.input_microusd_per_token,
            policy.output_microusd_per_token,
        ):
            raise ValueError("rate_card_mismatch")
        self._model = model
        self._ledger = ledger
        self.account = account
        self._rates = rates
        self._attempt = attempt
        self._approval = approval
        self.pricing: Pricing = policy

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        try:
            key = self._ledger.reserve(
                self.account,
                self._rates,
                self.pricing.max_input_tokens,
                self.pricing.max_output_tokens,
                attempt=self._attempt,
                approval=self._approval,
            )
            # Persist uncertainty before any await or provider I/O. Never release on
            # transport error, timeout, cancellation, or process loss.
            if self._attempt is None:
                self._ledger.mark_sent(key)
        except BudgetError as error:
            raise HarnessError(str(error)) from None
        token = _reservation.set(
            ReservedCall(key, self._model, asyncio.current_task(), self._ledger)
        )
        try:
            response = await self._model.call(system, history, tools)
        finally:
            _reservation.reset(token)
        self._ledger.settle(
            key, input_tokens=response.input_tokens, output_tokens=response.output_tokens
        )
        return response
