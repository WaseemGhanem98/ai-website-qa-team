"""How the API, web runner and launcher select the local Oscar shop. No Oscar needed here.

The live runs that start Oscar are in tests/integration/test_oscar_live.py and
tests/integration/test_oscar_launcher.py.
"""

import pytest
from fastapi.testclient import TestClient

from benchmark.oscar.controls import OSCAR_CONTROLS
from frontend.web.app import _job_summary, _readable_steps
from scripts import run_web, start_local
from src.api.app import create_app

ORIGIN = "http://127.0.0.1:8011"


def _api(tmp_path):
    return create_app(
        str(tmp_path / "api.sqlite3"),
        auto_dispatch=False,
        benchmark_url=ORIGIN,
        benchmark="oscar",
        artifacts=tmp_path / "artifacts",
    )


def _job(journey: str) -> dict[str, object]:
    return {"target_url": ORIGIN, "authorized": True, "journey": journey}


def test_the_api_runs_the_oscar_detector_on_search_and_the_cart(tmp_path):
    app = _api(tmp_path)
    workers = list(app.state.plane.workers.values())
    assert [w.factory for w in workers] == ["benchmark.oscar.detector:baseline_factory"]
    with TestClient(app) as client:
        # Signing in would need Oscar's /accounts/ pages, which the scope denies.
        refused = client.post("/jobs", json=_job("login"))
        assert refused.status_code == 422
        assert refused.json()["detail"] == "The Oscar shop supports the search and cart journeys"
        for journey in ("search", "cart"):
            created = client.post("/jobs", json=_job(journey))
            assert created.status_code == 201
            # Verification is configured (409: not yet), unlike the login fixture (501).
            assert client.get(f"/jobs/{created.json()['id']}/report").status_code == 409


def test_the_scripted_team_is_not_offered_for_oscar(tmp_path):
    with pytest.raises(ValueError, match="invalid_shop_detector"):
        create_app(
            str(tmp_path / "api.sqlite3"),
            auto_dispatch=False,
            benchmark_url=ORIGIN,
            benchmark="oscar",
            shop_detector="scripted-team",
        )


def test_the_web_offers_search_and_the_cart_for_oscar():
    args = run_web._parse([], {"QA_BENCHMARK_KIND": "oscar"})
    assert args.journeys == ("search", "cart")
    assert run_web.site_controls("oscar") is OSCAR_CONTROLS


def test_steps_are_written_out_with_the_site_s_own_controls():
    steps = _readable_steps("cart", ["open_cart", "apply_coupon"], OSCAR_CONTROLS)
    assert steps == [
        "Navigate to /basket/",
        'Fill textbox "Code *" with "SAVE10"',
        'Click button "Add coupon"',
    ]
    assert _readable_steps("search", ["open_catalogue", "search_mug"], OSCAR_CONTROLS) == [
        "Navigate to /catalogue/",
        'Fill textbox "Search" with "mug"',
        'Click button "Search"',
    ]


def test_the_launcher_serves_oscar_without_the_admin_port():
    args = start_local._args(["--site", "oscar"])
    assert args.site == "oscar"
    assert set(start_local._health("oscar")) == {"api", "shop", "web"}
    assert set(start_local._health("shop")) == {"api", "shop", "admin", "web"}


def test_the_launcher_refuses_to_seed_a_defect_into_oscar(capsys):
    with pytest.raises(SystemExit):
        start_local._args(["--site", "oscar", "--seed-cart"])
    assert "--seed-cart only applies to the benchmark shop" in capsys.readouterr().err


def test_setup_installs_only_pinned_packages_into_var_oscar(tmp_path):
    from scripts import setup_oscar

    steps = setup_oscar.commands(tmp_path)
    venv, install, migrate, seed = steps
    assert venv[-1] == str(tmp_path / ".venv")
    assert install[install.index("-r") + 1].endswith("benchmark/oscar_site/requirements.txt")
    assert str(tmp_path / ".venv" / "bin" / "python") in install
    assert migrate[0] == seed[0] == str(tmp_path / ".venv" / "bin" / "python")
    assert seed[-1] == "benchmark.oscar_site.seed"
    pins = [
        line
        for line in setup_oscar.REQUIREMENTS.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert pins and all("==" in line for line in pins)


def test_job_pages_name_the_oscar_shop_instead_of_the_benchmark():
    assert run_web.site_name("oscar") == "Local Django Oscar shop (open source, unmodified)"
    assert run_web.site_name("shop") == "Offline benchmark"
    job = {"id": "a" * 32, "request": {"target_url": ORIGIN}, "trace": []}
    page = _job_summary(job, None, "completed", run_web.site_name("oscar"))  # type: ignore[arg-type]
    assert "Local Django Oscar shop (open source, unmodified) · scripted detector" in page
    assert "Offline benchmark" not in page
