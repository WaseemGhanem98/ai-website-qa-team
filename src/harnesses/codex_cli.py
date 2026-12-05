"""Production harness: the real Codex CLI on one Cart attempt (issue #5).

Codex runs its own agent loop inside a per-attempt bubblewrap sandbox with no network route and
no credential. Everything it can do leaves the sandbox through two Unix sockets the supervisor
owns:

* The broker socket receives Codex's Responses requests through an attempt-local ingress. The
  broker checks the attempt token, keeps only the gateway tools, caps output, reserves a ledger
  hold, sends the request with the operator's key and settles the hold from the completed
  response's usage. A response that ends any other way keeps its full hold.
* The gateway socket is Codex's only MCP server. Its tools are the team harness's own
  (`observe`, `activate`, `report`, `report_assertion`). Each call is handed to AgentHarness,
  which validates it, runs it through the scoped browser gateway and records the trace, exactly
  as it does for the team-built model. Codex proposes; the supervisor decides.

Codex's JSONL events are checked against an allowlist. A shell, file, web or unknown event
stops the attempt with a fixed code from PRODUCTION_HARNESS_ISOLATION.md.
"""

import asyncio
import hmac
import json
import os
import secrets
import signal
import stat
import sys
import sysconfig
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Any

import httpx

from src.control_plane.attempts import Attempt
from src.control_plane.budget import Account, BudgetError, BudgetLedger, RateCard
from src.control_plane.isolated_team import detector_python
from src.control_plane.worker_diagnostic import Diagnostic, WorkerFailure
from src.harnesses.agent import SYSTEM, _unique_keys, model_tools
from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Pricing
from src.harnesses.openai_model import _MODEL, OpenAIModel

MODEL = _MODEL
RATE_CARD: RateCard = OpenAIModel.rate_card
CODEX_VERSION = "0.153.0"
UPSTREAM = "https://api.openai.com/v1/responses"
SERVER = "qa"
NAMESPACE = f"mcp__{SERVER}"
MAX_OUTPUT_TOKENS = 2_048
FRAMING_TOKENS = 2_000  # Per-message and tool framing beyond the JSON bytes (as in ADR-012).
MAX_REQUEST_BYTES = 262_144
MAX_STREAM_BYTES = 1_048_576
MAX_EVENT_LINE = 262_144
MAX_GATEWAY_LINE = 65_536
PROVIDER_SECONDS = 45.0
_LAUNCHER = Path(__file__).resolve().with_name("_codex_sandbox.py")
_CATALOG_BASE = "gpt-5.4-mini"

# Codex event items the supervisor accepts, and the code each refused kind stops with.
_ALLOWED_ITEMS = {"mcp_tool_call", "agent_message", "reasoning"}
_VIOLATIONS = {
    "command_execution": "cli_shell_denied",
    "file_change": "cli_filesystem_denied",
    "web_search": "cli_network_denied",
}
_EVENTS = {"thread.started", "turn.started", "turn.completed", "item.started", "item.updated"}


@dataclass(frozen=True)
class CodexBinary:
    """The pinned Codex executable. Only a regular, non-symlinked file is accepted."""

    path: Path

    def __post_init__(self) -> None:
        try:
            info = os.lstat(self.path)
        except OSError:
            raise ValueError("codex_binary_missing") from None
        if not stat.S_ISREG(info.st_mode) or not info.st_mode & stat.S_IXUSR:
            raise ValueError("codex_binary_invalid")


@dataclass(frozen=True)
class Upstream:
    """Where the broker sends requests. Tests inject a transport; live runs use the real one."""

    key: str = field(repr=False)
    url: str = UPSTREAM
    transport: httpx.AsyncBaseTransport | None = None


def gateway_tools(
    controls: tuple[str, ...], assertion_properties: tuple[str, ...]
) -> list[JsonObject]:
    """The team harness's own tools, as MCP tool descriptions."""
    return [
        {
            "name": function["name"],
            "description": function["description"],
            "inputSchema": function["parameters"],
        }
        for tool in model_tools(controls, assertion_properties, actions_open=True)
        for function in [tool["function"]]
        if isinstance(function, dict)
    ]


