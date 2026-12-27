"""The model comparison: the same harness on another approved OpenAI model.

Every test replaces the provider with httpx.MockTransport. Nothing is sent or paid.
"""

import json
from typing import get_args

import pytest

from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.models import DetectorLabel, State
from src.harnesses.budgeted_model import BudgetedModel
from src.harnesses.contracts import HarnessError
from src.harnesses.live_openai import DEFAULT_MODEL, LIVE_MODELS, LiveOpenAIModel
from src.harnesses.live_shop import live_factory
from tests.harnesses.test_live_model import CART, KEY, _reply, _store_and_job, key_file, provider
from tests.verification.test_verifier import shop

# USD per million tokens on OpenAI's price list, 2026-12-27: the dearest way an input token
# can be billed (gpt-6-luna charges more to write its prompt cache), and output.
LISTED = {
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-6-luna": (0.125, 0.50),
}


def test_only_the_approved_models_can_be_chosen():
    assert set(LIVE_MODELS) == set(LISTED)
    assert DEFAULT_MODEL == "gpt-5.4-mini"


@pytest.mark.parametrize("name", sorted(LISTED))
def test_a_models_rate_card_never_understates_its_list_price(tmp_path, name):
    model = LiveOpenAIModel(key_file(tmp_path), model=name)
    dearest_input, output = LISTED[name]
    assert model.rate_card.input_rate >= dearest_input
    assert model.rate_card.output_rate >= output
    assert model.pricing.input_microusd_per_token == model.rate_card.input_rate
    assert model.pricing.output_microusd_per_token == model.rate_card.output_rate
    assert (model.pricing.max_input_tokens, model.pricing.max_output_tokens) == (32_000, 2_048)
    assert f"AI model: {model.label}" in get_args(DetectorLabel.__value__)


def test_an_unapproved_model_is_refused_before_the_key_is_read(tmp_path):
    with pytest.raises(ValueError, match="ai_model_not_approved"):
        LiveOpenAIModel(tmp_path / "absent", model="gpt-6.3-astra")


def test_the_default_model_is_unchanged(tmp_path):
    model = LiveOpenAIModel(key_file(tmp_path))
    assert model.model_id == "gpt-5.4-mini-2026-03-17"
    assert model.label == "OpenAI gpt-5.4-mini"
    assert model.rate_card is LiveOpenAIModel.rate_card
    assert model.pricing == LiveOpenAIModel.pricing


@pytest.mark.parametrize(
    ("name", "model_id", "cost"),
    [("gpt-6-luna", "gpt-6-luna", 920), ("gpt-5.4-nano", "gpt-5.4-nano-2026-03-17", 940)],
)
async def test_a_chosen_model_is_named_in_the_request_and_settled_at_its_own_rates(
    tmp_path, name, model_id, cost
):
    sent: list[dict] = []
    model = LiveOpenAIModel(
        key_file(tmp_path), transport=provider([("observe", {})], sent), model=name
    )
    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    account = Account("t", "j", "r")
    ledger.configure(account, job_cap=100_000, run_cap=100_000)
    tools = [{"type": "function", "function": {"name": "observe", "parameters": {}}}]
    budgeted = BudgetedModel(model, ledger, account, model.rate_card)
    await budgeted.call("system", [{"role": "user", "content": "go"}], tools)
    (request,) = sent
    assert request["payload"]["model"] == model_id
    assert request["payload"]["reasoning"] == {"effort": "low"}
    assert KEY not in request["body"]
    assert ledger.totals(account) == (cost, cost)


def test_a_reply_from_another_model_is_refused(tmp_path):
    model = LiveOpenAIModel(key_file(tmp_path), model="gpt-6-luna")
    assert model.decode(_reply(model="gpt-6-luna")).name == "observe"
    with pytest.raises(HarnessError, match="provider_model_mismatch"):
        model.decode(_reply())


async def test_the_detector_runs_on_the_chosen_model_and_says_which(tmp_path):
    sent: list[dict] = []
    with shop("cart.total_ignores_quantity") as (site, _, _):
        database, store, _ = _store_and_job(tmp_path, site)
        plane = ControlPlane(store)
        plane.register(
            live_factory(
                origin=site,
                artifacts=str(tmp_path / "detector"),
                key_file=str(key_file(tmp_path)),
                ledger=database,
                job_cap_microusd="250000",
                run_cap_microusd="2000000",
                transport=provider(CART, sent),
                model="gpt-6-luna",
            )
        )
        completed = await plane.process_one()
    assert completed.state == State.COMPLETED
    assert completed.result.detector_label == "AI model: OpenAI gpt-6-luna"
    assert {json.loads(request["body"])["model"] for request in sent} == {"gpt-6-luna"}
