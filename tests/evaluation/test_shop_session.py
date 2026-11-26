from benchmark.shop.manifest import Manifest, Scenario
from src.evaluation.runner import Arms, Budget, Experiment, run_experiment
from src.evaluation.shop_session import baseline_shop
from tests.evaluation.test_runner import fixture_report


async def test_real_shop_baseline_scores_clean_and_seeded_independent_trials(tmp_path):
    manifest = tmp_path / "public-fixtures.json"
    manifest.write_text(
        Manifest(
            version=1,
            scenarios=(
                Scenario(id="public-clean", defects=()),
                Scenario(id="public-cart", defects=("cart.total_ignores_quantity",)),
            ),
        ).model_dump_json()
    )
    plan = Experiment(
        manifest=manifest,
        journeys=("cart",),
        repetitions=1,
        seed=17,
        budget=Budget(60, 0, 0, 0, 60),
        provider="offline",
        model="deterministic-shop-baseline",
        configuration={"arm": "deterministic_baseline"},
        arms=Arms(widths=(1,)),
    )
    run = await run_experiment(plan, baseline_shop(tmp_path / "scratch"), tmp_path / "results")
    arm = run["arms"]["agents-1"]
    assert arm["reliable_trials"] == 2
    assert (arm["metrics"]["detected"], arm["metrics"]["eligible"]) == (1, 1)
    assert (arm["metrics"]["clean_with_false_positive"], arm["metrics"]["clean_scenarios"]) == (
        0,
        1,
    )
    assert arm["metrics"]["credit_basis"] == "journey_oracle"
    assert arm["cost_microusd"] == 0
    assert not list((tmp_path / "scratch").glob("*"))


def test_pipeline_does_not_import_evaluation():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import scripts.demo_pipeline, sys; "
            "assert not any(k.startswith('src.evaluation') for k in sys.modules)",
        ],
        check=True,
        timeout=15,
    )


async def test_specialized_receipts_preserve_journeys_budgets_and_verdict(tmp_path):
    from contextlib import asynccontextmanager

    from src.evaluation.runner import WorkerReceipt

    manifest = tmp_path / "public-clean.json"
    manifest.write_text(
        Manifest(version=1, scenarios=(Scenario(id="clean", defects=()),)).model_dump_json()
    )
    seen, verdicts = [], []

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            seen.append((task.journeys, task.budget.actions))
            # A minimal clean journey-oracle report, with an explicit scripted provenance.
            return WorkerReceipt(
                "completed",
                objectives=task.journeys,
                reports=(fixture_report(verified=False),),
                detector_label="scripted, knows expected values",
            )

        yield execute

    plan = Experiment(
        manifest,
        ("login", "search", "cart"),
        1,
        2,
        Budget(180, 0, 0, 0, 30),
        "offline",
        "scripted-team",
        {},
        Arms(widths=(1, 3)),
        specialize_three=True,
    )
    run = await run_experiment(plan, prepare, tmp_path / "results", on_trial=verdicts.append)
    assert sorted(seen) == [
        (("cart",), 60),
        (("login",), 60),
        (("login", "search", "cart"), 180),
        (("search",), 60),
    ]
    assert len(verdicts) == 2 and all(v.reliable and v.scenario_id == "clean" for v in verdicts)
    assert {v.arm for v in verdicts} == {"agents-1", "agents-3"}
    assert run["arms"]["agents-3"]["reliable_trials"] == 1

    import json

    for path in (tmp_path / "results" / run["run_id"]).glob("trial-*.json"):
        rows = json.loads(path.read_text())["workers"]
        assert all(row["detector_label"] == "scripted, knows expected values" for row in rows)


def test_unapproved_specialist_widths_are_refused(tmp_path):
    import pytest

    for width in (5, 7):
        with pytest.raises(ValueError, match="unapproved_specialist_layout"):
            Experiment(
                tmp_path / "unused",
                ("login", "search", "cart"),
                1,
                2,
                Budget(180, 0, 0, 0, 30),
                "offline",
                "scripted-team",
                {},
                Arms(widths=(width,)),
                specialize_three=True,
            )


async def test_real_shop_width_three_scripted_team_plumbing(tmp_path):
    from importlib.util import find_spec

    import pytest

    if find_spec("src.harnesses.scripted_shop") is None:
        pytest.skip("requires the reviewed scripted worker from PR #53")
    from src.evaluation.shop_session import scripted_shop

    manifest = tmp_path / "public-cart.json"
    manifest.write_text(
        Manifest(
            version=1,
            scenarios=(
                Scenario(id="public-cart", defects=("cart.total_ignores_quantity",)),
                Scenario(id="public-clean", defects=()),
            ),
        ).model_dump_json()
    )
    plan = Experiment(
        manifest,
        ("login", "search", "cart"),
        1,
        17,
        Budget(180, 0, 0, 0, 60),
        "offline",
        "scripted-team",
        {"purpose": "harness_plumbing"},
        Arms(widths=(1, 3)),
        specialize_three=True,
    )
    run = await run_experiment(plan, scripted_shop(tmp_path / "scratch"), tmp_path / "results")
    for name in ("agents-1", "agents-3"):
        arm = run["arms"][name]
        assert arm["reliable_trials"] == 2
        assert (arm["metrics"]["detected"], arm["metrics"]["eligible"]) == (1, 1)
        assert (arm["metrics"]["clean_with_false_positive"], arm["metrics"]["clean_scenarios"]) == (
            0,
            1,
        )
        assert arm["cost_microusd"] == 0