def codex_config() -> str:
    """CODEX_HOME/config.toml: pinned model, broker provider, one approved MCP server."""
    return f"""model = "{MODEL}"
model_provider = "qa_broker"
model_catalog_json = "/tmp/codex-home/catalog.json"
model_reasoning_effort = "low"
approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"

[features]
shell_tool = false
shell_snapshot = false
unified_exec = false
view_image = false
multi_agent = false
apps = false
plugins = false
remote_plugin = false
plugin_sharing = false
browser_use = false
computer_use = false
in_app_browser = false
image_generation = false
hooks = false
goals = false
memories = false
tool_suggest = false
skill_search = false
skill_mcp_dependency_install = false
sleep_tool = false
workspace_dependencies = false
code_mode_host = false
guardian_approval = false
remote_compaction_v2 = false
enable_request_compression = false
tool_call_mcp_elicitation = false
auth_elicitation = false
fast_mode = false
personality = false

[model_providers.qa_broker]
name = "Attempt-local QA broker"
base_url = "http://127.0.0.1:17771/v1"
env_key = "QA_ATTEMPT_BEARER"
requires_openai_auth = false
wire_api = "responses"
supports_websockets = false
request_max_retries = 0
stream_max_retries = 0

[mcp_servers.{SERVER}]
command = "/runtime/bin/python{sys.version_info.major}.{sys.version_info.minor}"
args = ["-I", "-S", "/app/codex_sandbox.py", "bridge"]
default_tools_approval_mode = "approve"
enabled_tools = ["observe", "activate", "report", "report_assertion"]
startup_timeout_sec = 10
tool_timeout_sec = 60
"""


def codex_catalog(bundled: JsonObject) -> JsonObject:
    """One catalog entry for the pinned model, from Codex's own entry for its family.

    Without `supports_search_tool: false`, Codex 0.153.0 hides MCP tools behind a client-side
    tool search. Without `apply_patch_tool_type: null` it offers a file-editing tool.
    """
    models = bundled.get("models")
    if not isinstance(models, list):
        raise ValueError("codex_catalog_invalid")
    base = next((m for m in models if isinstance(m, dict) and m.get("slug") == _CATALOG_BASE), None)
    if base is None:
        raise ValueError("codex_catalog_invalid")
    entry = dict(base)
    entry.update(
        slug=MODEL,
        supports_search_tool=False,
        apply_patch_tool_type=None,
        supports_parallel_tool_calls=False,
        include_skills_usage_instructions=False,
        include_apps_usage_instructions=False,
        include_plugin_usage_instructions=False,
    )
    return {"models": [entry]}


def codex_prompt(objective: str) -> str:
    return (
        f"{SYSTEM}\n\nTask: {objective}\n\n"
        f"Use only the tools of the `{SERVER}` MCP server. Activate controls by name, cite the "
        "action_id of the observation that supports your report, and finish by calling "
        "`report` or `report_assertion` exactly once."
    )


def sandbox_command(
    *, run_dir: Path, launcher: Path, binary: CodexBinary, scratch_bytes: int = 67_108_864
) -> list[str]:
    """A fresh namespace per attempt: loopback only, read-only runtime, private scratch."""
    base = Path(sys.base_prefix)
    multiarch = f"/usr/lib/{sysconfig.get_config_var('MULTIARCH')}"
    return [
        "/usr/bin/prlimit",
        "--core=0:0",
        "--nofile=256:256",
        "--",
        "/usr/bin/bwrap",
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--assert-userns-disabled",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        str(scratch_bytes),
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        str(base),
        "/runtime",
        "--ro-bind",
        multiarch,
        multiarch,
        "--ro-bind-try",
        "/usr/lib64",
        "/usr/lib64",
        "--ro-bind-try",
        "/usr/lib/ld-linux-aarch64.so.1",
        "/usr/lib/ld-linux-aarch64.so.1",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        str(binary.path),
        "/codex/codex",
        "--ro-bind",
        str(launcher),
        "/app/codex_sandbox.py",
        "--ro-bind",
        str(run_dir),
        "/run/qa",
        "--chdir",
        "/tmp",
        detector_python(),
        "-I",
        "-S",
        "/app/codex_sandbox.py",
        "run",
    ]


# --------------------------------------------------------------------------- broker


@dataclass
class BrokerPolicy:
    ledger: BudgetLedger
    account: Account
    attempt: Attempt | None
    tools: frozenset[str]
    max_requests: int = 12


