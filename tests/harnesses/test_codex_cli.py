"""Codex CLI harness policy: broker, gateway and event checks. No binary, no network."""

import asyncio
import json
import sqlite3
import tomllib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.worker_diagnostic import WorkerFailure
from src.harnesses import codex_cli as codex
from src.harnesses.detector_ipc import CART_ASSERTION
from src.harnesses.fake_codex_transport import CART_STEPS

TOKEN = "attempt-token-for-tests"
KEY = "sk-test-not-a-real-key-000000"
TOOLS = codex.gateway_tools(CART_STEPS, (CART_ASSERTION,))
NAMES = frozenset(str(tool["name"]) for tool in TOOLS)


def codex_request(**overrides):
    """The shape Codex 0.153.0 sends, as captured against a fake provider on 2026-12-04."""
    namespace = {
        "type": "namespace",
        "name": codex.NAMESPACE,
        "description": "Tools in the mcp__qa namespace.",
        "tools": [
            {"type": "function", "name": tool["name"], "parameters": tool["inputSchema"]}
            for tool in TOOLS
        ],
    }
    body = {
        "model": codex.MODEL,
        "instructions": "You are Codex.",
        "input": [
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "go"}]}
        ],
        "tools": [
            {"type": "function", "name": "list_mcp_resources", "parameters": {}},
            {"type": "function", "name": "request_user_input", "parameters": {}},
            {"type": "custom", "name": "apply_patch"},
            namespace,
        ],
        "tool_choice": "auto",
        "parallel_tool_calls": True,
        "reasoning": {"effort": "low"},
        "store": False,
        "stream": True,
        "include": ["reasoning.encrypted_content"],
        "prompt_cache_key": "thread",
        "client_metadata": {"x-codex-installation-id": "installation"},
    }
    body.update(overrides)
    return body


def sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def completed(input_tokens=1200, output_tokens=40, output=None):
    return {
        "type": "response.completed",
        "response": {
            "id": "resp_1",
            "model": codex.MODEL,
            "status": "completed",
            "output": output
            if output is not None
            else [
                {
                    "type": "function_call",
                    "namespace": codex.NAMESPACE,
                    "name": "observe",
                    "arguments": "{}",
                    "call_id": "c1",
                }
            ],
            "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
        },
    }


class Upstream:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.replies.pop(0)
        return httpx.Response(status, content=body, headers={"content-type": "text/event-stream"})


@pytest.fixture
def ledger(tmp_path):
    ledger = BudgetLedger(str(tmp_path / "ledger.db"))
    account = Account("demo", "a" * 32, "codexrun")
    ledger.configure(account, job_cap=1_000_000, run_cap=3_000_000)
    return ledger, account


async def exchange(tmp_path, broker, body, *, token=TOKEN, path="/v1/responses"):
    socket_path = str(tmp_path / "b.sock")
    server = await asyncio.start_unix_server(broker.handle, path=socket_path)
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        data = json.dumps(body).encode()
        writer.write(
            f"POST {path} HTTP/1.1\r\nhost: 127.0.0.1:17771\r\nauthorization: Bearer {token}\r\n"
            f"content-type: application/json\r\ncontent-length: {len(data)}\r\n\r\n".encode()
            + data
        )
        await writer.drain()
        raw = await reader.read()
        writer.close()
        return raw
    finally:
        server.close()
        await server.wait_closed()


def make_broker(ledger, upstream, **policy):
    store, account = ledger
    return codex.ResponsesBroker(
        codex.Upstream(
            key=KEY,
            url="https://provider.invalid/v1/responses",
            transport=httpx.MockTransport(upstream),
        ),
        codex.BrokerPolicy(ledger=store, account=account, attempt=None, tools=NAMES, **policy),
        TOKEN,
    )


def rows(ledger):
    store, account = ledger
    usage = store.job_usage(account)
    return usage.settled_microusd, usage.uncertain_microusd, usage.requests


