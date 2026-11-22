"""Shop benchmark: every oracle passes on the clean shop and catches exactly its own defect."""

import json
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from benchmark.shop.app import create_shop
from benchmark.shop.defects import DEFECTS
from benchmark.shop.manifest import ManifestError, load_manifest, manifest_hash
from benchmark.shop.oracles import ORACLES, run_oracle
from src.browser.gateway import ActionRequest, Gateway, Locator, Scope
from tests.conftest import benchmark_server

JOB = "b" * 32


@contextmanager
def shop(*defects: str):
    benchmark = create_shop(frozenset(defects))
    with (
        benchmark_server(app=benchmark.admin) as admin,
        benchmark_server(app=benchmark.app) as site,
    ):
        yield site, admin


def gateway(origin: str, tmp_path: Path, attempt: int) -> Gateway:
    return Gateway(
        Scope(origin=origin),
        job_id=JOB,
        attempt=attempt,
        artifacts=tmp_path,
        secrets={"qa_password": "demo-password"},
    )


def test_catalog_has_twelve_defects_each_with_one_oracle():
    assert len(DEFECTS) == 12
    assert {d.journey for d in DEFECTS.values()} == {"login", "search", "cart"}
    assert sorted(d.oracle for d in DEFECTS.values()) == sorted(ORACLES)


def test_unknown_defect_is_rejected():
    with pytest.raises(ValueError):
        create_shop(frozenset({"cart.not_a_defect"}))


async def test_clean_shop_passes_every_oracle(tmp_path):
    with shop() as (site, _):
        for attempt, oracle in enumerate(sorted(ORACLES), start=1):
            async with gateway(site, tmp_path, attempt) as browser:
                verdict = await run_oracle(oracle, browser)
            assert verdict.status == "pass", (oracle, verdict)


@pytest.mark.parametrize("defect", sorted(DEFECTS))
async def test_each_defect_fails_its_own_oracle(tmp_path, defect):
    with shop(defect) as (site, _):
        async with gateway(site, tmp_path, 1) as browser:
            verdict = await run_oracle(DEFECTS[defect].oracle, browser)
    assert verdict.status == "fail", verdict
    assert verdict.expected != verdict.observed


async def test_reset_restores_fresh_state(tmp_path):
    with shop() as (site, admin):
        async with gateway(site, tmp_path, 1) as browser:
            await browser.perform(ActionRequest(kind="navigate", path="/search?q=mug"))
            await browser.perform(
                ActionRequest(kind="click", locator=Locator(role="button", name="Add Ceramic Mug"))
            )
            before = await browser.perform(ActionRequest(kind="observe"))
            assert "Items: 1" in before.text
            response = httpx.post(f"{admin}/reset")
            assert response.status_code == 200
            assert response.json() == {"carts": 0, "sessions": 0}
            await browser.perform(ActionRequest(kind="navigate", path="/cart"))
            after = await browser.perform(ActionRequest(kind="observe"))
    assert "Your cart is empty" in after.text


def test_admin_routes_are_not_on_the_shop_port():
    with shop() as (site, admin):
        assert httpx.post(f"{site}/reset").status_code in {404, 405}
        assert httpx.get(f"{site}/__bench/reset").status_code == 404
        assert httpx.get(f"{admin}/reset").status_code == 405


async def test_checkout_never_purchases(tmp_path):
    with shop() as (site, _):
        assert "disabled" in httpx.post(f"{site}/checkout").text.lower()
        async with gateway(site, tmp_path, 1) as browser:
            await browser.perform(ActionRequest(kind="navigate", path="/search?q=mug"))
            await browser.perform(
                ActionRequest(kind="click", locator=Locator(role="button", name="Add Ceramic Mug"))
            )
            result = await browser.perform(
                ActionRequest(kind="click", locator=Locator(role="button", name="Place order"))
            )
    assert result.outcome == "blocked" and result.reason == "destructive_control"


def write_manifest(path: Path, **overrides: object) -> Path:
    data: dict[str, object] = {
        "version": 1,
        "scenarios": [
            {"id": "clean-1", "defects": []},
            {"id": "cart-1", "defects": ["cart.total_ignores_quantity"]},
        ],
    }
    data.update(overrides)
    path.write_text(json.dumps(data))
    return path


def test_manifest_loads_outside_the_repo_and_hashes_stably(tmp_path):
    path = write_manifest(tmp_path / "manifest.json")
    manifest = load_manifest(path)
    assert [s.id for s in manifest.scenarios] == ["clean-1", "cart-1"]
    assert manifest.oracle_for("cart.total_ignores_quantity") == "cart.total_reflects_quantity"
    assert manifest_hash(path) == manifest_hash(path)
    assert len(manifest_hash(path)) == 64


def test_manifest_inside_the_repo_is_refused():
    repo_path = Path(__file__).resolve().parents[2] / "benchmark" / "manifest.json"
    with pytest.raises(ManifestError, match="inside_repository"):
        load_manifest(repo_path)


@pytest.mark.parametrize(
    "scenarios",
    [
        [{"id": "x", "defects": ["cart.unknown"]}],
        [{"id": "x", "defects": []}, {"id": "x", "defects": []}],
        [],
    ],
)
def test_invalid_manifests_are_refused(tmp_path, scenarios):
    path = write_manifest(tmp_path / "manifest.json", scenarios=scenarios)
    with pytest.raises(ManifestError):
        load_manifest(path)
