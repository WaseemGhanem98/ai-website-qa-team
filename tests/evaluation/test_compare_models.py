"""Comparing finished runs of different models on matched trials. Synthetic runs only."""

import json

import pytest

from scripts.compare_models import compare, holm, list_price_usd

IDS = {"luna": "gpt-6-luna", "mini": "gpt-5.4-mini-2026-03-17"}


def _run(root, model, found, **changes):
    """One run: four match groups, the first three seeded, in both arms."""
    run = root / model
    run.mkdir()
    arms = {}
    for arm in ("agents-1", "agents-3"):
        for group in range(1, 5):
            seeded = group < 4
            trial = {
                "arm": arm,
                "match_group": group,
                "reliable": True,
                "assigned_recall": {
                    "eligible": int(seeded),
                    "detected": int(seeded and (arm, group) in found),
                },
                "workers": [{"input_tokens": 1_000_000, "output_tokens": 100_000}],
            }
            (run / f"trial-{arm}-{group}.json").write_text(json.dumps(trial))
        arms[arm] = {
            "per_defect": {
                "cart.not_persisted": {"detected": 1, "trials": 1},
                "search.case_sensitive": {"detected": 0, "trials": 1},
            },
            "cost_microusd": 10,
            "uncertain_microusd": 5,
        }
    analysis = {
        "model": IDS[model],
        "mode": "live_model",
        "seed": 7,
        "repetitions": 1,
        "manifest_sha256": "m",
        "credit_basis": "journey_oracle",
        "pins": {"git_commit": "c", "git_dirty": False, "plans_sha256": "p"},
        "halted": None,
        "arms": arms,
        **changes,
    }
    (run / "analysis.json").write_text(json.dumps(analysis))
    return run


def test_models_are_compared_on_matched_seeded_trials(tmp_path):
    mini = _run(tmp_path, "mini", {("agents-1", 1), ("agents-3", 1), ("agents-3", 2)})
    luna = _run(tmp_path, "luna", {("agents-1", 1), ("agents-1", 2), ("agents-1", 3)})
    result = compare(mini, [luna])
    (row,) = result["comparisons"]
    assert row["model"] == "gpt-6-luna"
    # Six seeded pairs: one found by both, two by Luna only, two by mini only, one by neither.
    assert (row["both"], row["only_model"], row["only_baseline"], row["neither"]) == (1, 2, 2, 1)
    assert row["mcnemar_exact_p"] == 1.0
    arm = result["models"]["gpt-6-luna"]["arms"]["agents-1"]
    assert arm["found_in_every_repetition"] == ["cart.not_persisted"]
    # 4 trials x (1M input + 0.1M output) at 0.10 / 0.50 per million.
    assert arm["list_price_usd"] == pytest.approx(0.60)


@pytest.mark.parametrize(
    "changes",
    [
        {"seed": 8},
        {"manifest_sha256": "other"},
        {"credit_basis": "replay_assertion"},
        {"pins": {"git_commit": "c", "git_dirty": False, "plans_sha256": "other"}},
        {"mode": "offline_fixture"},
    ],
)
def test_runs_that_do_not_match_are_refused(tmp_path, changes):
    mini = _run(tmp_path, "mini", set())
    luna = _run(tmp_path, "luna", set(), **changes)
    with pytest.raises(ValueError, match="runs_do_not_match"):
        compare(mini, [luna])


def test_a_halted_run_is_paired_only_on_the_trials_both_have(tmp_path):
    mini = _run(tmp_path, "mini", set())
    luna = _run(tmp_path, "luna", set(), halted={"rule": "R1"})
    (luna / "trial-agents-3-3.json").unlink()
    (row,) = compare(mini, [luna])["comparisons"]
    assert row["neither"] == 5


def test_holm_steps_down_and_never_exceeds_one():
    assert holm([0.01, 0.04]) == [0.02, 0.04]
    assert holm([0.04, 0.03]) == [0.06, 0.06]
    assert holm([0.9, 0.8]) == [1.0, 1.0]


def test_list_prices_are_per_million_tokens():
    assert list_price_usd("gpt-5.4-nano-2026-03-17", 1_000_000, 1_000_000) == pytest.approx(1.45)