class ResponsesBroker:
    """The only path from Codex to the provider. It owns the key and every ledger hold."""

    def __init__(self, upstream: Upstream, policy: BrokerPolicy, token: str):
        self._upstream = upstream
        self._policy = policy
        self._token = token
        self._lock = asyncio.Lock()
        self.closed = False
        self.requests = 0
        self.failure: Diagnostic | None = None
        self.violation: str | None = None
        self._input = 0
        self._output = 0
        self.holds: list[str] = []
        self._tasks: set[asyncio.Task[object]] = set()

    def take_usage(self) -> tuple[int, int]:
        usage = (self._input, self._output)
        self._input = self._output = 0
        return usage

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        current = asyncio.current_task()
        if current is not None:
            self._tasks.add(current)
        try:
            async with self._lock:
                await self._handle(reader, writer)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        except asyncio.CancelledError:
            pass  # abort(): the attempt ended. An in-flight request keeps its uncertain hold.
        finally:
            if current is not None:
                self._tasks.discard(current)
            writer.close()
            with suppress(OSError, asyncio.CancelledError):
                await writer.wait_closed()

    async def abort(self) -> None:
        """Refuse new requests and stop any request still waiting on the provider."""
        self.closed = True
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        if len(head) > 16_384:
            return await _reply(writer, 431, "request_header_too_large")
        request_line, *header_lines = head.decode("latin-1").split("\r\n")
        headers = {
            name.strip().lower(): value.strip()
            for name, _, value in (line.partition(":") for line in header_lines if line)
        }
        length = int(headers.get("content-length", "-1"))
        if request_line != "POST /v1/responses HTTP/1.1" or not 0 < length <= MAX_REQUEST_BYTES:
            return await _reply(writer, 400, "request_refused")
        body = await reader.readexactly(length)
        if not hmac.compare_digest(headers.get("authorization", ""), f"Bearer {self._token}"):
            return await _reply(writer, 401, "attempt_token_invalid")
        if self.closed:
            return await _reply(writer, 403, "attempt_finished")
        if self.requests >= self._policy.max_requests:
            self.failure = self.failure or Diagnostic.COST_BUDGET_EXHAUSTED
            return await _reply(writer, 403, "request_limit_reached")
        try:
            payload = self.rewrite(json.loads(body, object_pairs_hook=_unique_keys))
        except (ValueError, RecursionError) as error:
            self._deny(str(error) if str(error).startswith("cli_") else "cli_protocol_denied")
            return await _reply(writer, 400, "request_refused")
        data = json.dumps(payload, separators=(",", ":")).encode()
        try:
            key = self._policy.ledger.reserve(
                self._policy.account,
                RATE_CARD,
                len(data) + FRAMING_TOKENS,
                MAX_OUTPUT_TOKENS,
                attempt=self._policy.attempt,
            )
        except BudgetError:
            self.failure = self.failure or Diagnostic.COST_BUDGET_EXHAUSTED
            return await _reply(writer, 402, "budget_exhausted")
        except Exception:
            self.failure = Diagnostic.BROKER_BUDGET_FAILED
            self.closed = True
            return await _reply(writer, 500, self.failure.value)
        if self._policy.attempt is None:
            self._policy.ledger.mark_sent(key)
        self.requests += 1
        self.holds.append(key)
        await self._forward(key, data, writer)

    def rewrite(self, payload: object) -> JsonObject:
        """Keep Codex's prompt; replace everything that grants a capability or spends."""
        if not isinstance(payload, dict):
            raise ValueError("cli_protocol_denied")
        if payload.get("model") != MODEL or payload.get("stream") is not True:
            raise ValueError("cli_protocol_denied")
        tools = payload.get("tools")
        if not isinstance(tools, list):
            raise ValueError("cli_protocol_denied")
        gateway = [
            tool
            for tool in tools
            if isinstance(tool, dict)
            and tool.get("type") == "namespace"
            and tool.get("name") == NAMESPACE
        ]
        if len(gateway) != 1:
            raise ValueError("cli_tool_denied")
        offered = gateway[0].get("tools")
        names = (
            {tool.get("name") for tool in offered if isinstance(tool, dict)}
            if isinstance(offered, list)
            else set()
        )
        if not names or not names <= self._policy.tools:
            raise ValueError("cli_tool_denied")
        rewritten = {
            key: value
            for key, value in payload.items()
            if key in {"instructions", "input", "include", "prompt_cache_key", "text"}
        }
        rewritten.update(
            model=MODEL,
            tools=gateway,
            tool_choice="auto",
            parallel_tool_calls=False,
            reasoning={"effort": "low"},
            max_output_tokens=MAX_OUTPUT_TOKENS,
            service_tier="default",
            store=False,
            stream=True,
        )
        return rewritten

    async def _forward(self, key: str, data: bytes, writer: asyncio.StreamWriter) -> None:
        headers = {
            "authorization": f"Bearer {self._upstream.key}",
            "content-type": "application/json",
            "accept": "text/event-stream",
            "accept-encoding": "identity",
        }
        completed = False
        try:
            async with httpx.AsyncClient(
                transport=self._upstream.transport, timeout=PROVIDER_SECONDS, follow_redirects=False
            ) as client:
                async with client.stream(
                    "POST", self._upstream.url, content=data, headers=headers
                ) as response:
                    if response.status_code != 200:
                        self.failure = self.failure or _http_failure(response.status_code)
                        return await _reply(writer, 502, self.failure.value)
                    writer.write(
                        b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\n"
                        b"transfer-encoding: chunked\r\nconnection: close\r\n\r\n"
                    )
                    events = _SseParser()
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_STREAM_BYTES:
                            self.failure = self.failure or Diagnostic.PROVIDER_RESPONSE_TOO_LARGE
                            return
                        for block, event in events.feed(chunk):
                            if event is not None:
                                self._check_item(event)
                                if self._completed(key, event):
                                    completed = True
                            # Each event is checked before Codex sees it. After a violation
                            # nothing more is delivered, but the stream is still read to the
                            # end so the request's usage can settle.
                            if self.violation is None:
                                frame = block + b"\n\n"
                                writer.write(b"%x\r\n%s\r\n" % (len(frame), frame))
                        if self.violation is None:
                            await writer.drain()
                    if self.violation is None:
                        writer.write(b"0\r\n\r\n")
                        await writer.drain()
        except httpx.TimeoutException:
            self.failure = self.failure or Diagnostic.PROVIDER_TIMEOUT
        except httpx.HTTPError:
            self.failure = self.failure or Diagnostic.PROVIDER_REQUEST_FAILED
        finally:
            if not completed and self.failure is None:
                self.failure = Diagnostic.PROVIDER_RESPONSE_INVALID

    def _deny(self, code: str) -> None:
        self.violation = self.violation or code
        self.closed = True

    def _allowed_item(self, item: object) -> bool:
        if not isinstance(item, dict):
            return False
        kind = item.get("type")
        if kind == "function_call":
            return item.get("namespace") == NAMESPACE and item.get("name") in self._policy.tools
        return kind in {"message", "reasoning"}

    def _check_item(self, event: JsonObject) -> None:
        if event.get("type") in {"response.output_item.added", "response.output_item.done"}:
            if not self._allowed_item(event.get("item")):
                self._deny("cli_tool_denied")

    def _completed(self, key: str, event: JsonObject) -> bool:
        """Settle from `response.completed`. Anything else leaves the hold uncertain."""
        kind = event.get("type")
        if kind in {"response.failed", "response.incomplete", "error"}:
            self.failure = self.failure or Diagnostic.PROVIDER_RESPONSE_INVALID
            return False
        if kind != "response.completed":
            return False
        response = event.get("response")
        try:
            assert isinstance(response, dict)
            usage = response["usage"]
            if response["model"] != MODEL or response["status"] != "completed":
                raise ValueError
            input_tokens, output_tokens = usage["input_tokens"], usage["output_tokens"]
            if type(input_tokens) is not int or type(output_tokens) is not int:
                raise ValueError
            if not all(self._allowed_item(item) for item in response["output"]):
                self._deny("cli_tool_denied")
        except (AssertionError, KeyError, TypeError, ValueError):
            self.failure = self.failure or Diagnostic.PROVIDER_RESPONSE_INVALID
            return False
        try:
            self._policy.ledger.settle(key, input_tokens=input_tokens, output_tokens=output_tokens)
        except BudgetError:
            self.failure = self.failure or Diagnostic.PROVIDER_RESPONSE_INVALID
            return False
        self._input += input_tokens
        self._output += output_tokens
        return True


