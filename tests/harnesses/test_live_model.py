"""The opt-in AI-model detector: a real model chooses controls, with key and spend bounded.

Every test here replaces the provider with httpx.MockTransport. Nothing reaches the network
and no model is paid for. The one live run is an operator step (README, --ai-model).
"""

import gzip
import json
import os
import re
import stat
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import HarnessError
from src.harnesses.live_openai import LiveOpenAIModel
from src.harnesses.live_shop import TEST_PLANS, live_factory
from src.harnesses.openai_model import decode_model_reply
from src.verification.gate import Gate
from src.verification.service import ReportStore, VerificationService
from src.verification.verifier import VerdictSigner
from tests.conftest import benchmark_server
from tests.verification.test_verifier import shop, verifier

KEY = "sk-test-not-a-real-key-0123456789"
CART = [
    ("activate", {"control": "find_ceramic_mug"}),
    ("activate", {"control": "add_ceramic_mug"}),
    ("activate", {"control": "set_mug_quantity_two"}),
    ("report", {"outcome": "bug_candidate", "evidence_action": 3}),
]


def key_file(tmp_path: Path, text: str = KEY, mode: int = 0o600) -> Path:
    path = tmp_path / "openai-api-key"
    path.write_text(text + "\n")
    path.chmod(mode)
    return path


def provider(script, sent: list[dict]):
    """A stand-in for the Responses endpoint that replays scripted function calls."""

    def handle(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        sent.append(
            {
                "url": str(request.url),
                "authorization": request.headers["authorization"],
                "body": request.content.decode(),
                "payload": payload,
            }
        )
        name, arguments = script[len(sent) - 1]
        return httpx.Response(
            200,
            headers={"x-request-id": f"req_{len(sent)}"},
            json={
                "model": payload["model"],
                "status": "completed",
                "output": [
                    {"type": "reasoning", "id": f"rs_{len(sent)}", "summary": []},
                    {
                        "type": "function_call",
                        "id": f"fc_{len(sent)}",
                        "call_id": f"call_x{len(sent)}",
                        "name": name,
                        "arguments": json.dumps(arguments),
                    },
                ],
                "usage": {"input_tokens": 900, "output_tokens": 20},
            },
        )

    return httpx.MockTransport(handle)


# --- the key file -----------------------------------------------------------------------


def test_the_key_is_read_from_an_owner_only_file(tmp_path):
    model = LiveOpenAIModel(key_file(tmp_path))
    assert model.label == "OpenAI gpt-5.4-mini"
    assert KEY not in repr(model)


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (lambda p: p / "missing", "ai_key_file_missing"),
        (lambda p: key_file(p, mode=0o644), "ai_key_file_permissions"),
        (lambda p: key_file(p, mode=0o640), "ai_key_file_permissions"),
        (lambda p: key_file(p, text=""), "ai_key_file_invalid"),
        (lambda p: key_file(p, text="sk-one\nsk-two"), "ai_key_file_invalid"),
    ],
)
def test_a_missing_shared_or_malformed_key_file_is_refused(tmp_path, setup, code):
    with pytest.raises(ValueError, match=code):
        LiveOpenAIModel(setup(tmp_path))


# --- one call ---------------------------------------------------------------------------


async def _one_call(tmp_path, history, transport):
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    account = Account("live-demo", "a" * 32, "live-test")
    ledger.configure(account, job_cap=10**6, run_cap=10**6)
    model = LiveOpenAIModel(key_file(tmp_path), transport=transport)
    budgeted = BudgetedModel(model, ledger, account, model.rate_card)
    tools = [{"type": "function", "function": {"name": "observe", "parameters": {}}}]
    return await budgeted.call("system", history, tools), ledger, account


