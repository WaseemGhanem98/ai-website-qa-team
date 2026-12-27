"""The matched AI-model evaluation command.

The dry-run test drives real Chromium, the shop, the verifier and the gate with a mocked
provider (httpx.MockTransport). Nothing reaches the network and nothing is paid.
"""

import asyncio
import json

import pytest

from benchmark.shop.manifest import Manifest, Scenario
from scripts import run_model_eval
from src.control_plane.models import JobRequest
from src.control_plane.store import Store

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


@pytest.mark.parametrize("basis", ["journey_oracle", "replay_assertion"])
def test_the_mock_cites_only_evidence_it_has_when_a_control_finds_nothing(tmp_path, capsys, basis):
    # With the last search result dropped, Cart's find_ceramic_mug finds nothing and the
    # controls after it come back without evidence. The mock must not cite one of those.
    path = tmp_path / "dropped.json"
    path.write_text(
        Manifest(
            version=1, scenarios=(Scenario(id="dropped", defects=("search.drops_last_result",)),)
        ).model_dump_json()
    )
    code = run_model_eval.main(
        [str(path), str(tmp_path / "out"), "--dry-run", "--seed", "5", "--credit-basis", basis]
    )
    summary = json.loads(capsys.readouterr()[0])
    assert code == 0
    for arm in summary["arms"].values():
        assert arm["journey_failures"] == {}
        assert arm["attempted_trials"] == arm["reliable_trials"] == 1


def test_the_mock_script_is_unchanged_while_every_action_has_evidence():
    import httpx

    listed = True

    def output(action, evidence=True):
        page = '- row "Ceramic Mug $12.00 2"' if listed else "Nothing found"
        body = {"action_id": action, "untrusted_observation": page, "has_evidence": evidence}
        return {"type": "function_call_output", "call_id": f"c{action}", "output": json.dumps(body)}

    def call(action):
        return {"type": "function_call", "call_id": f"c{action}", "name": "activate"}

    def reply(transport, done, evidence, journey="cart"):
        items = [{"role": "user", "content": run_model_eval.TEST_PLANS[journey]}]
        for action in range(1, done + 1):
            items += [call(action), output(action, evidence.get(action, True))]
        request = httpx.Request(
            "POST", "http://mock/v1/responses", json={"model": "m", "input": items}
        )
        (item,) = transport.handle_request(request).json()["output"]
        return item["name"], json.loads(item["arguments"])

    plain = run_model_eval._mock_provider()
    assert reply(plain, 1, {}) == ("activate", {"control": "add_ceramic_mug"})
    assert reply(plain, 3, {}) == ("report", {"outcome": "bug_candidate", "evidence_action": 3})
    # The first action without evidence ends the script, citing the last one with evidence.
    assert reply(plain, 2, {2: False}) == (
        "report",
        {"outcome": "bug_candidate", "evidence_action": 1},
    )
    replay = run_model_eval._mock_provider("replay_assertion")
    assert reply(replay, 3, {})[1]["evidence_action"] == 3
    # On replay credit the same rule, if the cited page lists the item the assertion names.
    listed = True
    name, arguments = reply(replay, 2, {2: False})
    assert (name, arguments["evidence_action"]) == ("report_assertion", 1)
    # If it does not, no assertion about the item can stand, so the mock reports a pass.
    listed = False
    assert reply(replay, 2, {2: False}) == ("report", {"outcome": "passed", "evidence_action": 1})

    # Login and Search are offered properties too: their early stop must be an assertion the
    # harness accepts, on a property of that journey that takes no operands.
    from src.harnesses.agent import parse_report
    from src.harnesses.live_shop import property_offers

    name, arguments = reply(replay, 2, {2: False}, "login")
    assert (name, arguments["evidence_action"]) == ("report_assertion", 1)
    report, assertion = parse_report(name, arguments, property_offers("login"))
    assert (report.outcome, report.evidence_action) == ("bug_candidate", 1)
    assert assertion is not None and (assertion.item, assertion.quantity) == (None, None)
    assert reply(plain, 2, {2: False}, "login") == (
        "report",
        {"outcome": "bug_candidate", "evidence_action": 1},
    )

    # With no action evidenced yet there is nothing a report could cite: the script goes on.
    for transport in (plain, replay):
        assert reply(transport, 1, {1: False}) == ("activate", {"control": "add_ceramic_mug"})
        assert reply(transport, 1, {1: False}, "login") == (
            "activate",
            {"control": "enter_username"},
        )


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


