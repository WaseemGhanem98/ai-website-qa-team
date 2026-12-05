"""The matched AI-model evaluation command.

The dry-run test drives real Chromium, the shop, the verifier and the gate with a mocked
provider (httpx.MockTransport). Nothing reaches the network and nothing is paid.
"""

import json

import pytest

from benchmark.shop.manifest import Manifest, Scenario
from scripts import run_model_eval

SEEDED = "cart.total_ignores_quantity"


def _manifest(tmp_path):
    path = tmp_path / "public.json"
    path.write_text(
        Manifest(
            version=1,
            scenarios=(
                Scenario(id="public-clean", defects=()),
                Scenario(id="public-cart", defects=(SEEDED,)),
            ),
        ).model_dump_json()
    )
    return path


def test_the_dry_run_scores_both_arms_with_a_mock_model(tmp_path, capsys):
    out = tmp_path / "out"
    code = run_model_eval.main(
        [str(_manifest(tmp_path)), str(out), "--dry-run", "--seed", "5", "--repetitions", "1"]
    )
    printed, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(printed)
    assert summary["mode"] == "offline_fixture"
    assert summary["provider"] == "mock"
    assert set(summary["arms"]) == {"agents-1", "agents-3"}
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (2, 2)
        assert (arm["detected"], arm["eligible"]) == (1, 1)
        assert arm["clean_with_verified_false_positive"] == 0
        # The mock reports a cart bug on both shops: one true, one a false alarm the gate drops.
        assert arm["seeded_journeys"] == {"journeys": 1, "with_candidate": 1}
        assert arm["unseeded_journeys"] == {"journeys": 5, "with_candidate": 1}
        assert arm["per_defect"] == {SEEDED: {"detected": 1, "trials": 1}}
        assert arm["journey_failures"] == {}
        assert arm["cost_microusd"] > 0  # mock usage, settled in the dry-run ledger
    assert summary["paired_seeded"] == {
        "both": 1,
        "only_agents_1": 0,
        "only_agents_3": 0,
        "neither": 0,
    }
    # Scenario identities stay in trusted memory; claims go only to the private output.
    assert "public-clean" not in printed and "public-cart" not in printed
    (claims,) = out.glob("*/claims.json")
    assert json.loads(claims.read_text())