async def test_a_call_goes_to_the_pinned_model_with_the_key_only_in_the_header(tmp_path):
    sent: list[dict] = []
    reply, ledger, account = await _one_call(
        tmp_path, [{"role": "user", "content": "go"}], provider([("observe", {})], sent)
    )
    (request,) = sent
    assert request["url"] == "https://api.openai.com/v1/responses"
    assert request["authorization"] == f"Bearer {KEY}"
    assert KEY not in request["body"]
    assert request["payload"]["model"] == "gpt-5.4-mini-2026-03-17"
    assert request["payload"]["store"] is False
    # The live model reasons a little before each choice (the first live run, with no
    # reasoning, saw a wrong cart total and reported a pass). OpenAI allows reasoning with
    # function tools only on the Responses endpoint. Reasoning tokens are output tokens, so
    # the output bound is raised to match, and the reservation covers it.
    assert request["payload"]["reasoning"] == {"effort": "low"}
    assert request["payload"]["max_output_tokens"] == 2_048
    assert request["payload"]["tool_choice"] == "required"
    assert request["payload"]["parallel_tool_calls"] is False
    assert (reply.name, reply.input_tokens, reply.output_tokens) == ("observe", 900, 20)
    # Settled at the conservative rate card: 900 * 1 + 20 * 5 micro-USD.
    assert ledger.totals(account) == (1000, 1000)


def _reply(**changes) -> bytes:
    body = {
        "model": "gpt-5.4-mini-2026-03-17",
        "status": "completed",
        "output": [{"type": "function_call", "call_id": "c", "name": "observe", "arguments": "{}"}],
        "usage": {"input_tokens": 5, "output_tokens": 7},
    }
    body.update(changes)
    return json.dumps(body).encode()


def test_a_well_formed_responses_reply_is_one_function_call(tmp_path):
    model = LiveOpenAIModel(key_file(tmp_path))
    call = model.decode(_reply())
    assert (call.name, call.arguments, call.input_tokens, call.output_tokens) == (
        "observe",
        "{}",
        5,
        7,
    )


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        pytest.param({"model": "other-model"}, "provider_model_mismatch", id="model-mismatch"),
        pytest.param(
            {"status": "incomplete", "output": []}, "provider_response_incomplete", id="incomplete"
        ),
        pytest.param({"output": []}, "provider_no_tool_call", id="empty"),
        pytest.param(
            {"output": [{"type": "message", "content": [{"type": "output_text", "text": "done"}]}]},
            "provider_no_tool_call",
            id="text-only",
        ),
        pytest.param(
            {"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]},
            "provider_no_tool_call",
            id="refusal",
        ),
        pytest.param(
            {
                "output": [
                    {"type": "function_call", "call_id": "a", "name": "observe", "arguments": "{}"},
                    {"type": "function_call", "call_id": "b", "name": "observe", "arguments": "{}"},
                ]
            },
            "provider_multiple_tool_calls",
            id="multiple-calls",
        ),
        pytest.param(
            {
                "output": [
                    {"type": "function_call", "call_id": "a", "name": "observe", "arguments": "{}"},
                    {"type": "message", "content": [{"type": "output_text", "text": "done"}]},
                ]
            },
            "malformed_provider_response",
            id="mixed-output",
        ),
        pytest.param({"usage": {}}, "malformed_provider_response", id="invalid-usage"),
        pytest.param({"output": {}}, "malformed_provider_response", id="invalid-output"),
    ],
)
def test_any_other_responses_reply_is_refused(tmp_path, changes, code):
    model = LiveOpenAIModel(key_file(tmp_path))
    with pytest.raises(HarnessError, match=f"^{code}$"):
        model.decode(_reply(**changes))


_CHAT_CALL = {
    "id": "call_a",
    "type": "function",
    "function": {"name": "observe", "arguments": "{}"},
}


@pytest.mark.parametrize(
    ("model", "finish_reason", "message", "code"),
    [
        pytest.param(
            "other-model",
            "tool_calls",
            {"tool_calls": [_CHAT_CALL]},
            "provider_model_mismatch",
            id="model-mismatch",
        ),
        pytest.param(
            "gpt-5.4-mini-2026-03-17",
            "length",
            {"content": "partial"},
            "provider_response_incomplete",
            id="incomplete",
        ),
        pytest.param(
            "gpt-5.4-mini-2026-03-17",
            "stop",
            {"content": "done"},
            "provider_no_tool_call",
            id="text-only",
        ),
        pytest.param(
            "gpt-5.4-mini-2026-03-17",
            "tool_calls",
            {"tool_calls": [_CHAT_CALL, {**_CHAT_CALL, "id": "call_b"}]},
            "provider_multiple_tool_calls",
            id="multiple-calls",
        ),
        pytest.param(
            "gpt-5.4-mini-2026-03-17",
            "tool_calls",
            {"tool_calls": {}},
            "malformed_provider_response",
            id="invalid-calls",
        ),
    ],
)
def test_chat_reply_uses_the_same_failure_codes(model, finish_reason, message, code):
    body = json.dumps(
        {
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", **message},
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 7},
        }
    ).encode()
    with pytest.raises(HarnessError, match=f"^{code}$"):
        decode_model_reply(body)