@pytest.mark.parametrize("dry_run", [True, False])
def test_an_isolated_run_on_assertion_credit_gives_its_broker_the_properties(
    tmp_path, monkeypatch, dry_run
):
    from src.control_plane.models import JobRequest
    from src.evaluation.model_session import Isolated
    from src.harnesses.live_shop import property_offers

    if dry_run:
        captured: dict[str, object] = {}

        async def evaluate(manifest, output, **kwargs):
            captured.update(kwargs)
            return {"stubbed": True}

        monkeypatch.setattr(run_model_eval, "detector_sandbox_available", lambda: True)
        monkeypatch.setattr(run_model_eval, "evaluate", evaluate)
        arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run"]
        arguments += ["--isolated", "--credit-basis", "replay_assertion"]
        assert run_model_eval.main(arguments) == 0
    else:
        captured, _ = _paid(
            tmp_path, monkeypatch, "--isolated", "--credit-basis", "replay_assertion"
        )
    assert (captured["isolated"], captured["credit_basis"]) == (True, "replay_assertion")
    factory = captured["worker"]
    assert isinstance(factory, Isolated) and factory.credit_basis == "replay_assertion"
    origin = "http://127.0.0.1:8001"
    store = Store(str(tmp_path / "queue.sqlite3"))
    worker = factory.build(store, origin, tmp_path / "d", str(tmp_path / "l"), 1, 1)
    for journey in ("login", "search", "cart"):
        job = store.create(
            JobRequest(target_url=origin, authorized=True, journey=journey, timeout_seconds=120)
        ).model_copy(update={"attempt": 1})  # as the worker sees it once claimed
        assert worker._journey(job).assertions == property_offers(journey)


async def test_evaluate_credits_isolated_assertions(tmp_path):
    # The isolated worker with its sandboxed process run in this process (macOS has no
    # bubblewrap); tests/integration/test_isolated_model_eval.py runs it sandboxed on Linux.
    from src.control_plane.budget import BudgetLedger
    from src.evaluation.model_session import Isolated
    from src.harnesses.live_openai import LiveOpenAIModel
    from tests.harnesses.test_live_model import key_file
    from tests.integration.test_isolated_eval_worker import InProcessWorker

    model = LiveOpenAIModel(
        key_file(tmp_path), transport=run_model_eval._mock_provider("replay_assertion")
    )

    def build(store, origin, artifacts, ledger, job_cap, run_cap):
        return InProcessWorker(
            store=store,
            ledger=BudgetLedger(ledger),
            origin=origin,
            artifacts=artifacts,
            model=model,
            job_cap=job_cap,
            run_cap=run_cap,
            credit_basis="replay_assertion",
        )

    summary = await run_model_eval.evaluate(
        _manifest(tmp_path),
        tmp_path / "out",
        repetitions=1,
        seed=5,
        ledger=tmp_path / "ledger.sqlite3",
        run_cap_microusd=1_000_000,
        worker=Isolated(build, credit_basis="replay_assertion"),
        live=False,
        isolated=True,
        credit_basis="replay_assertion",
    )
    assert (summary["isolated"], summary["credit_basis"]) == (True, "replay_assertion")
    assert summary["halted"] is None
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["reliable_trials"]) == (2, 2), arm["journey_failures"]
        # The mock commits its Cart finding to the property the seeded defect breaks.
        assert (arm["detected"], arm["eligible"]) == (1, 1)
        assert arm["clean_with_verified_false_positive"] == 0
        assert arm["journey_failures"] == {}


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
    assert summary["halted"] == {
        "reason": "spend_cap",
        "rule": "R1",
        "repetition": 1,
        "match_group": 1,
    }
    assert summary["label"].startswith("HALTED at the run's spend cap")
    for arm in summary["arms"].values():
        assert arm["attempted_trials"] == 0
        assert arm["voided_trials"] + arm["not_run_trials"] == 2
        assert arm["detected"] == 0


# Study 3: per-finding receipts (gap G5) and planted cases for check D4 (gap G13).


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        (["--credit-basis", "replay_assertion"], "plant_cases_requires_dry_run"),
        (["--dry-run"], "plant_cases_requires_replay_assertion"),
    ],
)
def test_planting_is_refused_outside_an_assertion_credit_dry_run(tmp_path, extra, error):
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--plant-cases", *extra]
    with pytest.raises(SystemExit, match=error):
        run_model_eval.main(arguments)
    assert not (tmp_path / "out").exists()