async def test_broker_sends_only_the_gateway_tools_with_the_key_and_settles_usage(tmp_path, ledger):
    upstream = Upstream((200, sse({"type": "response.created"}, completed())))
    broker = make_broker(ledger, upstream)
    raw = await exchange(tmp_path, broker, codex_request())

    assert raw.startswith(b"HTTP/1.1 200 OK") and b"response.completed" in raw
    (sent,) = upstream.requests
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert TOKEN.encode() not in sent.content
    body = json.loads(sent.content)
    assert [tool["name"] for tool in body["tools"]] == [codex.NAMESPACE]
    assert {tool["name"] for tool in body["tools"][0]["tools"]} == NAMES
    assert body["max_output_tokens"] == codex.MAX_OUTPUT_TOKENS
    assert body["parallel_tool_calls"] is False and body["store"] is False
    assert "client_metadata" not in body
    assert rows(ledger) == (1200 * 1 + 40 * 5, 0, 1)
    assert broker.take_usage() == (1200, 40) and broker.take_usage() == (0, 0)
    assert broker.failure is None and broker.violation is None


@pytest.mark.parametrize(
    ("change", "violation"),
    [
        ({"model": "gpt-5.4"}, "cli_protocol_denied"),
        ({"stream": False}, "cli_protocol_denied"),
        ({"tools": []}, "cli_tool_denied"),
    ],
    ids=["other_model", "not_streaming", "no_gateway"],
)
async def test_broker_refuses_a_request_outside_policy_without_a_hold(
    tmp_path, ledger, change, violation
):
    upstream = Upstream()
    broker = make_broker(ledger, upstream)
    raw = await exchange(tmp_path, broker, codex_request(**change))
    assert raw.startswith(b"HTTP/1.1 400")
    assert upstream.requests == [] and rows(ledger) == (0, 0, 0)
    assert broker.violation == violation


async def test_broker_reports_a_failed_reservation_as_an_internal_error(
    tmp_path, ledger, monkeypatch
):
    def reserve(*args, **kwargs):
        raise sqlite3.OperationalError("no such table: attempts")

    store, _ = ledger
    monkeypatch.setattr(store, "reserve", reserve)
    upstream = Upstream()
    broker = make_broker(ledger, upstream)
    stdout = asyncio.StreamReader()
    stdout.feed_data(b'{"type": "turn.failed"}\n')
    stdout.feed_eof()
    session = codex.CodexSession(
        SimpleNamespace(stdout=stdout),
        broker,
        codex.ToolGateway(TOOLS),
        codex.EventMonitor(NAMES),
        lambda: None,
    )

    raw = await exchange(tmp_path, broker, codex_request())

    assert upstream.requests == [] and rows(ledger) == (0, 0, 0) and broker.holds == []
    with pytest.raises(WorkerFailure, match="^broker_budget_failed$"):
        await session.call("", [], [])
    assert raw.startswith(b"HTTP/1.1 500") and b"broker_budget_failed" in raw
    assert b"no such table" not in raw
    assert broker.violation is None and broker.closed


async def test_broker_refuses_an_extra_tool_inside_the_gateway_namespace(tmp_path, ledger):
    body = codex_request()
    body["tools"][-1]["tools"].append({"type": "function", "name": "shell", "parameters": {}})
    upstream = Upstream()
    broker = make_broker(ledger, upstream)
    raw = await exchange(tmp_path, broker, body)
    assert raw.startswith(b"HTTP/1.1 400")
    assert broker.violation == "cli_tool_denied" and upstream.requests == []


async def test_broker_refuses_a_wrong_token_and_a_finished_attempt_without_spending(
    tmp_path, ledger
):
    upstream = Upstream()
    broker = make_broker(ledger, upstream)
    assert (await exchange(tmp_path, broker, codex_request(), token="guess")).startswith(
        b"HTTP/1.1 401"
    )
    stdout = asyncio.StreamReader()
    stdout.feed_eof()
    session = codex.CodexSession(
        SimpleNamespace(stdout=stdout, wait=AsyncMock(), returncode=0),
        broker,
        codex.ToolGateway(TOOLS),
        codex.EventMonitor(NAMES),
        lambda: None,
    )
    await session.finish()
    assert (await exchange(tmp_path, broker, codex_request())).startswith(b"HTTP/1.1 403")
    assert upstream.requests == [] and rows(ledger) == (0, 0, 0)