async def test_a_request_larger_than_the_reservation_is_refused_before_sending(tmp_path):
    sent: list[dict] = []
    huge = [{"role": "user", "content": "x" * LiveOpenAIModel.pricing.max_input_tokens}]
    with pytest.raises(HarnessError, match="model_request_too_large"):
        await _one_call(tmp_path, huge, provider([("observe", {})], sent))
    assert sent == []


async def test_a_request_refused_before_sending_holds_no_budget(tmp_path):
    # Found in the 2026-12-03 review: the size check ran after the reservation was marked
    # sent, so a request refused before sending kept a full uncertain hold (about $0.042).
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    account = Account("live-demo", "a" * 32, "live-test")
    ledger.configure(account, job_cap=10**6, run_cap=10**6)
    sent: list[dict] = []
    model = LiveOpenAIModel(key_file(tmp_path), transport=provider([("observe", {})], sent))
    budgeted = BudgetedModel(model, ledger, account, model.rate_card)
    tools = [{"type": "function", "function": {"name": "observe", "parameters": {}}}]
    huge = [{"role": "user", "content": "x" * LiveOpenAIModel.pricing.max_input_tokens}]
    with pytest.raises(HarnessError, match="model_request_too_large"):
        await budgeted.call("system", huge, tools)
    assert sent == []
    assert ledger.totals(account) == (0, 0)


def test_each_call_reserves_far_less_than_the_full_context_window():
    # The mock-only adapter reserves its full 400k-token window (about $0.40 a call).
    # The live path bounds each request instead, so one call holds at most about $0.042.
    assert LiveOpenAIModel.pricing.reservation == 32_000 * 1 + 2_048 * 5


# --- a whole job ------------------------------------------------------------------------


def _store_and_job(tmp_path, site):
    database = str(tmp_path / "queue.sqlite3")
    store = Store(database)
    job = store.create(
        JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=60)
    )
    return database, store, job


async def test_an_ai_model_job_finds_the_seeded_cart_bug_and_the_verifier_confirms_it(tmp_path):
    sent: list[dict] = []
    artifacts = tmp_path / "detector"  # where tests.verification's verifier() reads claims
    with shop("cart.total_ignores_quantity") as (site, admin, _):
        database, store, job = _store_and_job(tmp_path, site)
        worker = live_factory(
            origin=site,
            artifacts=str(artifacts),
            key_file=str(key_file(tmp_path)),
            ledger=database,
            job_cap_microusd="250000",
            run_cap_microusd="2000000",
            transport=provider(CART, sent),
        )
        plane = ControlPlane(store)
        plane.register(worker)
        completed = await plane.process_one()

        assert completed.state == State.COMPLETED
        assert len(sent) == 4
        result = completed.result
        assert result.detector_label == "AI model: OpenAI gpt-5.4-mini"
        assert result.outcome == "bug_candidate"
        assert result.reproduction_steps == [
            "Activate find_ceramic_mug",
            "Activate add_ceramic_mug",
            "Activate set_mug_quantity_two",
        ]
        assert (result.input_tokens, result.output_tokens) == (3600, 80)
        assert result.cost_microusd == 4 * (900 + 100)
        account = Account("live-demo", job.id, "live-2000000")
        assert BudgetLedger(database).totals(account) == (4000, 4000)
        # The model is offered the shop's Cart controls only, and sees no secret.
        offered = sent[0]["payload"]["tools"]
        activate = next(t for t in offered if t["name"] == "activate")
        assert "set_mug_quantity_two" in activate["parameters"]["properties"]["control"]["enum"]
        assert all("demo-password" not in request["body"] for request in sent)
        # The model gets a general cart test plan, not the one-line team objective.
        assert sent[0]["payload"]["input"][0] == {"role": "user", "content": TEST_PLANS["cart"]}
        # Each later request carries the earlier calls and their observations.
        last = sent[-1]["payload"]["input"]
        assert [item.get("type") for item in last[1:]] == [
            "function_call",
            "function_call_output",
        ] * 3
        assert last[1]["call_id"] == last[2]["call_id"]
        assert "untrusted_observation" in last[2]["output"]

        signer = VerdictSigner.generate()
        reports = ReportStore(database)
        service = VerificationService(
            reports=reports,
            verifier=verifier(site, admin, tmp_path, signer),
            gate=Gate(signer, credit_basis="journey_oracle"),
            artifacts=artifacts,
        )
        assert await service.run_once() == 1
        (finding,) = reports.get(job.id, completed.attempt)["verified"]
        assert finding["oracle_id"] == "cart.total_reflects_quantity"


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
def test_each_test_plan_is_general_and_never_names_a_seeded_defect(journey):
    from benchmark.shop.app import DEFECTS

    plan = TEST_PLANS[journey]
    assert 0 < len(plan) <= 500  # the Assignment objective's limit
    for defect in DEFECTS:
        # e.g. cart.total_ignores_quantity: no plan says "total ignores quantity".
        assert defect.split(".")[1].replace("_", " ") not in plan.lower(), defect
    assert not re.search(r"\$?\d", plan)  # no expected value