def test_the_planted_mock_changes_only_the_login_and_search_reports():
    import httpx

    def last(transport, journey, done, missing=()):
        items = [{"role": "user", "content": run_model_eval.TEST_PLANS[journey]}]
        for action in range(1, done + 1):
            evidence = action not in missing
            body = {"action_id": action, "untrusted_observation": "page", "has_evidence": evidence}
            items += [
                {"type": "function_call", "call_id": f"c{action}", "name": "activate"},
                {
                    "type": "function_call_output",
                    "call_id": f"c{action}",
                    "output": json.dumps(body),
                },
            ]
        request = httpx.Request(
            "POST", "http://mock/v1/responses", json={"model": "m", "input": items}
        )
        (item,) = transport.handle_request(request).json()["output"]
        return item["name"], json.loads(item["arguments"])

    plain = run_model_eval._mock_provider("replay_assertion")
    planted = run_model_eval._mock_provider("replay_assertion", plant=True)
    assert last(planted, "login", 4) == (
        "report_assertion",
        {"evidence_action": 4, "property": "login.signed_out_account_shows_login"},
    )
    assert last(planted, "search", 1) == (
        "report_assertion",
        {"evidence_action": 1, "property": "search.empty_query_prompts"},
    )
    assert last(planted, "cart", 3) == last(plain, "cart", 3)
    assert last(plain, "login", 4) == ("report", {"outcome": "passed", "evidence_action": 4})
    assert last(plain, "search", 1) == ("report", {"outcome": "passed", "evidence_action": 1})
    # An early stop keeps the planted claim, citing the last action that had evidence.
    assert last(planted, "login", 2, missing={2}) == (
        "report_assertion",
        {"evidence_action": 1, "property": "login.signed_out_account_shows_login"},
    )


def test_a_planted_dry_run_counts_every_case_and_fails_no_journey(tmp_path, capsys):
    # Check D4: a credited finding, a decoy claim, an inconclusive finding with its reason, a
    # not_reproduced finding and an invalid one, all from the mock. Check D9: no journey
    # fails, even on the shop where Cart's search step finds nothing. D5: nothing published
    # on a journey that holds no seeded defect.
    path = tmp_path / "planted.json"
    path.write_text(
        Manifest(
            version=1,
            scenarios=(
                Scenario(id="public-clean", defects=()),
                Scenario(id="public-cart", defects=(SEEDED,)),
                Scenario(id="public-dropped", defects=("search.drops_last_result",)),
            ),
        ).model_dump_json()
    )
    out = tmp_path / "out"
    arguments = [str(path), str(out), "--dry-run", "--seed", "5", "--plant-cases"]
    code = run_model_eval.main([*arguments, "--credit-basis", "replay_assertion"])
    printed, _ = capsys.readouterr()
    assert code == 0
    summary = json.loads(printed)
    for arm in summary["arms"].values():
        assert arm["journey_failures"] == {}
        assert arm["attempted_trials"] == arm["reliable_trials"] == 3
        assert arm["clean_with_verified_false_positive"] == 0
    (claims_path,) = out.glob("*/claims.json")
    claims = json.loads(claims_path.read_text())
    assert not {"public-clean", "public-cart", "public-dropped"} & set(
        claims_path.read_text().split('"')
    )
    tallies = run_model_eval.finding_tallies(claims)
    assert tallies["credited"] > 0
    assert tallies["decoy_claims"] > 0
    assert tallies["verdicts"]["inconclusive"] > 0
    assert tallies["inconclusive_reasons"] and None not in tallies["inconclusive_reasons"]
    # The planted Search claim, apart from the decoy (which Login's steps also leave undecided).
    search = {r["reason"] for r in claims if r["verdict"] == "inconclusive" and not r["decoy"]}
    assert search == {"subject_mismatch"}
    assert tallies["verdicts"]["not_reproduced"] > 0
    assert tallies["verdicts"]["invalid"] > 0
    # What a correct system keeps at zero stays at zero on the mock.
    assert tallies["decoy_reproduced"] == 0
    assert tallies["wrong_publications"] == 0
    assert tallies["published_without_defect"] == 0
    assert tallies["clean_false_positives"] == 0
    keys = {"trial", "slot", "journey_run", "property", "decoy", "verdict", "reason", "credited"}
    for row in claims:
        assert keys <= set(row)
    for arm in summary["arms"].values():
        # The Search plant on the dropped-result shop is a finding on the seeded journey that
        # earns no credit; the Cart claim on the Cart shop is credited.
        assert arm["attribution_gap"] == {
            "seeded_trials": 2,
            "with_finding_on_seeded_journey": 2,
            "credited_trials": 1,
            "rate": 0.5,
        }
        assert arm["published_without_defect"]["with_published"] == 0
        assert arm["published_without_defect"]["journeys"] > 0


