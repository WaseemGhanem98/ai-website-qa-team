"""One localhost Cart attempt and one restricted detector IPC endpoint."""

import asyncio
import hmac
import json
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from src.browser.tools import GatewayTools
from src.control_plane.attempts import Attempt, live_attempt
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.model_run import ModelRunApproval
from src.control_plane.models import Assertion
from src.control_plane.store import Store
from src.harnesses.agent import SYSTEM, _unique_keys, model_tools, parse_report
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import (
    AttemptResult,
    HarnessError,
    JsonObject,
    ModelCall,
    Observation,
    Report,
)
from src.harnesses.detector_ipc import (
    CART_ASSERTION,
    CART_OBJECTIVE,
    MAX_FRAME,
    MAX_TURNS,
    Endpoint,
)
from src.harnesses.openai_model import OpenAIModel


class _Request(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    job: str
    run: str
    attempt: int
    seq: int = Field(ge=1, le=2 * MAX_TURNS)
    op: Literal["model", "observe", "activate", "complete"]
    control: str | None = None


class CartAttemptBroker:
    def __init__(
        self,
        *,
        store: Store,
        ledger: BudgetLedger,
        account: Account,
        attempt: Attempt,
        controls: tuple[str, ...],
        browser: GatewayTools | None,
        model: BudgetedModel,
        seconds: float,
        approval: ModelRunApproval | None = None,
        blocked_value: str | None = None,
    ):
        if (
            account.run is None
            or account.job != attempt.job_id
            or not 0 < seconds <= 60
            or Path(store.path).resolve() != Path(ledger.path).resolve()
        ):
            raise ValueError("invalid_cart_broker")
        self.model = model
        self.max_turns = approval.policy.max_requests if approval else MAX_TURNS
        self.call_timeout = approval.policy.timeout_seconds if approval else 16
        self.store = store
        self.account = account
        self.attempt = attempt
        self.controls = controls
        self.browser = browser
        self._blocked_value = blocked_value
        self.deadline = asyncio.get_running_loop().time() + seconds
        self.history: list[JsonObject] = [{"role": "user", "content": CART_OBJECTIVE}]
        self.lock = asyncio.Lock()
        self.token = secrets.token_hex(32)
        self.seq = 0
        self.turn = 0
        self.pending: ModelCall | None = None
        self.replies: list[ModelCall] = []
        self.observations: list[Observation] = []
        self.steps: list[str] = []
        self.completed = False
        self.closed = False
        self._listening = False
        self._handlers: set[asyncio.Task[None]] = set()

    @asynccontextmanager
    async def listen(self, path: Path) -> AsyncIterator[Endpoint]:
        if self._listening:
            raise ValueError("broker_already_used")
        self._listening = True
        server = await asyncio.start_unix_server(self._handle, path=path, limit=MAX_FRAME)
        try:
            assert self.account.run is not None
            yield Endpoint(
                path, self.token, self.account.job, self.account.run, self.attempt.number
            )
        finally:
            self.closed = True
            server.close()
            for task in tuple(self._handlers):
                task.cancel()
            await asyncio.gather(*tuple(self._handlers), return_exceptions=True)
            await server.wait_closed()
            path.unlink(missing_ok=True)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        if len(self._handlers) >= 8:
            writer.close()
            return
        self._handlers.add(task)
        try:
            if self.closed:
                writer.write(b'{"error":"denied"}\n')
                await writer.drain()
                return
            async with asyncio.timeout_at(self.deadline):
                try:
                    raw = await reader.readuntil(b"\n")
                    request = _Request.model_validate(
                        json.loads(raw, object_pairs_hook=_unique_keys)
                    )
                except (
                    ValueError,
                    RecursionError,
                    asyncio.IncompleteReadError,
                    asyncio.LimitOverrunError,
                ):
                    response: JsonObject = {"error": "denied"}
                else:
                    async with self.lock:
                        response = await self._dispatch(request)
                writer.write(json.dumps(response).encode() + b"\n")
                await writer.drain()
        except (OSError, TimeoutError):
            pass
        finally:
            writer.close()
            self._handlers.discard(task)

    def _authorized(self, request: _Request) -> bool:
        if (
            self.closed
            or not hmac.compare_digest(request.token, self.token)
            or (request.job, request.run, request.attempt)
            != (self.account.job, self.account.run, self.attempt.number)
            or request.seq != self.seq + 1
        ):
            return False
        return self._live()

    def _live(self) -> bool:
        with self.store.connect() as db:
            return live_attempt(db, self.attempt, time.time())

    async def _dispatch(self, request: _Request) -> JsonObject:
        try:
            if not self._authorized(request):
                return {"error": "denied"}
            self.seq = request.seq
            if request.op == "model" and request.control is None and self.pending is None:
                return await self._model()
            if request.op == "complete" and request.control is None:
                self._report()
                self.closed = self.completed = True
                return {"result": True}
            if request.op in {"observe", "activate"}:
                return await self._browser(request)
            return {"error": "denied"}
        except TimeoutError:
            self.closed = True
            return {"error": "provider_timeout"}
        except HarnessError as error:
            self.closed = True
            code = "budget_exhausted" if str(error) == "insufficient_budget" else "denied"
            return {"error": code}
        except Exception:
            self.closed = True
            return {"error": "denied"}

    async def _model(self) -> JsonObject:
        if self.turn >= self.max_turns:
            return {"error": "denied"}
        self.turn += 1
        tools = model_tools(
            self.controls, (CART_ASSERTION,), actions_open=self.turn < self.max_turns
        )
        async with asyncio.timeout(self.call_timeout):
            reply = await self.model.call(SYSTEM, self.history, tools)
        if (
            not self._live()
            or self._contains_private_value(reply.model_dump_json())
            or self.token in reply.model_dump_json()
            or reply.input_tokens > self.model.pricing.max_input_tokens
            or reply.output_tokens > self.model.pricing.max_output_tokens
        ):
            self.closed = True
            return {"error": "denied"}
        reply = self._validated_reply(reply)
        self.pending = reply
        self.replies.append(reply)
        return {"result": reply.model_dump(mode="json")}

    def _contains_private_value(self, text: str) -> bool:
        return self._blocked_value is not None and self._blocked_value in text

    def _validated_reply(self, reply: ModelCall) -> ModelCall:
        arguments = json.loads(reply.arguments, object_pairs_hook=_unique_keys)
        if not isinstance(arguments, dict):
            raise HarnessError("invalid_reply")
        if reply.name in {"observe", "activate"} and self.turn < self.max_turns:
            control = arguments.get("control")
            if reply.name == "observe" and arguments == {}:
                return reply.model_copy(update={"arguments": "{}"})
            if (
                reply.name == "activate"
                and set(arguments) == {"control"}
                and control in self.controls
            ):
                return reply.model_copy(update={"arguments": json.dumps({"control": control})})
        elif reply.name in {"report", "report_assertion"}:
            report, assertion = parse_report(reply.name, arguments, (CART_ASSERTION,))
            if assertion is None or assertion.item == "Ceramic Mug":
                canonical = (
                    report.model_dump(mode="json")
                    if assertion is None
                    else assertion.model_dump(mode="json")
                    | {"evidence_action": report.evidence_action}
                )
                return reply.model_copy(update={"arguments": json.dumps(canonical)})
        raise HarnessError("invalid_reply")

    async def _browser(self, request: _Request) -> JsonObject:
        reply = self.pending
        if reply is None or request.op != reply.name or self.browser is None:
            return {"error": "denied"}
        arguments = json.loads(reply.arguments, object_pairs_hook=_unique_keys)
        if request.op == "observe" and arguments == {} and request.control is None:
            raw = await self.browser.observe()
            step = "Observe benchmark"
        elif (
            request.op == "activate"
            and request.control in self.controls
            and arguments == {"control": request.control}
            and request.control is not None
        ):
            raw = await self.browser.activate(request.control)
            step = f"Activate {request.control}"
        else:
            return {"error": "denied"}
        # An authorized action can outlast the lease or overlap cancellation.
        if not self._live():
            self.closed = True
            return {"error": "denied"}
        self.pending = None
        observed = Observation.model_validate(raw)
        self.observations.append(observed)
        self.steps.append(step)
        if self._contains_private_value(observed.text) or self.token in observed.text:
            raise HarnessError("invalid_observation")
        call_id = f"call_{self.turn}"
        self.history.extend(
            (
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": reply.name, "arguments": reply.arguments},
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": json.dumps(
                        {
                            "action_id": len(self.observations),
                            "untrusted_observation": observed.text,
                            "has_evidence": observed.evidence_ref is not None,
                        }
                    ),
                },
            )
        )
        return {"result": observed.model_dump(mode="json")}

    def _report(self) -> tuple[Report, Assertion | None, Observation]:
        reply = self.pending
        if reply is None or reply.name not in {"report", "report_assertion"}:
            raise HarnessError("invalid_report")
        report, assertion = parse_report(
            reply.name,
            json.loads(reply.arguments, object_pairs_hook=_unique_keys),
            (CART_ASSERTION,),
        )
        index = report.evidence_action
        if index > len(self.observations) or not any(
            step.startswith("Activate ") for step in self.steps[:index]
        ):
            raise HarnessError("invalid_report")
        observation = self.observations[index - 1]
        if observation.evidence_ref is None:
            raise HarnessError("invalid_report")
        return report, assertion, observation

    def attempt_result(self, trace: Path) -> AttemptResult:
        if not self.completed:
            raise HarnessError("worker_result_missing")
        report, assertion, observation = self._report()
        assert observation.evidence_ref is not None
        index = report.evidence_action
        inputs = sum(reply.input_tokens for reply in self.replies)
        outputs = sum(reply.output_tokens for reply in self.replies)
        # Order receipt creation against cancellation and ownership changes in Store.
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not live_attempt(db, self.attempt, time.time()):
                raise HarnessError("worker_result_stale")
            with trace.open("x") as receipt:
                receipt.write(
                    json.dumps(
                        {
                            "event": "broker_completed",
                            "turns": self.turn,
                            "input_tokens": inputs,
                            "output_tokens": outputs,
                        }
                    )
                    + "\n"
                )
        return AttemptResult(
            outcome=report.outcome,
            expected=CART_OBJECTIVE,
            observed=observation.text,
            action_ids=tuple(range(1, index + 1)),
            steps=tuple(self.steps[:index]),
            evidence_ref=observation.evidence_ref,
            trace_ref=str(trace),
            cost_microusd=self.model.pricing.charge(inputs, outputs),
            input_tokens=inputs,
            output_tokens=outputs,
            assertion=assertion,
        )


class MockAttemptBroker(CartAttemptBroker):
    def __init__(
        self,
        *,
        store: Store,
        ledger: BudgetLedger,
        account: Account,
        attempt: Attempt,
        controls: tuple[str, ...],
        browser: GatewayTools | None,
        transport: httpx.MockTransport,
        credential: str,
        seconds: float,
        approval: ModelRunApproval | None = None,
    ):
        if not isinstance(transport, httpx.MockTransport) or not credential:
            raise ValueError("invalid_mock_broker")
        adapter = OpenAIModel(transport=transport, mock_credential=credential)
        super().__init__(
            store=store,
            ledger=ledger,
            account=account,
            attempt=attempt,
            controls=controls,
            browser=browser,
            seconds=seconds,
            approval=approval,
            model=BudgetedModel(
                adapter, ledger, account, adapter.rate_card, attempt=attempt, approval=approval
            ),
            blocked_value=credential,
        )