async def test_broker_stops_at_the_request_limit(tmp_path, ledger):
    upstream = Upstream((200, sse(completed())))
    broker = make_broker(ledger, upstream, max_requests=1)
    assert (await exchange(tmp_path, broker, codex_request())).startswith(b"HTTP/1.1 200")
    assert (await exchange(tmp_path, broker, codex_request())).startswith(b"HTTP/1.1 403")
    assert len(upstream.requests) == 1 and broker.failure == "cost_budget_exhausted"


async def test_broker_refuses_before_sending_when_the_cap_cannot_hold_the_request(tmp_path):
    store = BudgetLedger(str(tmp_path / "ledger.db"))
    account = Account("demo", "b" * 32, "codexrun")
    store.configure(account, job_cap=5_000, run_cap=5_000)
    upstream = Upstream()
    broker = make_broker((store, account), upstream)
    raw = await exchange(tmp_path, broker, codex_request())
    assert raw.startswith(b"HTTP/1.1 402")
    assert upstream.requests == [] and broker.failure == "cost_budget_exhausted"


async def test_a_stream_without_a_completed_response_keeps_the_full_hold(tmp_path, ledger):
    upstream = Upstream((200, sse({"type": "response.created"}, {"type": "response.failed"})))
    broker = make_broker(ledger, upstream)
    await exchange(tmp_path, broker, codex_request())
    settled, uncertain, requests = rows(ledger)
    assert (settled, requests) == (0, 1) and uncertain > 0
    assert broker.failure == "malformed_provider_response"


async def test_a_provider_refusal_keeps_the_hold_and_names_the_category(tmp_path, ledger):
    upstream = Upstream((401, b'{"error":{"code":"invalid_api_key"}}'))
    broker = make_broker(ledger, upstream)
    raw = await exchange(tmp_path, broker, codex_request())
    assert raw.startswith(b"HTTP/1.1 502") and b"provider_authentication_failed" in raw
    assert broker.failure == "provider_authentication_failed"
    assert rows(ledger)[1] > 0


async def test_a_completed_response_calling_another_tool_is_a_violation(tmp_path, ledger):
    call = {"type": "function_call", "name": "shell", "arguments": "{}", "call_id": "c1"}
    upstream = Upstream((200, sse(completed(output=[call]))))
    broker = make_broker(ledger, upstream)
    await exchange(tmp_path, broker, codex_request())
    assert broker.violation == "cli_tool_denied"
    assert rows(ledger)[0] > 0  # the request still cost money and is counted


async def test_an_unoffered_tool_call_never_reaches_codex(tmp_path, ledger):
    call = {"type": "function_call", "name": "shell", "arguments": "{}", "call_id": "c1"}
    added = {"type": "response.output_item.added", "output_index": 0, "item": call}
    upstream = Upstream((200, sse({"type": "response.created"}, added, completed(output=[call]))))
    broker = make_broker(ledger, upstream)
    raw = await exchange(tmp_path, broker, codex_request())
    # The first event was delivered; the call and everything after it were not.
    assert b"response.created" in raw and b"shell" not in raw
    assert broker.violation == "cli_tool_denied" and broker.closed


@pytest.mark.parametrize(
    ("item", "code"),
    [
        ({"type": "command_execution", "command": "ls"}, "cli_shell_denied"),
        ({"type": "file_change", "changes": []}, "cli_filesystem_denied"),
        ({"type": "web_search", "query": "x"}, "cli_network_denied"),
        ({"type": "todo_list", "items": []}, "cli_protocol_denied"),
        ({"type": "mcp_tool_call", "server": "other", "tool": "observe"}, "cli_tool_denied"),
        ({"type": "mcp_tool_call", "server": "qa", "tool": "shell"}, "cli_tool_denied"),
    ],
)
def test_event_monitor_stops_on_each_refused_item(item, code):
    monitor = codex.EventMonitor(NAMES)
    monitor.check(json.dumps({"type": "item.started", "item": item}).encode())
    assert monitor.violation == code