class _SseParser:
    """Splits a server-sent event stream into whole events. Unparseable data yields None."""

    def __init__(self) -> None:
        self._buffer = b""

    def feed(self, chunk: bytes) -> list[tuple[bytes, JsonObject | None]]:
        self._buffer += chunk.replace(b"\r\n", b"\n")
        events: list[tuple[bytes, JsonObject | None]] = []
        while (end := self._buffer.find(b"\n\n")) >= 0:
            block, self._buffer = self._buffer[:end], self._buffer[end + 2 :]
            data = b"\n".join(
                line[5:].lstrip() for line in block.split(b"\n") if line.startswith(b"data:")
            )
            parsed: object = None
            if data and data != b"[DONE]":
                try:
                    parsed = json.loads(data, object_pairs_hook=_unique_keys)
                except (ValueError, RecursionError):
                    parsed = None
            events.append((block, parsed if isinstance(parsed, dict) else None))
        return events


def _http_failure(status: int) -> Diagnostic:
    return {
        400: Diagnostic.PROVIDER_REQUEST_REJECTED,
        401: Diagnostic.PROVIDER_AUTHENTICATION,
        403: Diagnostic.PROVIDER_PERMISSION,
        404: Diagnostic.PROVIDER_MODEL,
        422: Diagnostic.PROVIDER_REQUEST_REJECTED,
        429: Diagnostic.PROVIDER_LIMIT,
    }.get(
        status,
        Diagnostic.PROVIDER_UNAVAILABLE if status >= 500 else Diagnostic.PROVIDER_REQUEST_FAILED,
    )


