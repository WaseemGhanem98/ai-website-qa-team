"""Per-target page options on the gateway scope, for sites that are not the benchmark shop.

A real shop (Django Oscar) has longer pages than the 1,500-character default observation, and
updates its cart in place with JavaScript after a click instead of loading a new page. Both
options default to the old behaviour. Real Chromium against a loopback fixture server.
"""

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import ValidationError

from src.browser.gateway import OBSERVATION_LIMIT, ActionRequest, Gateway, Locator, Scope
from src.browser.tools import GatewayTools
from tests.conftest import benchmark_server

LONG = " ".join(f"word{n:04d}" for n in range(600))  # about 5,400 characters
MARKER = "End of the long page"


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/long", response_class=HTMLResponse)
    def long_page() -> str:
        return f"<!doctype html><title>Long</title><p>{LONG}</p><p>{MARKER}</p>"

    @app.get("/cart", response_class=HTMLResponse)
    def cart() -> str:
        # Like Oscar's cart: the button posts in the background, then the page rewrites itself
        # a moment after the reply arrives. No navigation happens.
        return """<!doctype html><title>Cart</title><p id="total">Total: $12.00</p>
        <button id="update">Update</button>
        <script>
        document.getElementById('update').addEventListener('click', async () => {
          const reply = await (await fetch('/cart/update', {method: 'POST'})).json();
          setTimeout(() => {
            document.getElementById('total').textContent = 'Total: ' + reply.total;
          }, 150);
        });
        </script>"""

    @app.post("/cart/update")
    def update() -> JSONResponse:
        return JSONResponse({"total": "$24.00"})

    return app


async def _observe_after(origin: str, tmp_path, **scope) -> str:
    async with Gateway(
        Scope(origin=origin, **scope), job_id="a" * 32, attempt=1, artifacts=tmp_path
    ) as gateway:
        await gateway.perform(ActionRequest(kind="navigate", path="/cart"))
        await gateway.perform(
            ActionRequest(kind="click", locator=Locator(role="button", name="Update"))
        )
        return (await gateway.perform(ActionRequest(kind="observe"))).text


async def test_a_scope_can_raise_the_observation_limit(tmp_path):
    with benchmark_server(app=_app()) as origin:
        async with Gateway(
            Scope(origin=origin, observation_limit=6000),
            job_id="a" * 32,
            attempt=1,
            artifacts=tmp_path,
        ) as gateway:
            await gateway.perform(ActionRequest(kind="navigate", path="/long"))
            raised = (await gateway.perform(ActionRequest(kind="observe"))).text
            tools = GatewayTools(
                gateway, {"open_long": (ActionRequest(kind="navigate", path="/long"),)}
            )
            through_tools = (await tools.activate("open_long"))["text"]
        async with Gateway(
            Scope(origin=origin), job_id="b" * 32, attempt=1, artifacts=tmp_path
        ) as gateway:
            await gateway.perform(ActionRequest(kind="navigate", path="/long"))
            default = (await gateway.perform(ActionRequest(kind="observe"))).text
    assert MARKER in raised and len(raised) <= 6000
    assert through_tools is not None and MARKER in through_tools and len(through_tools) <= 6000
    assert MARKER not in default and len(default) <= OBSERVATION_LIMIT


@pytest.mark.parametrize("limit", [100, 50_000])
def test_the_observation_limit_stays_within_bounds(limit):
    with pytest.raises(ValidationError):
        Scope(origin="http://127.0.0.1:8001", observation_limit=limit)


async def test_a_scope_can_wait_for_in_page_updates_after_an_action(tmp_path):
    with benchmark_server(app=_app()) as origin:
        text = await _observe_after(origin, tmp_path, wait_for_network_idle=True)
    assert "Total: $24.00" in text


def test_page_options_default_to_the_shop_behaviour():
    scope = Scope(origin="http://127.0.0.1:8001")
    assert scope.observation_limit == OBSERVATION_LIMIT
    assert scope.wait_for_network_idle is False