async def test_the_total_cap_counts_spend_across_checks(tmp_path):
    # One call reserves 42,240 micro-USD and settles at 1,000. A 45,500 total leaves room
    # for every call of the first check (it ends at 3,000 + 42,240 held), but not for the
    # first call of the second (4,000 spent + 42,240 > 45,500). That one is never sent.
    sent: list[dict] = []
    cap = "45500"
    with shop() as (site, _, _):
        database, store, _ = _store_and_job(tmp_path, site)
        store.create(
            JobRequest(target_url=site, authorized=True, journey="cart", timeout_seconds=60)
        )
        plane = ControlPlane(store)
        plane.register(
            live_factory(
                origin=site,
                artifacts=str(tmp_path / "detector"),
                key_file=str(key_file(tmp_path)),
                ledger=database,
                job_cap_microusd=cap,
                run_cap_microusd=cap,
                transport=provider(CART + CART, sent),
            )
        )
        first = await plane.process_one()
        second = await plane.process_one()
    assert first.state == State.COMPLETED and len(sent) == 4
    assert second.state == State.FAILED
    assert len(sent) == 4
    trace = tmp_path / "detector" / second.id / str(second.attempt) / "agent.jsonl"
    last = json.loads(trace.read_text().splitlines()[-1])
    # The second job's own cap had room; the run's total refused it.
    assert (last["event"], last["code"]) == ("failed", "run_budget_insufficient")


# --- API, launcher and web --------------------------------------------------------------


def _api(tmp_path, monkeypatch, **env):
    from src.api.app import create_app

    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return create_app(
        str(tmp_path / "api.sqlite3"),
        auto_dispatch=False,
        benchmark_url="http://127.0.0.1:8001",
        benchmark="shop",
        shop_detector="ai-model",
        artifacts=tmp_path / "artifacts",
    )


def test_the_api_runs_the_ai_model_detector_with_the_key_path_not_the_key(tmp_path, monkeypatch):
    path = key_file(tmp_path)
    app = _api(tmp_path, monkeypatch, QA_AI_KEY_FILE=str(path))
    (worker,) = app.state.plane.workers.values()
    assert worker.factory == "src.harnesses.live_shop:live_factory"
    assert worker.config["key_file"] == str(path)
    # The defaults are the approved caps: $0.50 per check and $5.00 in total.
    assert worker.config["job_cap_microusd"] == "500000"
    assert worker.config["run_cap_microusd"] == "5000000"
    assert KEY not in json.dumps(worker.config)
    with TestClient(app) as client:
        created = client.post(
            "/jobs", json={"target_url": "http://127.0.0.1:8001", "authorized": True}
        )
    # Only the baseline detector is retry-safe (src/api/app.py), so a paid attempt is
    # never retried automatically.
    assert created.status_code == 201


def test_the_api_refuses_the_ai_model_without_a_usable_key_file(tmp_path, monkeypatch):
    monkeypatch.delenv("QA_AI_KEY_FILE", raising=False)
    with pytest.raises(ValueError, match="ai_key_file_missing"):
        _api(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="ai_key_file_permissions"):
        _api(tmp_path, monkeypatch, QA_AI_KEY_FILE=str(key_file(tmp_path, mode=0o644)))