async def _reply(writer: asyncio.StreamWriter, status: int, code: str) -> None:
    body = json.dumps({"error": {"code": code, "message": code}}).encode()
    writer.write(
        b"HTTP/1.1 %d Refused\r\ncontent-type: application/json\r\ncontent-length: %d\r\n"
        b"connection: close\r\n\r\n%s" % (status, len(body), body)
    )
    await writer.drain()


# --------------------------------------------------------------------------- gateway


@dataclass
class _Call:
    name: str
    arguments: JsonObject
    reply: asyncio.Future[str]


class ToolGateway:
    """Codex's single MCP server. Calls are queued for the harness; nothing runs here."""

    def __init__(self, tools: list[JsonObject]):
        self.tools = tools
        self.names = frozenset(str(tool["name"]) for tool in tools)
        self.calls: asyncio.Queue[_Call] = asyncio.Queue()
        self.connections = 0
        self.violation: str | None = None

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        if self.connections > 1:
            self.violation = self.violation or "cli_tool_denied"
            writer.close()
            return
        try:
            while line := await reader.readline():
                if len(line) > MAX_GATEWAY_LINE:
                    self.violation = self.violation or "cli_protocol_denied"
                    break
                message = json.loads(line, object_pairs_hook=_unique_keys)
                response = await self._dispatch(message)
                if response is not None:
                    writer.write(json.dumps(response).encode() + b"\n")
                    await writer.drain()
        except (OSError, ValueError, RecursionError, asyncio.LimitOverrunError):
            self.violation = self.violation or "cli_protocol_denied"
        finally:
            writer.close()

    async def _dispatch(self, message: object) -> JsonObject | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise ValueError("cli_protocol_denied")
        if "id" not in message:
            return None  # notifications, such as notifications/initialized
        ident, method = message["id"], message.get("method")
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        assert isinstance(params, dict)
        if method == "initialize":
            version = params.get("protocolVersion")
            result: JsonObject = {
                "protocolVersion": version if isinstance(version, str) else "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER, "version": "1"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self.tools}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments", {})
            if name not in self.names or not isinstance(arguments, dict):
                self.violation = self.violation or "cli_tool_denied"
                return _rpc_error(ident, "tool_denied")
            call = _Call(str(name), arguments, asyncio.get_running_loop().create_future())
            await self.calls.put(call)
            try:
                text = await call.reply
            except HarnessError as error:
                return {
                    "jsonrpc": "2.0",
                    "id": ident,
                    "result": {"content": [{"type": "text", "text": str(error)}], "isError": True},
                }
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        else:
            return _rpc_error(ident, "method_not_offered")
        return {"jsonrpc": "2.0", "id": ident, "result": result}