def _record(journey, findings, trial="t1", slot=0):
    from src.evaluation.model_session import FindingReceipt, JourneyRecord

    receipts = tuple(
        FindingReceipt(
            finding_id=f"f{n}",
            property=prop,
            decoy=decoy,
            verdict=verdict,
            reason=reason,
            oracle=oracle,
            claim="[untrusted detector claim] c",
        )
        for n, (prop, decoy, verdict, reason, oracle) in enumerate(findings)
    )
    return JourneyRecord(
        trial_id=trial,
        slot=slot,
        journey=journey,
        state="COMPLETED",
        outcome="bug_candidate" if receipts else "passed",
        failure=None,
        candidates=len(receipts),
        verified=tuple(r.oracle for r in receipts if r.verdict == "reproduced" and r.oracle),
        claims=tuple(r.claim for r in receipts),
        settled_microusd=0,
        uncertain_microusd=0,
        requests=1,
        findings=receipts,
    )


def _score(scenario, seeded, detected, unique):
    from benchmark.shop.scoring import ScenarioScore

    return ScenarioScore(
        scenario_id=scenario,
        credit_basis="replay_assertion",
        journeys=("login", "search", "cart"),
        seeded=seeded,
        eligible=seeded,
        detected=detected,
        missed=(),
        incorrect_oracles=(),
        unique_reported=unique,
        duplicates=0,
        candidates=unique,
        reproduced=unique,
        invalid=0,
    )


_TOTAL = ("cart.line_quantity_total", False, "reproduced", None, "cart.total_reflects_quantity")
_HELD = ("cart.line_quantity_total", False, "not_reproduced", None, None)
_DECOY = ("cart.prices_match_catalog", True, "reproduced", None, "decoy.cart.prices_match_catalog")
_LOGOUT = ("login.logout_ends_session", False, "reproduced", None, "login.logout_ends_session")
_UNSURE = ("search.lists_every_match", False, "inconclusive", "ambiguous_state", None)
_UNSIGNED = ("login.valid_password_signs_in", False, "inconclusive", "subject_not_found", None)


def _synthetic():
    """t1 seeded on Cart: two workers both claim the total (credited) and the decoy, and
    Login publishes a wrong finding. t2 clean: the total is published. t3 seeded on Cart:
    its Cart claim did not reproduce. t4 seeded on Cart: its only finding is on Login."""
    from src.evaluation.runner import TrialVerdict

    verdicts = [
        TrialVerdict("t1", "agents-1", "seeded", True, _score("seeded", (SEEDED,), (SEEDED,), 3)),
        TrialVerdict("t2", "agents-1", "clean", True, _score("clean", (), (), 1)),
        TrialVerdict("t3", "agents-1", "seeded", True, _score("seeded", (SEEDED,), (), 0)),
        TrialVerdict("t4", "agents-1", "seeded", True, _score("seeded", (SEEDED,), (), 0)),
    ]
    records = [
        _record("cart", [_TOTAL, _DECOY], "t1", 0),
        _record("cart", [_TOTAL, _DECOY], "t1", 1),
        _record("search", [_UNSURE], "t1"),
        _record("login", [_LOGOUT], "t1"),
        _record("cart", [_TOTAL], "t2"),
        _record("cart", [_HELD], "t3"),
        _record("search", [], "t3"),
        _record("login", [], "t3"),
        _record("cart", [], "t4"),
        _record("login", [_UNSIGNED], "t4"),
    ]
    result = {
        "arms": {
            name: {
                "voided_trials": 0,
                "not_run_trials": 0,
                "cost_microusd": 0,
                "uncertain_microusd": 0,
                "p50_seconds": 0,
                "p95_seconds": 0,
                "metrics": {key: 0 for key in run_model_eval._RUNNER_METRICS},
            }
            for name in ("agents-1", "agents-3")
        },
        "halted": None,
        "credit_basis": "replay_assertion",
        "mode": "offline_fixture",
        "provider": "mock",
        "model": "m",
        "manifest_sha256": "0",
        "configuration_sha256": "0",
        "run_id": "r",
        "started_utc": "2026-12-05T00:00:00+00:00",
        "finished_utc": "2026-12-05T00:00:01+00:00",
        "seed": 1,
        "repetitions": 1,
        "aggregate_trial_budget": {},
    }
    scenarios = {"seeded": (SEEDED,), "clean": ()}
    return run_model_eval._analyse(result, verdicts, records, scenarios)