def test_event_monitor_accepts_the_expected_stream():
    monitor = codex.EventMonitor(NAMES)
    for event in (
        {"type": "thread.started", "thread_id": "01a2"},
        {"type": "turn.started"},
        {
            "type": "item.started",
            "item": {"type": "mcp_tool_call", "server": "qa", "tool": "observe"},
        },
        {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
        {"type": "turn.completed", "usage": {}},
    ):
        monitor.check(json.dumps(event).encode())
    assert monitor.violation is None and monitor.turn_completed and monitor.session_id == "01a2"
    monitor.check(b'{"type": "turn.failed"}')
    assert monitor.violation == "cli_protocol_denied"


async def test_gateway_speaks_mcp_and_hands_calls_to_the_harness(tmp_path):
    gateway = codex.ToolGateway(TOOLS)
    path = str(tmp_path / "g.sock")
    server = await asyncio.start_unix_server(gateway.handle, path=path)
    reader, writer = await asyncio.open_unix_connection(path)

    async def rpc(message):
        writer.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        await writer.drain()
        if "id" in message:
            return json.loads(await reader.readline())

    init = await rpc({"id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["serverInfo"]["name"] == "qa"
    await rpc({"method": "notifications/initialized"})
    listed = await rpc({"id": 1, "method": "tools/list"})
    assert {tool["name"] for tool in listed["result"]["tools"]} == NAMES
    assert (await rpc({"id": 2, "method": "resources/list"}))["error"][
        "message"
    ] == "method_not_offered"

    pending = asyncio.create_task(
        rpc(
            {
                "id": 3,
                "method": "tools/call",
                "params": {"name": "activate", "arguments": {"control": "add_ceramic_mug"}},
            }
        )
    )
    call = await gateway.calls.get()
    assert (call.name, call.arguments) == ("activate", {"control": "add_ceramic_mug"})
    call.reply.set_result('{"action_id": 1}')
    assert (await pending)["result"]["content"][0]["text"] == '{"action_id": 1}'

    denied = await rpc(
        {"id": 4, "method": "tools/call", "params": {"name": "shell", "arguments": {}}}
    )
    assert "error" in denied and gateway.violation == "cli_tool_denied"
    writer.close()
    server.close()
    await server.wait_closed()


def test_catalog_entry_shows_mcp_tools_directly_and_offers_no_patch_tool():
    bundled = {
        "models": [
            {"slug": "gpt-5.4", "x": 1},
            {
                "slug": "gpt-5.4-mini",
                "supports_search_tool": True,
                "apply_patch_tool_type": "freeform",
            },
        ]
    }
    (entry,) = codex.codex_catalog(bundled)["models"]
    assert entry["slug"] == codex.MODEL
    assert entry["supports_search_tool"] is False and entry["apply_patch_tool_type"] is None
    with pytest.raises(ValueError):
        codex.codex_catalog({"models": [{"slug": "gpt-5.4"}]})


def test_config_has_no_shell_no_retries_and_one_approved_server():
    config = tomllib.loads(codex.codex_config())
    assert config["model"] == codex.MODEL and config["model_provider"] == "qa_broker"
    assert config["features"]["shell_tool"] is False and config["features"]["unified_exec"] is False
    provider = config["model_providers"]["qa_broker"]
    assert provider["base_url"] == "http://127.0.0.1:17771/v1"
    assert (provider["request_max_retries"], provider["stream_max_retries"]) == (0, 0)
    assert provider["requires_openai_auth"] is False
    assert list(config["mcp_servers"]) == ["qa"]
    assert set(config["mcp_servers"]["qa"]["enabled_tools"]) == NAMES


def test_sandbox_has_no_network_and_mounts_only_its_inputs(tmp_path):
    binary = tmp_path / "codex"
    binary.write_bytes(b"\x7fELF")
    binary.chmod(0o755)
    command = codex.sandbox_command(
        run_dir=tmp_path, launcher=tmp_path / "l.py", binary=codex.CodexBinary(binary)
    )
    assert "--unshare-all" in command and "--share-net" not in command
    assert "--clearenv" in command and "--die-with-parent" in command
    mounts = {command[i + 2] for i, flag in enumerate(command) if flag in {"--bind", "--ro-bind"}}
    assert "--bind" not in command  # nothing from the host is writable
    assert {"/codex/codex", "/app/codex_sandbox.py", "/run/qa", "/runtime"} <= mounts