def _rpc_error(ident: object, code: str) -> JsonObject:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": code}}


# --------------------------------------------------------------------------- events


class EventMonitor:
    """Codex's JSONL stream, checked against the allowlist. Nothing here is trusted output."""

    def __init__(self, tools: frozenset[str]):
        self.tools = tools
        self.violation: str | None = None
        self.turn_completed = False
        self.session_id: str | None = None

    def check(self, line: bytes) -> None:
        try:
            event = json.loads(line, object_pairs_hook=_unique_keys)
            kind = event["type"]
        except (ValueError, RecursionError, KeyError, TypeError):
            self._deny("cli_protocol_denied")
            return
        if kind == "thread.started":
            thread = event.get("thread_id")
            self.session_id = thread if isinstance(thread, str) and len(thread) <= 64 else None
        if kind == "turn.completed":
            self.turn_completed = True
        if kind in _EVENTS - {"item.started", "item.updated"}:
            return
        if kind in {"item.started", "item.updated", "item.completed"}:
            item = event.get("item")
            item_type = item.get("type") if isinstance(item, dict) else None
            if item_type in _VIOLATIONS:
                self._deny(_VIOLATIONS[item_type])
            elif item_type not in _ALLOWED_ITEMS:
                self._deny("cli_protocol_denied")
            elif item_type == "mcp_tool_call" and (
                not isinstance(item, dict)
                or item.get("server") != SERVER
                or item.get("tool") not in self.tools
            ):
                self._deny("cli_tool_denied")
            return
        self._deny("cli_protocol_denied")  # turn.failed, error and anything unknown

    def _deny(self, code: str) -> None:
        self.violation = self.violation or code


# --------------------------------------------------------------------------- session