def test_counters_a_correct_system_keeps_at_zero_count_synthetic_records():
    # Check D4's second half: a clean false positive (S2), a publication on a journey that
    # holds no defect (S13), a wrong publication on a seeded scenario (S3) and a reproduced
    # decoy, each counted on its own.
    summary, claims = _synthetic()
    assert summary["arms"]["agents-1"]["clean_with_verified_false_positive"] == 1
    tallies = run_model_eval.finding_tallies(claims)
    assert tallies["findings"] == 9
    # Two workers credited the same defect in t1: the scorer counts it once, and so do we.
    assert tallies["credited"] == 1
    # S3 over unique publications on seeded scenarios (t1: total, decoy, logout). The clean
    # trial's publication is S2's, not S3's.
    assert (tallies["wrong_publications"], tallies["unique_published_seeded"]) == (2, 3)
    assert tallies["clean_false_positives"] == 1
    # Journey runs, not findings: t1's Login and t2's Cart.
    assert tallies["published_without_defect"] == 2
    assert (tallies["decoy_claims"], tallies["decoy_reproduced"]) == (2, 2)
    assert tallies["verdicts"] == {"reproduced": 6, "inconclusive": 2, "not_reproduced": 1}
    assert tallies["inconclusive_reasons"] == {"ambiguous_state": 1, "subject_not_found": 1}
    rows = [(r["property"], r["decoy"], r["verdict"], r["reason"], r["credited"]) for r in claims]
    assert rows[:2] == [
        ("cart.line_quantity_total", False, "reproduced", None, True),
        ("cart.prices_match_catalog", True, "reproduced", None, False),
    ]
    assert all("seeded" not in row.values() and "clean" not in row.values() for row in claims)


def test_each_claims_row_names_its_trial_slot_and_journey_run():
    _, claims = _synthetic()
    runs = [(r["trial"], r["slot"], r["arm"], r["journey_run"]) for r in claims[:5]]
    assert runs == [
        ("t1", 0, "agents-1", "t1/0/cart"),
        ("t1", 0, "agents-1", "t1/0/cart"),
        ("t1", 1, "agents-1", "t1/1/cart"),
        ("t1", 1, "agents-1", "t1/1/cart"),
        ("t1", 0, "agents-1", "t1/0/search"),
    ]


def test_the_attribution_gap_and_publications_without_a_defect_are_per_arm():
    summary, _ = _synthetic()
    arm = summary["arms"]["agents-1"]
    # S9: t1 and t3 have a finding on the Cart journey, t4 only on Login; t1 is credited.
    assert arm["attribution_gap"] == {
        "seeded_trials": 3,
        "with_finding_on_seeded_journey": 2,
        "credited_trials": 1,
        "rate": 1 / 3,
    }
    # S13: unseeded journey runs are t1 Login and Search, t2 Cart, t3 Login and Search, t4
    # Login; t1 Login and t2 Cart published (t4's Login finding was not).
    assert arm["published_without_defect"] == {"journeys": 6, "with_published": 2, "rate": 2 / 6}
    empty = summary["arms"]["agents-3"]
    assert empty["attribution_gap"]["rate"] is None
    assert empty["published_without_defect"] == {"journeys": 0, "with_published": 0, "rate": None}


def test_a_planted_projected_overrun_halts_the_dry_run_at_the_first_boundary(tmp_path, capsys):
    # Check D8 through the command: the pilot spent $0.99 of a $1.00 cap, so any study spend
    # projects past the cap (rule R2). The run stops after repetition one and exits 2.
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--seed", "5"]
    arguments += ["--repetitions", "2", "--run-cap-usd", "1.00", "--pilot-spend-usd", "0.99"]
    code = run_model_eval.main(arguments)
    summary = json.loads(capsys.readouterr()[0])
    assert code == 2
    halted = summary["halted"]
    assert (halted["reason"], halted["rule"], halted["repetition"]) == ("stop_rule", "R2", 1)
    assert halted["detail"]["run_cap_microusd"] == 1_000_000
    assert summary["label"].startswith("HALTED by stop rule R2 after repetition 1")
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["voided_trials"], arm["not_run_trials"]) == (2, 0, 2)


def test_without_a_pilot_spend_the_same_run_finishes(tmp_path, capsys):
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--seed", "5"]
    arguments += ["--repetitions", "2", "--run-cap-usd", "1.00"]
    assert run_model_eval.main(arguments) == 0
    summary = json.loads(capsys.readouterr()[0])
    assert summary["halted"] is None
    for arm in summary["arms"].values():
        assert (arm["attempted_trials"], arm["not_run_trials"]) == (4, 0)


@pytest.mark.parametrize("spend", ["-0.01", "nan", "15.01", "abc"])
def test_the_pilot_spend_must_be_a_bounded_amount(tmp_path, spend):
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run"]
    with pytest.raises(SystemExit, match="invalid_pilot_spend"):
        run_model_eval.main([*arguments, "--pilot-spend-usd", spend])


