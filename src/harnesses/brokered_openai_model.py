"""Supervisor-side model adapter. It has no provider credential or IP transport."""

import asyncio
from pathlib import Path
from typing import Any, cast

from src.control_plane.usage_receipt import UsageReceipt, UsageScope
from src.harnesses.broker_transport import (
    MAX_BROKER_FRAME,
    SUPERVISOR_EXCHANGE_SECONDS,
    SignedExchange,
)
from src.harnesses.budgeted_model import BrokerReceiptPolicy, consume_reserved_call
from src.harnesses.contracts import HarnessError, JsonObject, ModelCall
from src.harnesses.openai_model import OpenAIModel


class BrokeredOpenAIModel:
    pricing = OpenAIModel.pricing
    rate_card = OpenAIModel.rate_card

    def __init__(self, path: Path, peer_uid: int, receipts: BrokerReceiptPolicy):
        self._path = path
        self._peer_uid = peer_uid
        self.receipts = receipts

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        reserved = consume_reserved_call(self)
        if reserved.broker_scope is None or reserved.broker_receipts != self.receipts:
            raise HarnessError("broker_receipt_scope_required")
        account, attempt, approval = reserved.broker_scope
        if account.run is None:
            raise HarnessError("broker_receipt_scope_required")
        scope = UsageScope(
            reservation=reserved.key,
            tenant=account.tenant,
            job=account.job,
            run=account.run,
            attempt=attempt.number,
            approval=approval,
            provider=self.rate_card.provider,
            model=self.rate_card.model,
            rate_version=self.rate_card.version,
            project=self.receipts.project,
        )
        try:
            async with asyncio.timeout(SUPERVISOR_EXCHANGE_SECONDS):
                reader, writer = await asyncio.open_unix_connection(
                    self._path, limit=MAX_BROKER_FRAME
                )
                try:
                    exchange = SignedExchange(self.receipts.key, self._peer_uid)
                    # The durable capability is consumed immediately before writing
                    # any request to the remote process.
                    await exchange.request(
                        reader,
                        writer,
                        scope,
                        system=system,
                        history=history,
                        tools=tools,
                        before_write=reserved.authorize_send,
                    )
                    response = await exchange.response(reader)
                    reserved.settle_receipt(
                        UsageReceipt(**cast(dict[str, Any], response.receipt)), tag=response.tag
                    )
                    if response.call is None:
                        raise HarnessError("broker_action_unavailable")
                    return response.call
                finally:
                    writer.close()
        except (
            ValueError,
            TypeError,
            OSError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            raise HarnessError("broker_response_unavailable") from None