class CodexSession:
    """The harness's Model. Each call returns Codex's next tool call through the gateway."""

    # Spend is held and settled per provider request by the broker, not per harness turn.
    pricing = Pricing(
        max_input_tokens=10_000_000,
        max_output_tokens=10_000_000,
        input_microusd_per_token=0,
        output_microusd_per_token=0,
    )

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        broker: ResponsesBroker,
        gateway: ToolGateway,
        monitor: EventMonitor,
        authorize: Callable[[], None],
    ):
        self.process = process
        self.broker = broker
        self.gateway = gateway
        self.monitor = monitor
        self.authorize = authorize
        self.pending: _Call | None = None
        self.finished = False
        self._events = asyncio.create_task(self._read_events())

    async def _read_events(self) -> None:
        assert self.process.stdout is not None
        while True:
            try:
                line = await self.process.stdout.readuntil(b"\n")
            except asyncio.IncompleteReadError as error:
                if error.partial:
                    self.monitor.check(error.partial)
                return
            except asyncio.LimitOverrunError:
                self.monitor.check(b"")
                return
            self.monitor.check(line)

    def _check(self) -> None:
        # The broker and gateway see the cause; Codex's own error event is usually its echo.
        for code in (self.broker.violation, self.gateway.violation):
            if code:
                raise HarnessError(code)
        if self.broker.failure is not None:
            raise WorkerFailure(self.broker.failure)
        if self.monitor.violation:
            raise HarnessError(self.monitor.violation)

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        self.authorize()
        if self.pending is not None:
            last = history[-1] if history else {}
            content = last.get("content") if last.get("role") == "tool" else None
            if not isinstance(content, str):
                raise HarnessError("cli_protocol_denied")
            self.pending.reply.set_result(content)
            self.pending = None
        while True:
            self._check()
            next_call = asyncio.ensure_future(self.gateway.calls.get())
            done, _ = await asyncio.wait(
                {next_call, self._events}, timeout=0.5, return_when=asyncio.FIRST_COMPLETED
            )
            if next_call in done:
                break
            next_call.cancel()
            if self._events.done():
                self._check()
                raise HarnessError("cli_ended_without_report")
        self.authorize()
        self.pending = next_call.result()
        input_tokens, output_tokens = self.broker.take_usage()
        return ModelCall(
            name=self.pending.name,
            arguments=json.dumps(self.pending.arguments),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def finish(self, seconds: float = 10.0) -> None:
        """After the harness accepts a report: answer it, close the broker, let Codex exit."""
        self.broker.closed = True
        if self.pending is not None:
            self.pending.reply.set_result("Report recorded. The task is complete. End your turn.")
            self.pending = None
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._events
                await self.process.wait()
        self.finished = self.process.returncode is not None


# --------------------------------------------------------------------------- launch


@dataclass(frozen=True)
class LaunchPlan:
    binary: CodexBinary
    catalog: JsonObject
    prompt: str
    tools: list[JsonObject]


async def _teardown(
    session: "CodexSession | None",
    process: asyncio.subprocess.Process | None,
    broker: ResponsesBroker,
) -> None:
    await broker.abort()
    if session is not None and not session._events.done():
        session._events.cancel()
        with suppress(asyncio.CancelledError):
            await session._events
    if process is not None:
        await _stop(process)


async def _stop(process: asyncio.subprocess.Process) -> None:
    assert process.stdout is not None
    if process.returncode is None:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    async with asyncio.timeout(5):
        while await process.stdout.read(65_536):
            pass
        await process.wait()


@asynccontextmanager
async def launch_codex(
    plan: LaunchPlan,
    upstream: Upstream,
    policy: BrokerPolicy,
    authorize: Callable[[], None],
) -> AsyncIterator[CodexSession]:
    token = secrets.token_urlsafe(32)
    broker = ResponsesBroker(upstream, policy, token)
    gateway = ToolGateway(plan.tools)
    monitor = EventMonitor(gateway.names)
    with TemporaryDirectory(prefix="qa-codex-") as directory:
        root = Path(directory)
        run_dir = root / "run"
        run_dir.mkdir(mode=0o700)
        (run_dir / "config.toml").write_text(codex_config(), encoding="utf-8")
        (run_dir / "catalog.json").write_text(json.dumps(plan.catalog), encoding="utf-8")
        (run_dir / "prompt.txt").write_text(plan.prompt, encoding="utf-8")
        (run_dir / "token").write_text(token, encoding="ascii")
        launcher = root / "codex_sandbox.py"
        copyfile(_LAUNCHER, launcher)
        servers = [
            await asyncio.start_unix_server(broker.handle, path=str(run_dir / "broker.sock")),
            await asyncio.start_unix_server(
                gateway.handle, path=str(run_dir / "gateway.sock"), limit=MAX_GATEWAY_LINE + 1
            ),
        ]
        process: asyncio.subprocess.Process | None = None
        session: CodexSession | None = None
        try:
            try:
                process = await asyncio.create_subprocess_exec(
                    *sandbox_command(run_dir=run_dir, launcher=launcher, binary=plan.binary),
                    env={"PATH": "/usr/bin:/bin", "LANG": "C"},
                    start_new_session=True,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    limit=MAX_EVENT_LINE,
                )
            except OSError:
                raise HarnessError("codex_launch_failed") from None
            session = CodexSession(process, broker, gateway, monitor, authorize)
            yield session
        finally:
            if session is not None and session.pending is not None:
                with suppress(asyncio.InvalidStateError):
                    session.pending.reply.set_exception(HarnessError("attempt_stopped"))
            broker.closed = True
            for server in servers:
                server.close()
            # Teardown must finish even if this task is being cancelled: stop the event reader,
            # kill the sandbox's process group, then read its stdout to EOF to confirm that no
            # process inside still holds it.
            cleanup = asyncio.create_task(_teardown(session, process, broker))
            try:
                while not cleanup.done():
                    with suppress(asyncio.CancelledError):
                        await asyncio.shield(cleanup)
                cleanup.result()
            except (OSError, TimeoutError):
                raise HarnessError("codex_cleanup_unconfirmed") from None
            for server in servers:
                with suppress(Exception):
                    await server.wait_closed()


def bundled_catalog(binary: CodexBinary) -> JsonObject:
    """Codex's own model catalog, read from the binary's embedded JSON."""
    data = binary.path.read_bytes()
    start = data.find(b'{\n  "models": [')
    if start < 0:
        raise ValueError("codex_catalog_invalid")
    parsed: Any
    parsed, _ = json.JSONDecoder().raw_decode(data[start:].decode("utf-8", "replace"))
    if not isinstance(parsed, dict):
        raise ValueError("codex_catalog_invalid")
    return parsed