def test_a_malformed_image_digest_is_refused_before_anything_runs(tmp_path):
    out = tmp_path / "out"
    arguments = [str(_manifest(tmp_path)), str(out), "--dry-run", "--image-digest", "latest"]
    with pytest.raises(SystemExit, match="invalid_image_digest"):
        run_model_eval.main(arguments)
    assert not out.exists()


def test_the_dry_run_records_its_pins_times_and_precision_counts(tmp_path, capsys):
    from src.evaluation.pins import study_pins

    digest = "sha256:" + "ab" * 32
    out = tmp_path / "out"
    arguments = [str(_manifest(tmp_path)), str(out), "--dry-run", "--seed", "5"]
    assert run_model_eval.main([*arguments, "--image-digest", digest]) == 0
    capsys.readouterr()
    (run_json,) = out.glob("*/run.json")
    run = json.loads(run_json.read_text())
    assert run["pins"] == study_pins(digest)
    assert run["started_utc"].endswith("+00:00") and run["finished_utc"].endswith("+00:00")
    assert run["started_utc"] <= run["finished_utc"]
    analysis = json.loads((run_json.parent / "analysis.json").read_text())
    assert (analysis["pins"], analysis["started_utc"], analysis["finished_utc"]) == (
        run["pins"],
        run["started_utc"],
        run["finished_utc"],
    )
    # G15: the scorer's precision counts per arm, as Studies 1 and 2 committed them.
    runner = json.loads((run_json.parent / "summary.json").read_text())["arms"]
    keys = {
        "candidates",
        "correct_unique",
        "post_gate_precision",
        "reproduced",
        "reproduction_rate",
        "unique_reported",
    }
    for name, arm in analysis["arms"].items():
        assert arm["runner_metrics"] == {key: runner[name]["metrics"][key] for key in keys}
        # The seeded Cart finding is published and correct; the clean shop's is dropped.
        counts = arm["runner_metrics"]
        assert (counts["unique_reported"], counts["correct_unique"]) == (1, 1)


# --- review of #134: what evaluate's boundary check reads ---------------------------------


class _Halted(Exception):
    pass


async def _boundary_of_evaluate(tmp_path, monkeypatch, *, failure, hold):
    """Run evaluate with the runner and the shop stubbed: one committed trial per arm, then
    the boundary. `failure` is each journey's code; `hold` an unsettled ledger reservation."""
    from src.control_plane.budget import Account, BudgetLedger, RateCard
    from src.evaluation.model_session import JourneyRecord
    from src.evaluation.runner import ArmProgress, Boundary, TrialVerdict
    from src.harnesses.live_shop import TENANT

    ledger_path = tmp_path / "ledger.sqlite3"
    logs = {}

    def model_shop(scratch, **kwargs):
        logs["records"] = kwargs["log"]
        return None

    async def run_experiment(plan, prepare, output, *, on_trial, at_boundary, **kwargs):
        for number, arm in enumerate(("agents-1", "agents-3")):
            trial = f"t{number}"
            logs["records"].append(
                JourneyRecord(trial, 0, "cart", "FAILED", None, failure, 0, (), (), 0, 0, 1)
            )
            on_trial(TrialVerdict(trial, arm, "public-clean", False, None))
        if hold:
            ledger = BudgetLedger(str(ledger_path))
            account = Account(TENANT, "job-held", "live-1000000")
            ledger.configure(account, job_cap=1_000_000, run_cap=1_000_000)
            ledger.reserve(account, RateCard("openai", "m", "v1", 1, 5), hold, 0)
        progress = ArmProgress(
            attempted=1, reliable=0, infrastructure=0, cost_microusd=0, uncertain_microusd=0
        )
        raise _Halted(at_boundary(Boundary(1, 4, {"agents-1": progress, "agents-3": progress})))

    monkeypatch.setattr(run_model_eval, "model_shop", model_shop)
    monkeypatch.setattr(run_model_eval, "run_experiment", run_experiment)
    with pytest.raises(_Halted) as halted:
        await run_model_eval.evaluate(
            _manifest(tmp_path),
            tmp_path / "out",
            repetitions=2,
            seed=5,
            ledger=ledger_path,
            run_cap_microusd=1_000_000,
            worker=lambda *args: None,
            live=False,
        )
    return halted.value.args[0]


async def test_evaluate_counts_a_journeys_infrastructure_failure_toward_r4(tmp_path, monkeypatch):
    halt = await _boundary_of_evaluate(tmp_path, monkeypatch, failure="provider_timeout", hold=0)
    assert halt.rule == "R4"