def test_the_api_offers_the_ai_model_on_the_benchmark_shop_only(tmp_path, monkeypatch):
    from src.api.app import create_app

    monkeypatch.setenv("QA_AI_KEY_FILE", str(key_file(tmp_path)))
    with pytest.raises(ValueError, match="invalid_shop_detector"):
        create_app(
            str(tmp_path / "api.sqlite3"),
            auto_dispatch=False,
            benchmark_url="http://127.0.0.1:8011",
            benchmark="oscar",
            shop_detector="ai-model",
        )


def test_the_launcher_passes_the_key_path_and_caps_to_the_services(tmp_path):
    from scripts import start_local

    path = key_file(tmp_path)
    args = start_local._args(["--ai-model", "--ai-key-file", str(path), "--ai-job-cap-usd", "0.10"])
    assert start_local._ai_env(args) == {
        "QA_SHOP_DETECTOR": "ai-model",
        "QA_AI_KEY_FILE": str(path.resolve()),
        "QA_AI_JOB_CAP_MICROUSD": "100000",
        "QA_AI_RUN_CAP_MICROUSD": "5000000",
    }
    assert start_local._ai_env(start_local._args([])) == {}
    assert start_local._mode(args) == (
        "AI model (OpenAI gpt-5.4-mini), at most $0.10 per check and $5.00 in total"
    )
    defaults = start_local._ai_env(start_local._args(["--ai-model", "--ai-key-file", str(path)]))
    assert defaults["QA_AI_JOB_CAP_MICROUSD"] == "500000"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--ai-model", "--site", "oscar"], "--ai-model runs on the benchmark shop only"),
        (["--ai-model", "--ai-total-cap-usd", "0"], "caps must be between"),
        (["--ai-model", "--ai-job-cap-usd", "3", "--ai-total-cap-usd", "2"], "caps must be"),
    ],
)
def test_the_launcher_refuses_unsafe_ai_settings(argv, message, capsys):
    from scripts import start_local

    with pytest.raises(SystemExit):
        start_local._args(argv)
    assert message in capsys.readouterr().err


def test_the_launcher_names_the_missing_key_file_before_starting(tmp_path):
    from scripts import start_local

    args = start_local._args(["--ai-model", "--ai-key-file", str(tmp_path / "nope")])
    with pytest.raises(RuntimeError, match="Put a new OpenAI API key in"):
        start_local._check_ai_key(args)


def _fake_api(jobs: dict, created: list[dict]) -> FastAPI:
    api = FastAPI()

    @api.post("/jobs", status_code=201)
    def create(body: dict):
        created.append(body)
        job = {
            "id": "b" * 32,
            "state": "PENDING",
            "request": {"target_url": body["target_url"], "journey": body["journey"]},
            "attempt": 0,
            "trace": [],
            "result": None,
            "error_code": None,
        }
        jobs[job["id"]] = job
        return job

    @api.get("/jobs/{identifier}")
    def job(identifier: str):
        return jobs[identifier]

    @api.get("/jobs/{identifier}/report")
    def report(identifier: str):
        from fastapi import HTTPException

        raise HTTPException(409)

    return api


def test_the_web_says_an_ai_model_ran_and_gives_it_time(tmp_path):
    from frontend.web.app import create_web
    from frontend.web.users import UserStore
    from tests.frontend.test_web import ALICE, login

    jobs: dict = {}
    created: list[dict] = []
    users = UserStore(str(tmp_path / "web.sqlite3"), iterations=1000)
    users.add(*ALICE)
    with benchmark_server(app=_fake_api(jobs, created)) as api_url:
        web = create_web(
            users=users,
            api_url=api_url,
            target_url="http://127.0.0.1:8001",
            artifacts=tmp_path,
            journeys=("cart",),
            detector="ai-model",
        )
        with TestClient(web) as client:
            login(client, ALICE)
            form = client.get("/jobs/new").text
            token = re.search(r'name="csrf" value="([^"]+)"', form).group(1)
            client.post("/jobs", data={"csrf": token, "journey": "cart", "authorized": "yes"})
            page = client.get(f"/jobs/{'b' * 32}").text
    assert created[0]["timeout_seconds"] == 90
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert "AI model (OpenAI gpt-5.4-mini) · paid model calls, capped." in text
    assert "no model calls" not in text
    assert "An AI model (OpenAI gpt-5.4-mini) chose which preauthorized controls to use" in text


