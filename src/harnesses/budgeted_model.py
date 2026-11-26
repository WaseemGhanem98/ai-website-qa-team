"""Bind a model request path to operator-provisioned durable budget accounts."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING

from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.harnesses.contracts import HarnessError, JsonObject, Model, ModelCall, Pricing

if TYPE_CHECKING:
    from src.control_plane.model_run import ModelRunApproval

_reservation: ContextVar[tuple[object, asyncio.Task[object] | None] | None] = ContextVar(
    "durable_model_reservation",
    default=None,
)


def consume_reserved_call(model: object) -> None:
    authorization = _reservation.get()
    if (
        authorization is None
        or authorization[0] is not model
        or authorization[1] is not asyncio.current_task()
    ):
        raise HarnessError("durable_budget_required")
    _reservation.set(None)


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
        token = _reservation.set((self._model, asyncio.current_task()))
        try:
            response = await self._model.call(system, history, tools)
        finally:
            _reservation.reset(token)
        self._ledger.settle(
            key, input_tokens=response.input_tokens, output_tokens=response.output_tokens
        )
        return response