async def test_evaluate_does_not_count_a_model_side_failure_toward_r4(tmp_path, monkeypatch):
    halt = await _boundary_of_evaluate(tmp_path, monkeypatch, failure="worker_timeout", hold=0)
    assert halt is None


async def test_evaluate_reads_spend_from_the_ledger(tmp_path, monkeypatch):
    # The receipts say nothing was spent; the ledger holds 300,000 for this run. Projected
    # over 4 trials from 2: 600,000. With R2 below the cap, R6 fires on uncertain holds.
    halt = await _boundary_of_evaluate(tmp_path, monkeypatch, failure=None, hold=300_000)
    assert halt.rule == "R6" and halt.detail["uncertain_microusd"] == 300_000


# Check D7: the ledger's own total for the run, beside the sum of the receipts.


@pytest.mark.parametrize(("cap", "code"), [("1.00", 0), ("0.05", 2)], ids=["finished", "halted"])
def test_analysis_records_the_runs_ledger_total_beside_the_receipts(tmp_path, capsys, cap, code):
    out = tmp_path / "out"
    arguments = [str(_manifest(tmp_path)), str(out), "--dry-run", "--seed", "5"]
    assert run_model_eval.main([*arguments, "--run-cap-usd", cap]) == code
    summary = json.loads(capsys.readouterr()[0])
    runner = json.loads(next(out.glob("*/summary.json")).read_text())["arms"]
    receipts = sum(arm["cost_microusd"] + arm["uncertain_microusd"] for arm in runner.values())
    assert receipts > 0
    ledger = summary["ledger"]
    assert ledger["settled_microusd"] + ledger["uncertain_microusd"] == receipts
    assert ledger["receipts_microusd"] == receipts
    assert ledger["matches_receipts"] is True
    (analysis,) = out.glob("*/analysis.json")
    assert json.loads(analysis.read_text())["ledger"] == ledger


def test_the_ledger_check_names_a_mismatch(tmp_path, capsys, monkeypatch):
    # A hold the receipts never saw: the ledger total is above them and the check says so.
    real = run_model_eval.LedgerSpend.__call__

    def more(self):
        settled, uncertain = real(self)
        return settled, uncertain + 1

    monkeypatch.setattr(run_model_eval.LedgerSpend, "__call__", more)
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--seed", "5"]
    assert run_model_eval.main(arguments) == 0
    ledger = json.loads(capsys.readouterr()[0])["ledger"]
    assert ledger["matches_receipts"] is False
    assert (
        ledger["settled_microusd"] + ledger["uncertain_microusd"] == ledger["receipts_microusd"] + 1
    )


@pytest.mark.parametrize(
    ("ledger", "matches"),
    [((100, 50), True), ((101, 50), False), ((100, 49), False)],
    ids=["equal", "settled-above", "uncertain-below"],
)
def test_the_ledger_check_counts_settled_and_uncertain_on_both_sides(ledger, matches):
    # Uncertain holds count on both sides; a dry run never has any, so test it directly.
    arms = {
        "agents-1": {"cost_microusd": 60, "uncertain_microusd": 20},
        "agents-3": {"cost_microusd": 40, "uncertain_microusd": 30},
    }
    check = run_model_eval._ledger_check(lambda: ledger, {"arms": arms})
    assert check == {
        "settled_microusd": ledger[0],
        "uncertain_microusd": ledger[1],
        "receipts_microusd": 150,
        "matches_receipts": matches,
    }


# The model comparison (docs/MODEL_COMPARISON.md): the same evaluation on another model.


def test_a_paid_run_tells_its_worker_which_model_to_use(tmp_path, monkeypatch):
    captured, _ = _paid(tmp_path, monkeypatch, "--model", "gpt-6-luna")
    worker = captured["worker"]("http://127.0.0.1:8001", tmp_path / "d", str(tmp_path / "l"), 1, 1)
    assert worker.config["model"] == "gpt-6-luna"
    assert captured["model"] == "gpt-6-luna"


def test_without_a_model_the_workers_configuration_is_unchanged(tmp_path, monkeypatch):
    captured, _ = _paid(tmp_path, monkeypatch)
    worker = captured["worker"]("http://127.0.0.1:8001", tmp_path / "d", str(tmp_path / "l"), 1, 1)
    assert "model" not in worker.config
    assert captured["reliability_stops"] is True