def test_the_web_runner_selects_the_ai_model_from_the_environment():
    from scripts import run_web

    args = run_web._parse([], {"QA_BENCHMARK_KIND": "shop", "QA_SHOP_DETECTOR": "ai-model"})
    assert args.detector == "ai-model"
    assert run_web._parse([], {"QA_BENCHMARK_KIND": "shop"}).detector == "scripted"


def test_key_file_modes_are_checked_on_the_file_itself(tmp_path):
    # A symlink to a shared file must not pass as owner-only.
    shared = key_file(tmp_path, mode=0o644)
    link = tmp_path / "link"
    os.symlink(shared, link)
    with pytest.raises(ValueError, match="ai_key_file_permissions"):
        LiveOpenAIModel(link)
    assert stat.S_IMODE(shared.stat().st_mode) == 0o644


def test_the_job_page_shows_what_the_model_spent():
    from frontend.web.app import _job_summary

    job = {
        "id": "c" * 32,
        "request": {"target_url": "http://127.0.0.1:8001"},
        "trace": [],
        "result": {"cost_microusd": 4000, "input_tokens": 3600, "output_tokens": 80},
    }
    page = _job_summary(job, None, "completed", "Offline benchmark", "ai-model")  # type: ignore[arg-type]
    assert (
        "Model spend for this check: $0.0040 (3,600 input and 80 output tokens, at a rate "
        "above list price)."
    ) in page
    scripted = _job_summary(job, None, "completed")  # type: ignore[arg-type]
    assert "Model spend" not in scripted and "scripted detector (no model calls)." in scripted


@pytest.mark.parametrize(
    ("status", "provider_code", "diagnostic"),
    [
        (400, "unknown", "provider_request_rejected"),
        (401, "invalid_api_key", "provider_authentication_failed"),
        (403, "unknown", "provider_permission_denied"),
        (404, "model_not_found", "provider_model_unavailable"),
        (429, "insufficient_quota", "provider_quota_exhausted"),
        (429, "rate_limit_exceeded", "provider_rate_limited"),
        (429, "unknown", "provider_limit_exceeded"),
        (503, "unknown", "provider_unavailable"),
    ],
)
async def test_live_http_failure_keeps_hold_and_reports_only_a_safe_category(
    tmp_path, status, provider_code, diagnostic
):
    seen = []

    def refuse(request):
        seen.append(request.method)
        return httpx.Response(
            status,
            headers={"x-request-id": "synthetic-provider-id"},
            json={"error": {"code": provider_code, "message": "private-fixture-marker"}},
        )

    with pytest.raises(HarnessError, match=f"^{diagnostic}$"):
        await _one_call(tmp_path, [], httpx.MockTransport(refuse))
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    account = Account("live-demo", "a" * 32, "live-test")
    hold = LiveOpenAIModel.pricing.reservation
    assert seen == ["POST"]
    assert ledger.totals(account) == (hold, hold)


@pytest.mark.parametrize(
    ("provider_code", "diagnostic"),
    [
        ("insufficient_quota", "provider_quota_exhausted"),
        ("rate_limit_exceeded", "provider_rate_limited"),
    ],
)
async def test_a_429_is_classified_when_the_provider_compresses_what_the_client_accepts(
    tmp_path, provider_code, diagnostic
):
    # A server may compress any response in an encoding the client accepts. http_failure
    # reads only an uncompressed envelope, so the client must ask for one.
    accepted = []

    def refuse(request):
        accepted.append(request.headers.get("accept-encoding", ""))
        body = json.dumps({"error": {"code": provider_code, "message": "m"}}).encode()
        headers = {"x-request-id": "synthetic-provider-id", "content-type": "application/json"}
        if "gzip" in accepted[-1]:
            body, headers["content-encoding"] = gzip.compress(body), "gzip"
        return httpx.Response(429, headers=headers, content=body)

    with pytest.raises(HarnessError, match=f"^{diagnostic}$"):
        await _one_call(tmp_path, [], httpx.MockTransport(refuse))
    assert accepted == ["identity"]
