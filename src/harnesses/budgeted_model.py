"""Bind a model request path to operator-provisioned durable budget accounts."""

from __future__ import annotations

import asyncio
import hashlib
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.policy_db import identifier
from src.harnesses.contracts import HarnessError, JsonObject, Model, ModelCall, Pricing

if TYPE_CHECKING:
    from src.control_plane.model_run import ModelRunApproval
    from src.control_plane.usage_receipt import UsageReceipt


@dataclass(frozen=True)
class BrokerReceiptPolicy:
    project: str
    key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        identifier(self.project)
        if len(self.key) < 32:
            raise ValueError("receipt_key_too_short")


@dataclass
class ReservedCall:
    key: str
    model: object
    task: asyncio.Task[object] | None
    ledger: BudgetLedger
    broker_receipts: BrokerReceiptPolicy | None = None
    broker_scope: tuple[Account, Attempt, str] | None = None
    _receipt_counts: tuple[int, int] | None = field(init=False, default=None)
    _consumed: bool = field(init=False, default=False)

    def authorize_send(self) -> None:
        if (
            self.broker_scope is None
            or self.task is not asyncio.current_task()
            or _reservation.get() is not self
            or not self._consumed
        ):
            raise HarnessError("broker_send_not_authorized")
        try:
            self.ledger.authorize_broker_send(self.key, *self.broker_scope)
        except BudgetError as error:
            raise HarnessError(str(error)) from None

    def settle_receipt(self, receipt: UsageReceipt, *, tag: str) -> None:
        if (
            self.broker_receipts is None
            or self.task is not asyncio.current_task()
            or _reservation.get() is not self
            or not self._consumed
            or self._receipt_counts is not None
        ):
            raise HarnessError("broker_receipt_not_authorized")
        try:
            self.ledger.settle_broker_receipt(
                self.key,
                receipt,
                tag=tag,
                key=self.broker_receipts.key,
                project=self.broker_receipts.project,
            )
        except BudgetError as error:
            raise HarnessError(str(error)) from None
        self._receipt_counts = (receipt.input_tokens, receipt.output_tokens)

    def accepts_usage(self, response: ModelCall) -> bool:
        return self._receipt_counts == (response.input_tokens, response.output_tokens)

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
        or authorization._consumed
    ):
        raise HarnessError("durable_budget_required")
    authorization._consumed = True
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
        broker_receipts: BrokerReceiptPolicy | None = None,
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
        if broker_receipts is not None and (attempt is None or approval is None):
            raise ValueError("broker_receipt_approval_required")
        self._model = model
        self._ledger = ledger
        self.account = account
        self._rates = rates
        self._attempt = attempt
        self._approval = approval
        self._broker_receipts = broker_receipts
        self.pricing: Pricing = policy

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        # A model may refuse a request before anything is reserved, for example one that
        # could exceed the reservation. Nothing is sent then, so nothing should be held.
        check_request = getattr(self._model, "check_request", None)
        if check_request is not None:
            check_request(system, history, tools)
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
        scope = None
        if self._broker_receipts is not None:
            assert self._attempt is not None and self._approval is not None
            scope = (self.account, self._attempt, self._approval.key)
        reservation = ReservedCall(
            key, self._model, asyncio.current_task(), self._ledger, self._broker_receipts, scope
        )
        token = _reservation.set(reservation)
        try:
            response = await self._model.call(system, history, tools)
        finally:
            _reservation.reset(token)
        if self._broker_receipts is None:
            self._ledger.settle(
                key, input_tokens=response.input_tokens, output_tokens=response.output_tokens
            )
        elif not reservation.accepts_usage(response):
            raise HarnessError("authenticated_broker_usage_required")
        return response