@pytest.mark.parametrize(
    ("extra", "error"),
    [
        (["--model", "gpt-6.3-astra", "--dry-run"], "2"),
        (["--model", "gpt-6-luna", "--isolated", "--dry-run"], "isolated_model_not_supported"),
    ],
)
def test_an_unapproved_or_isolated_model_choice_is_refused(tmp_path, extra, error):
    with pytest.raises(SystemExit, match=error):
        run_model_eval.main([str(_manifest(tmp_path)), str(tmp_path / "out"), *extra])
    assert not (tmp_path / "out").exists()


def test_each_model_has_its_own_identity_and_the_default_fingerprint_stays(tmp_path):
    manifest = _manifest(tmp_path)

    def planned(**extra):
        return run_model_eval.experiment(
            manifest, (1, 3), repetitions=1, seed=5, live=True, **extra
        )

    default, mini, luna = planned(), planned(model="gpt-5.4-mini"), planned(model="gpt-6-luna")
    assert default.model == "gpt-5.4-mini-2026-03-17"
    assert (mini.model, mini.configuration) == (default.model, default.configuration)
    assert luna.model == "gpt-6-luna"
    assert luna.configuration["rate_card"] != default.configuration["rate_card"]


def test_the_dry_run_records_the_chosen_model_and_that_reliability_never_stops_it(tmp_path, capsys):
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--seed", "5"]
    arguments += ["--model", "gpt-6-luna", "--no-reliability-stops"]
    assert run_model_eval.main(arguments) == 0
    summary = json.loads(capsys.readouterr()[0])
    assert (summary["mode"], summary["model"]) == ("offline_fixture", "gpt-6-luna")
    assert summary["reliability_stops"] is False
    assert all(arm["reliable_trials"] == 2 for arm in summary["arms"].values())


# The mixed-model check: each journey's specialist runs on its own model.

_MIX = "login=gpt-6-luna,search=gpt-5.4-nano,cart=gpt-5.4-mini"


def test_a_mixed_run_gives_each_journey_its_own_model(tmp_path, monkeypatch):
    captured, _ = _paid(tmp_path, monkeypatch, "--mix", _MIX)
    store = Store(str(tmp_path / "queue.sqlite3"))
    started = []

    async def start(self, task):
        started.append((task.request.journey, self.config.get("model", "gpt-5.4-mini")))

    monkeypatch.setattr("src.control_plane.process_worker.ProcessWorker.start", start)
    worker = captured["worker"]("http://127.0.0.1:8001", tmp_path / "d", str(tmp_path / "l"), 1, 1)
    for journey in ("login", "search", "cart"):
        request = JobRequest(target_url="http://127.0.0.1:8001", authorized=True, journey=journey)
        asyncio.run(worker.start(store.create(request)))
    assert started == [
        ("login", "gpt-6-luna"),
        ("search", "gpt-5.4-nano"),
        ("cart", "gpt-5.4-mini"),
    ]


@pytest.mark.parametrize(
    "extra",
    [
        ["--mix", "login=gpt-6-luna,search=gpt-5.4-nano"],
        ["--mix", "login=gpt-6-luna,login=gpt-6-luna,cart=gpt-5.4-mini"],
        ["--mix", "login=gpt-6.3-astra,search=gpt-5.4-nano,cart=gpt-5.4-mini"],
        ["--mix", _MIX, "--model", "gpt-6-luna"],
        ["--mix", _MIX, "--isolated"],
        ["--mix", _MIX, "--plant-cases", "--credit-basis", "replay_assertion"],
    ],
)
def test_an_incomplete_unapproved_or_combined_mix_is_refused(tmp_path, extra):
    with pytest.raises(SystemExit, match="invalid_mix"):
        run_model_eval.main([str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", *extra])
    assert not (tmp_path / "out").exists()


def test_a_mixed_dry_run_names_every_model_and_charges_each_at_its_own_rate(tmp_path, capsys):
    arguments = [str(_manifest(tmp_path)), str(tmp_path / "out"), "--dry-run", "--seed", "5"]
    assert run_model_eval.main([*arguments, "--mix", _MIX]) == 0
    summary = json.loads(capsys.readouterr()[0])
    assert summary["model"] == f"mixed: {_MIX}"
    assert summary["ledger"]["matches_receipts"] is True
    assert all(arm["reliable_trials"] == 2 for arm in summary["arms"].values())
    # Mock replies use 900 input and 20 output tokens. Two trials: Login takes 5 calls on
    # Luna (1/1), Search 2 on nano (1/2) and Cart 4 on mini (1/5), before any early stop.
    assert summary["arms"]["agents-1"]["cost_microusd"] == 2 * (5 * 920 + 2 * 940 + 4 * 1000)
