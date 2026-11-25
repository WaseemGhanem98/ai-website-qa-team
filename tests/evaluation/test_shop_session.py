from benchmark.shop.manifest import Manifest, Scenario
from src.evaluation.runner import Arms, Budget, Experiment, run_experiment
from src.evaluation.shop_session import baseline_shop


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
