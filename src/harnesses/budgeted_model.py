"""Bind a model request path to operator-provisioned durable budget accounts."""

from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.harnesses.contracts import HarnessError, JsonObject, Model, ModelCall, Pricing


class BudgetedModel:
    def __init__(self, model: Model, ledger: BudgetLedger, account: Account, rates: RateCard):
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
            )
            # Persist uncertainty before any await or provider I/O. Never release on
            # transport error, timeout, cancellation, or process loss.
            self._ledger.mark_sent(key)
        except BudgetError as error:
            raise HarnessError(str(error)) from None
        response = await self._model.call(system, history, tools)
        self._ledger.settle(
            key, input_tokens=response.input_tokens, output_tokens=response.output_tokens
        )
        return response