def test_a_paid_run_needs_a_key_file(tmp_path):
    with pytest.raises(SystemExit, match="key_file_missing"):
        run_model_eval.main(
            [
                str(_manifest(tmp_path)),
                str(tmp_path / "out"),
                "--key-file",
                str(tmp_path / "absent"),
                "--ledger",
                str(tmp_path / "ledger.sqlite3"),
                "--run-cap-usd",
                "1.00",
            ]
        )
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("cap", ["0", "-1", "15.01", "20.00", "nan"])
def test_the_run_cap_must_be_positive_and_bounded(tmp_path, cap):
    with pytest.raises(SystemExit):
        run_model_eval.main(
            [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--run-cap-usd", cap]
        )


def test_outputs_inside_the_repository_are_refused(tmp_path):
    from benchmark.shop.manifest import REPOSITORY

    with pytest.raises(SystemExit, match="output_inside_repository"):
        run_model_eval.main([str(_manifest(tmp_path)), str(REPOSITORY / "var" / "x"), "--dry-run"])


def test_matched_pairs_count_discordant_detections_and_an_exact_p_value():
    pairs = [(True, True)] * 5 + [(True, False)] * 6 + [(False, True)] * 1 + [(False, False)] * 2
    counts = run_model_eval.paired(pairs)
    assert counts == {"both": 5, "only_agents_1": 6, "only_agents_3": 1, "neither": 2}
    # Two-sided exact McNemar on 6 vs 1 discordant pairs: 2 * P(X <= 1), X ~ Bin(7, 1/2).
    assert run_model_eval.mcnemar_exact(6, 1) == pytest.approx(2 * 8 / 128)
    assert run_model_eval.mcnemar_exact(0, 0) == 1.0


def test_widths_five_and_seven_rotate_specialists_and_one_and_three_keep_their_layout(
    tmp_path,
):
    manifest = _manifest(tmp_path)
    wide = run_model_eval.experiment(manifest, (5, 7), repetitions=1, seed=5, live=False)
    assert wide.arms.widths == (5, 7)
    assert (wide.rotate_specialists, wide.specialize_three) == (True, False)
    narrow = run_model_eval.experiment(manifest, (1, 3), repetitions=1, seed=5, live=False)
    assert narrow.arms.widths == (1, 3)
    assert (narrow.rotate_specialists, narrow.specialize_three) == (False, True)


@pytest.mark.parametrize("widths", ["3,5", "5", "1,3,5", "7,5", "x"])
def test_only_the_two_preregistered_width_pairs_are_accepted(tmp_path, widths):
    with pytest.raises(SystemExit):
        run_model_eval.main(
            [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--widths", widths]
        )
    assert not (tmp_path / "out").exists()


def test_matched_pairs_are_named_after_the_widths_compared():
    counts = run_model_eval.paired([(True, False), (False, True)], widths=(5, 7))
    assert counts == {"both": 0, "only_agents_5": 1, "only_agents_7": 1, "neither": 0}


def test_the_dry_run_at_widths_five_and_seven_counts_a_duplicate_finding_once(tmp_path, capsys):
    manifest = tmp_path / "seeded.json"
    manifest.write_text(
        Manifest(
            version=1, scenarios=(Scenario(id="public-cart", defects=(SEEDED,)),)
        ).model_dump_json()
    )
    code = run_model_eval.main(
        [str(manifest), str(tmp_path / "out"), "--dry-run", "--seed", "5", "--widths", "5,7"]
    )
    printed, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(printed)
    assert summary["label"] == "AI model detector, matched widths 5 and 7, journey-level credit"
    five, seven = summary["arms"]["agents-5"], summary["arms"]["agents-7"]
    for arm in (five, seven):
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (1, 1)
        assert (arm["detected"], arm["eligible"]) == (1, 1)
    # Width five has one Cart specialist; width seven has two, and both find the bug.
    assert five["seeded_journeys"] == {"journeys": 1, "with_candidate": 1}
    assert seven["seeded_journeys"] == {"journeys": 2, "with_candidate": 2}
    assert five["unseeded_journeys"] == {"journeys": 4, "with_candidate": 0}
    assert seven["unseeded_journeys"] == {"journeys": 5, "with_candidate": 0}
    assert (five["duplicate_verified_findings"], seven["duplicate_verified_findings"]) == (0, 1)
    assert summary["paired_seeded"] == {
        "both": 1,
        "only_agents_5": 0,
        "only_agents_7": 0,
        "neither": 0,
    }


def test_every_wide_worker_gets_a_whole_journeys_ceilings_and_the_trial_keeps_its_cost(
    tmp_path,
):
    # The pilot found that splitting three journeys' action ceiling seven ways left each
    # worker 27 actions, below a Login or Cart journey's 28 to 32, and the runner then
    # discarded the finished work. The trials are matched on dollars; the action and token
    # ceilings stay what the 1-vs-3 design meant them to be, never binding.
    journey = run_model_eval._JOURNEY
    manifest = _manifest(tmp_path)
    wide = run_model_eval.experiment(manifest, (5, 7), repetitions=1, seed=5, live=False)
    for width in (5, 7):
        shares = [wide.budget.share(slot, width) for slot in range(width)]
        for share in shares:
            assert share.actions >= journey["actions"]
            assert share.input_tokens >= journey["input"]
            assert share.output_tokens >= journey["output"]
        assert sum(s.cost_microusd for s in shares) == run_model_eval.BUDGET.cost_microusd
        assert wide.budget.seconds == run_model_eval.BUDGET.seconds
    narrow = run_model_eval.experiment(manifest, (1, 3), repetitions=1, seed=5, live=False)
    assert narrow.budget == run_model_eval.BUDGET


def test_isolated_mode_is_refused_where_bubblewrap_cannot_run(tmp_path, monkeypatch):
    monkeypatch.setattr(run_model_eval, "detector_sandbox_available", lambda: False)
    with pytest.raises(SystemExit, match="isolated_sandbox_unavailable"):
        run_model_eval.main(
            [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--isolated"]
        )
    assert not (tmp_path / "out").exists()


def _paid(tmp_path, monkeypatch, *extra):
    """A paid run's command line, with evaluate() stubbed: nothing is sent or paid."""
    from tests.harnesses.test_live_model import key_file

    captured: dict = {}

    async def evaluate(manifest, output, **kwargs):
        captured.update(kwargs)
        return {"stubbed": True}

    monkeypatch.setattr(run_model_eval, "detector_sandbox_available", lambda: True)
    monkeypatch.setattr(run_model_eval, "evaluate", evaluate)
    key = key_file(tmp_path)
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--key-file", str(key)]
    arguments += ["--ledger", str(tmp_path / "ledger.sqlite3"), "--run-cap-usd", "1.00", *extra]
    assert run_model_eval.main(arguments) == 0
    return captured, key


def test_a_paid_isolated_run_gives_its_workers_a_broker_and_never_the_key_file(
    tmp_path, monkeypatch
):
    from src.control_plane.isolated_team import IsolatedEvaluationWorker
    from src.control_plane.store import Store
    from src.evaluation.model_session import Isolated

    captured, key = _paid(tmp_path, monkeypatch, "--isolated")
    assert (captured["isolated"], captured["live"]) == (True, True)
    factory = captured["worker"]
    assert isinstance(factory, Isolated)
    worker = factory.build(
        Store(str(tmp_path / "queue.sqlite3")),
        "http://127.0.0.1:8001",
        tmp_path / "detector",
        str(tmp_path / "ledger.sqlite3"),
        120_000,
        1_000_000,
    )
    assert isinstance(worker, IsolatedEvaluationWorker)
    assert worker.config == {}
    assert str(key) not in repr(vars(worker))  # the key file path; the launch tests cover the key


def test_without_isolated_a_paid_run_keeps_the_process_worker(tmp_path, monkeypatch):
    from src.control_plane.process_worker import ProcessWorker

    captured, key = _paid(tmp_path, monkeypatch)
    assert (captured["isolated"], captured["live"]) == (False, True)
    worker = captured["worker"](
        "http://127.0.0.1:8001", tmp_path / "detector", str(tmp_path / "l"), 1, 1
    )
    assert isinstance(worker, ProcessWorker)
    assert worker.factory == "src.harnesses.live_shop:live_factory"
    assert worker.config["key_file"] == str(key.resolve())


def test_an_isolated_experiment_says_so(tmp_path):
    manifest = _manifest(tmp_path)
    isolated = run_model_eval.experiment(
        manifest, (1, 3), repetitions=1, seed=5, live=False, isolated=True
    )
    assert isolated.isolated is True
    default = run_model_eval.experiment(manifest, (1, 3), repetitions=1, seed=5, live=False)
    assert default.isolated is False


def test_the_dry_run_can_credit_on_replayed_assertions(tmp_path, capsys):
    base = [str(_manifest(tmp_path)), "--dry-run", "--seed", "5"]
    assert run_model_eval.main([base[0], str(tmp_path / "a"), *base[1:]]) == 0
    oracle = json.loads(capsys.readouterr()[0])
    code = run_model_eval.main(
        [base[0], str(tmp_path / "b"), *base[1:], "--credit-basis", "replay_assertion"]
    )
    summary = json.loads(capsys.readouterr()[0])
    assert code == 0
    assert (oracle["credit_basis"], summary["credit_basis"]) == (
        "journey_oracle",
        "replay_assertion",
    )
    assert "assertion-level credit" in summary["label"]
    assert summary["configuration_sha256"] != oracle["configuration_sha256"]
    assert summary["halted"] is None
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (2, 2)
        # The mock commits its Cart finding to the property the seeded defect breaks.
        assert (arm["detected"], arm["eligible"]) == (1, 1)
        assert arm["clean_with_verified_false_positive"] == 0


def test_isolated_mode_refuses_assertion_credit(tmp_path, monkeypatch):
    monkeypatch.setattr(run_model_eval, "detector_sandbox_available", lambda: True)
    with pytest.raises(SystemExit, match="isolated_replay_assertion_unsupported"):
        run_model_eval.main(
            [
                str(_manifest(tmp_path)),
                str(tmp_path / "out"),
                "--dry-run",
                "--isolated",
                "--credit-basis",
                "replay_assertion",
            ]
        )
    assert not (tmp_path / "out").exists()


async def test_evaluate_itself_refuses_isolated_assertion_credit(tmp_path):
    with pytest.raises(ValueError, match="isolated_replay_assertion_unsupported"):
        await run_model_eval.evaluate(
            _manifest(tmp_path),
            tmp_path / "out",
            repetitions=1,
            seed=1,
            ledger=tmp_path / "ledger.sqlite3",
            run_cap_microusd=1_000_000,
            worker=run_model_eval._mock_worker(tmp_path / "key"),
            live=False,
            isolated=True,
            credit_basis="replay_assertion",
        )


def test_a_paid_run_on_assertion_credit_tells_its_worker(tmp_path, monkeypatch):
    captured, _ = _paid(tmp_path, monkeypatch, "--credit-basis", "replay_assertion")
    worker = captured["worker"]("http://127.0.0.1:8001", tmp_path / "d", str(tmp_path / "l"), 1, 1)
    assert worker.config["credit_basis"] == "replay_assertion"
    assert captured["credit_basis"] == "replay_assertion"


def test_a_run_cap_too_small_for_one_call_halts_before_scoring_anything(tmp_path, capsys):
    code = run_model_eval.main(
        [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--run-cap-usd", "0.01"]
    )
    summary = json.loads(capsys.readouterr()[0])
    assert code == 2
    assert summary["halted"] == {"reason": "spend_cap", "match_group": 1}
    assert summary["label"].startswith("HALTED at the run's spend cap")
    for arm in summary["arms"].values():
        assert arm["attempted_trials"] == 0
        assert arm["voided_trials"] + arm["not_run_trials"] == 2
        assert arm["detected"] == 0
