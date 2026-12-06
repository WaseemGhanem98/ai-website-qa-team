import asyncio
import json
from contextlib import asynccontextmanager

import pytest

from benchmark.shop.manifest import Manifest, Scenario
from src.evaluation.runner import Arms, Budget, Experiment, WorkerReceipt, run_experiment

SEEDED = Scenario(id="seeded", defects=("cart.total_ignores_quantity",))
CLEAN = Scenario(id="clean", defects=())


def fixture_report(*, verified):
    finding = {
        "finding_id": "f1",
        "journey": "cart",
        "title": "Fixture",
        "severity": "high",
        "claim": "Something looks wrong.",
        "steps": [],
        "expected": "x",
        "observed": "y",
        "oracle_id": "cart.total_reflects_quantity",
        "detector_evidence": [],
        "verifier_evidence": [],
    }
    return {
        "job_id": "a" * 32,
        "generated_at": "2026-11-22T00:00:00+00:00",
        "verified": [finding] if verified else [],
        "unresolved": [],
        "counts": {"verified": int(verified), "unresolved": 0},
        "attempt": 1,
        "invalid_findings": [],
    }


def plan(tmp_path, *, repetitions=2, budget=None, arms=None):
    private = tmp_path / "manifest.json"
    private.write_text(Manifest(version=1, scenarios=(SEEDED, CLEAN)).model_dump_json())
    return Experiment(
        manifest=private,
        journeys=("cart",),
        repetitions=repetitions,
        seed=17,
        budget=budget or Budget(101, 101, 101, 101, 1.0),
        provider="offline",
        model="synthetic",
        configuration={"temperature": 0},
        arms=arms or Arms(),
    )


async def test_matched_trials_credit_and_receipts(tmp_path):
    experiment = plan(tmp_path, arms=Arms(vague_control=True))
    contexts = []

    @asynccontextmanager
    async def prepare(scenario):
        assignments = []
        contexts.append((scenario.id, assignments))

        async def execute(task):
            assignments.append(task)
            assert not hasattr(task, "scenario") and not hasattr(task, "manifest")
            await asyncio.sleep(0)
            return WorkerReceipt(
                outcome="completed",
                objectives=("cart",),
                reports=(fixture_report(verified=scenario.id == "seeded"),),
                artifacts=("fixture.json",),
            )

        yield execute

    run = await run_experiment(experiment, prepare, tmp_path / "out")
    assert sum(len(items) for _, items in contexts) == 68
    assert len(contexts) == 20
    for _, items in contexts:
        assert len({task.seed for task in items}) == 1
        assert len({task.worker_seed for task in items}) == len(items)
        assert sum(task.budget.actions for task in items) == 101
        assert sum(task.budget.cost_microusd for task in items) == 101
        if items[0].fixed_claim:
            assert len(items) == 1 and items[0].fixed_claim == "Something looks wrong."
    assert run["arms"]["agents-7"]["scored_trials"] == 4
    assert 0 <= run["arms"]["agents-7"]["p50_seconds"] <= run["arms"]["agents-7"]["p95_seconds"]
    assert run["arms"]["agents-7"]["metrics"]["eligible"] == 2
    assert run["arms"]["agents-7"]["metrics"]["recall"] == 1
    assert run["arms"]["fixed-vague-claim"]["metrics"]["credit_basis"] == "journey_oracle"
    assert len(run["manifest_sha256"]) == len(run["configuration_sha256"]) == 64
    data = [json.loads(p.read_text()) for p in (tmp_path / "out").glob("*/trial-*.json")]
    assert len(data) == 20
    assert "cart.total_ignores_quantity" not in json.dumps(data)
    assert all("latency_seconds" in worker for row in data for worker in row["workers"])


async def test_infrastructure_and_behavioral_failures_separate(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        if scenario.id == "clean":
            raise RuntimeError("secret must not enter receipt")

        async def execute(task):
            if task.slot == 0:
                return WorkerReceipt(outcome="behavioral_failure")
            return WorkerReceipt(
                outcome="completed", objectives=("cart",), reports=(fixture_report(verified=False),)
            )

        yield execute

    run = await run_experiment(plan(tmp_path, repetitions=1), prepare, tmp_path / "out")
    arm = run["arms"]["agents-3"]
    assert (arm["attempted_trials"], arm["scored_trials"], arm["reliable_trials"]) == (2, 1, 0)
    assert arm["worker_counts"]["behavioral_failure"] == 1
    assert arm["infrastructure_trials"] == 1
    assert arm["metrics"]["eligible"] == 1 and arm["metrics"]["recall"] == 0
    assert arm["metrics"]["clean_scenarios"] == 0
    assert "secret must not" not in json.dumps(run)


async def test_budget_violation_or_timeout_never_counted_as_behavioral_failure(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            if scenario.id == "clean":
                await asyncio.Future()
            return WorkerReceipt(
                outcome="completed",
                objectives=("cart",),
                reports=(fixture_report(verified=True),),
                cost_microusd=task.budget.cost_microusd + 1,
            )

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=1, budget=Budget(20, 20, 20, 20, 0.025)),
        prepare,
        tmp_path / "out",
    )
    arm = run["arms"]["agents-1"]
    assert arm["scored_trials"] == 0
    assert arm["worker_counts"]["timeout"] == 1
    assert arm["worker_counts"]["infrastructure_failure"] == 1
    assert arm["metrics"]["recall"] == 0
    assert arm["metrics"]["recall_completed_only"] is None
    assert arm["cost_microusd"] == 21
    assert arm["workers_without_usage"] == 1


async def test_worker_self_cancellation_does_not_abort_trial_matrix(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            raise asyncio.CancelledError

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms((1,))), prepare, tmp_path / "out"
    )
    arm = run["arms"]["agents-1"]
    assert arm["attempted_trials"] == 2
    assert arm["infrastructure_trials"] == 2
    assert arm["worker_counts"]["infrastructure_failure"] == 2


async def test_executor_exception_leaves_usage_unobserved(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            raise RuntimeError("no receipt")

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms((1,))), prepare, tmp_path / "out"
    )
    arm = run["arms"]["agents-1"]
    assert arm["infrastructure_trials"] == 2
    assert arm["workers_without_usage"] == 2


async def test_receipts_identify_matched_arms_even_when_trial_seeds_collide(tmp_path, monkeypatch):
    experiment = plan(tmp_path, arms=Arms((1, 3), vague_control=True))
    monkeypatch.setattr("src.evaluation.runner.random.Random.randrange", lambda *_: 23)

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                outcome="completed", objectives=("cart",), reports=(fixture_report(verified=False),)
            )

        yield execute

    schedules = []
    for run in range(2):
        root = tmp_path / f"repeat-{run}"
        await run_experiment(experiment, prepare, root)
        rows = [json.loads(path.read_text()) for path in sorted(root.glob("*/trial-*.json"))]
        assert {row["seed"] for row in rows} == {23}
        schedule = [(row["repetition"], row["match_group"], row["arm"]) for row in rows]
        assert {group for _, group, _ in schedule} == {1, 2, 3, 4}
        for group in range(1, 5):
            paired = [(repetition, arm) for repetition, match, arm in schedule if match == group]
            assert len(paired) == 3
            assert {repetition for repetition, _ in paired} == {(group + 1) // 2}
            assert {arm for _, arm in paired} == {"agents-1", "agents-3", "fixed-vague-claim"}
        assert all("scenario_id" not in row and "defects" not in row for row in rows)
        schedules.append(schedule)
    assert schedules[0] == schedules[1]


async def test_failed_seeded_trial_stays_in_recall_denominator(tmp_path):
    experiment = plan(tmp_path, repetitions=1, arms=Arms((1,)))
    seeded_miss = Scenario(id="seeded-miss", defects=("cart.remove_wrong_item",))
    experiment.manifest.write_text(
        Manifest(version=1, scenarios=(SEEDED, seeded_miss)).model_dump_json()
    )

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            if scenario.id == seeded_miss.id:
                return WorkerReceipt(outcome="infrastructure_failure")
            return WorkerReceipt(
                outcome="completed", objectives=("cart",), reports=(fixture_report(verified=True),)
            )

        yield execute

    root = tmp_path / "out"
    run = await run_experiment(experiment, prepare, root)
    arm = run["arms"]["agents-1"]
    assert arm["metrics"]["eligible"] == 2
    assert arm["metrics"]["detected"] == 1
    assert arm["metrics"]["recall"] == 0.5
    assert arm["metrics"]["recall_completed_only"] == 1.0
    failed = next(
        row
        for path in root.glob("*/trial-*.json")
        if not (row := json.loads(path.read_text()))["scored"]
    )
    assert failed["assigned_recall"] == {"detected": 0, "eligible": 1, "recall": 0.0}


async def test_fixture_preparation_consumes_the_same_trial_deadline_as_worker(tmp_path):
    cleaned = []

    @asynccontextmanager
    async def prepare(scenario):
        await asyncio.sleep(0.3)

        async def execute(task):
            await asyncio.sleep(0.3)
            return WorkerReceipt(
                outcome="completed",
                objectives=("cart",),
                reports=(fixture_report(verified=scenario.id == "seeded"),),
            )

        try:
            yield execute
        finally:
            cleaned.append(scenario.id)

    verdicts = []
    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms((1,)), budget=Budget(1, 1, 1, 0, 0.45)),
        prepare,
        tmp_path / "out",
        on_trial=verdicts.append,
    )
    assert set(cleaned) == {"seeded", "clean"}
    assert len(verdicts) == 2 and all(not v.reliable and v.score is None for v in verdicts)
    arm = run["arms"]["agents-1"]
    assert (arm["attempted_trials"], arm["reliable_trials"], arm["infrastructure_trials"]) == (
        2,
        0,
        2,
    )
    assert arm["worker_counts"] == {"timeout": 2}
    assert arm["workers_without_usage"] == 2
    assert (arm["metrics"]["eligible"], arm["metrics"]["detected"]) == (1, 0)
    assert arm["metrics"]["recall_completed_only"] is None


@pytest.mark.parametrize("mode", ["offline_fixture", "live_model"])
async def test_the_run_says_whether_a_live_model_produced_it(tmp_path, mode):
    from dataclasses import replace

    experiment = replace(plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))), mode=mode)

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=("cart",), reports=(fixture_report(verified=False),)
            )

        yield execute

    run = await run_experiment(experiment, prepare, tmp_path / "out")
    assert run["mode"] == mode
    (saved,) = (tmp_path / "out").glob("*/run.json")
    assert json.loads(saved.read_text())["mode"] == mode


def test_an_unknown_run_mode_is_refused(tmp_path):
    from dataclasses import replace

    with pytest.raises(ValueError, match="invalid_experiment"):
        replace(plan(tmp_path), mode="paid_somehow")


def three_journeys(tmp_path, *, widths, rotate=True, **extra):
    from dataclasses import replace

    return replace(
        plan(tmp_path, repetitions=1, arms=Arms(widths=widths)),
        journeys=("login", "search", "cart"),
        rotate_specialists=rotate,
        **extra,
    )


async def test_rotating_specialists_take_the_journeys_in_turn_at_widths_five_and_seven(
    tmp_path,
):
    experiment = three_journeys(tmp_path, widths=(1, 3, 5, 7))
    trials: dict[str, list] = {}

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            trials.setdefault(task.trial_id, []).append(task)
            return WorkerReceipt(
                "completed", objectives=task.journeys, reports=(fixture_report(verified=False),)
            )

        yield execute

    run = await run_experiment(experiment, prepare, tmp_path / "out")
    layouts = {
        tuple(task.journeys for task in sorted(tasks, key=lambda task: task.slot))
        for tasks in trials.values()
    }
    log, sea, car = ("login",), ("search",), ("cart",)
    assert layouts == {
        (("login", "search", "cart"),),
        (log, sea, car),
        (log, sea, car, log, sea),
        (log, sea, car, log, sea, car, log),
    }
    for tasks in trials.values():
        assert sum(task.budget.cost_microusd for task in tasks) == 101
        assert len({task.worker_seed for task in tasks}) == len(tasks)
    assert {name: arm["reliable_trials"] for name, arm in run["arms"].items()} == {
        "agents-1": 2,
        "agents-3": 2,
        "agents-5": 2,
        "agents-7": 2,
    }


async def test_two_rotated_specialists_finding_the_same_defect_count_it_once(tmp_path):
    experiment = three_journeys(tmp_path, widths=(7,))
    verdicts = []

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            found = scenario.id == "seeded" and task.journeys == ("cart",)
            report = fixture_report(verified=found)
            return WorkerReceipt("completed", objectives=task.journeys, reports=(report,))

        yield execute

    run = await run_experiment(experiment, prepare, tmp_path / "out", on_trial=verdicts.append)
    metrics = run["arms"]["agents-7"]["metrics"]
    assert (metrics["detected"], metrics["eligible"]) == (1, 1)
    assert metrics["clean_with_false_positive"] == 0
    seeded = next(v for v in verdicts if v.scenario_id == "seeded")
    assert seeded.reliable
    assert (seeded.score.unique_reported, seeded.score.duplicates) == (1, 1)


def test_rotation_and_the_three_specialist_layout_are_exclusive(tmp_path):
    with pytest.raises(ValueError, match="unapproved_specialist_layout"):
        three_journeys(tmp_path, widths=(1, 3), specialize_three=True)


async def test_rotation_is_recorded_and_changes_the_configuration_fingerprint(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=task.journeys, reports=(fixture_report(verified=False),)
            )

        yield execute

    runs = {}
    for rotate in (False, True):
        experiment = three_journeys(tmp_path, widths=(5,), rotate=rotate)
        runs[rotate] = await run_experiment(experiment, prepare, tmp_path / f"out-{rotate}")
    assert runs[True]["rotate_specialists"] is True
    assert "rotate_specialists" not in runs[False]
    assert runs[True]["configuration_sha256"] != runs[False]["configuration_sha256"]


async def test_isolation_is_recorded_and_changes_the_configuration_fingerprint(tmp_path):
    from dataclasses import replace

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=task.journeys, reports=(fixture_report(verified=False),)
            )

        yield execute

    runs = {}
    for isolated in (False, True):
        experiment = replace(
            plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))), isolated=isolated
        )
        runs[isolated] = await run_experiment(experiment, prepare, tmp_path / f"out-{isolated}")
    assert runs[True]["isolated"] is True
    assert "isolated" not in runs[False]  # the default run's record and fingerprint are unchanged
    assert runs[True]["configuration_sha256"] != runs[False]["configuration_sha256"]
    (saved,) = (tmp_path / "out-True").glob("*/run.json")
    assert json.loads(saved.read_text())["isolated"] is True


def basis_report(basis):
    return {**fixture_report(verified=True), "credit_basis": basis}


async def test_assertion_credit_is_recorded_scored_and_fingerprinted(tmp_path):
    from dataclasses import replace

    runs = {}
    for basis in ("journey_oracle", "replay_assertion"):

        @asynccontextmanager
        async def prepare(scenario, basis=basis):
            async def execute(task):
                return WorkerReceipt(
                    "completed", objectives=("cart",), reports=(basis_report(basis),)
                )

            yield execute

        experiment = replace(
            plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))), credit_basis=basis
        )
        runs[basis] = await run_experiment(experiment, prepare, tmp_path / f"out-{basis}")
    run = runs["replay_assertion"]
    assert run["credit_basis"] == "replay_assertion"
    metrics = run["arms"]["agents-1"]["metrics"]
    assert (metrics["credit_basis"], metrics["recall"]) == ("replay_assertion", 1)
    assert runs["journey_oracle"]["credit_basis"] == "journey_oracle"
    assert run["configuration_sha256"] != runs["journey_oracle"]["configuration_sha256"]


async def test_a_report_on_the_other_credit_basis_earns_no_credit(tmp_path):
    from dataclasses import replace

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=("cart",), reports=(basis_report("journey_oracle"),)
            )

        yield execute

    experiment = replace(
        plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))), credit_basis="replay_assertion"
    )
    run = await run_experiment(experiment, prepare, tmp_path / "out")
    assert run["arms"]["agents-1"]["scored_trials"] == 0
    trials = [json.loads(p.read_text()) for p in (tmp_path / "out").glob("*/trial-*.json")]
    assert {trial["failure"] for trial in trials} == {"scoring_rejected"}


def test_an_unknown_credit_basis_is_refused(tmp_path):
    from dataclasses import replace

    with pytest.raises(ValueError, match="invalid_experiment"):
        replace(plan(tmp_path), credit_basis="whatever")


@pytest.mark.parametrize("after", ["refusal", "timeout"])
async def test_a_spend_cap_refusal_halts_the_run_and_voids_its_match_group(tmp_path, after):
    # Two scenarios, two repetitions, two arms: four match groups of two trials. The fourth
    # trial, the second of match group two, is refused at the run's spend cap. The worker
    # may still time out afterwards, which drops its receipt; the halt must survive that.
    started = []
    seen = []
    cap = {"hit": False}

    @asynccontextmanager
    async def prepare(scenario):
        started.append(scenario.id)
        number = len(started)

        async def execute(task):
            if number == 4:
                cap["hit"] = True
                if after == "timeout":
                    await asyncio.sleep(5)
                return WorkerReceipt("behavioral_failure", cost_microusd=7)
            return WorkerReceipt(
                "completed",
                objectives=("cart",),
                reports=(fixture_report(verified=scenario.id == "seeded"),),
                cost_microusd=1,
            )

        yield execute

    experiment = plan(tmp_path, repetitions=2, arms=Arms(widths=(1, 3)))
    run = await run_experiment(
        experiment,
        prepare,
        tmp_path / "out",
        on_trial=seen.append,
        spend_cap_hit=lambda: cap["hit"],
    )

    assert len(started) == 4  # nothing runs after the refusal
    assert run["halted"] == {
        "reason": "spend_cap",
        "rule": "R1",
        "repetition": 1,
        "match_group": 2,
    }
    for arm in run["arms"].values():
        # Match group one counts; the half-run group two is void; groups three and four never ran.
        assert (arm["attempted_trials"], arm["voided_trials"], arm["not_run_trials"]) == (1, 1, 2)
        assert arm["scored_trials"] == 1
    if after == "refusal":
        # The void group's spend is still reported. Group one cost 1 + 3. In group two,
        # either agents-1 ran (1) and agents-3's three workers were refused (3 * 7), or the
        # reverse.
        assert sum(arm["cost_microusd"] for arm in run["arms"].values()) in {4 + 21 + 1, 4 + 3 + 7}
    assert len(seen) == 2 and {verdict.arm for verdict in seen} == {"agents-1", "agents-3"}
    trials = [json.loads(p.read_text()) for p in (tmp_path / "out").glob("*/trial-*.json")]
    assert sorted(trial["voided"] for trial in trials) == [False, False, True, True]
    (summary,) = (tmp_path / "out").glob("*/summary.json")
    assert json.loads(summary.read_text())["halted"]["reason"] == "spend_cap"


async def test_a_run_that_finishes_records_no_halt(tmp_path):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=("cart",), reports=(fixture_report(verified=False),)
            )

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))), prepare, tmp_path / "out"
    )
    assert run["halted"] is None
    arm = run["arms"]["agents-1"]
    assert (arm["attempted_trials"], arm["voided_trials"], arm["not_run_trials"]) == (2, 0, 0)


# --- stop rules at a repetition boundary (G12, check D8) ---------------------------------


def planted(fault):
    """Every trial of the first repetition fails as `fault` says; later ones are healthy."""
    started = []

    @asynccontextmanager
    async def prepare(scenario):
        started.append(scenario.id)
        first = len(started) <= 4  # two scenarios x two arms per repetition

        async def execute(task):
            if first and fault == "infrastructure":
                return WorkerReceipt("infrastructure_failure", cost_microusd=1)
            if fault == "unreliable":
                return WorkerReceipt("behavioral_failure", cost_microusd=1)
            return WorkerReceipt(
                "completed",
                objectives=("cart",),
                reports=(fixture_report(verified=scenario.id == "seeded"),),
                cost_microusd=40 if fault == "spend" else 1,
                uncertain_microusd=1 if fault == "uncertain" else 0,
            )

        yield execute

    return prepare, started


@pytest.mark.parametrize(
    ("fault", "rule", "repetition"),
    [
        ("spend", "R2", 1),
        ("infrastructure", "R4", 1),
        ("unreliable", "R5", 2),
        ("uncertain", "R6", 1),
    ],
)
async def test_a_planted_failure_halts_the_run_at_a_repetition_boundary(
    tmp_path, fault, rule, repetition
):
    from src.evaluation.stop_rules import StopRules

    prepare, started = planted(fault)
    seen = []
    experiment = plan(tmp_path, repetitions=3, arms=Arms(widths=(1, 3)))
    # Planned: 3 repetitions x 2 scenarios x 2 arms = 12 trials. At 40 per worker the first
    # repetition costs 2 x 40 + 2 x 120 = 320 over 4 trials, projected to 960, above the cap
    # of 900. Every other plant spends 1 per worker, projected to 24.
    run = await run_experiment(
        experiment,
        prepare,
        tmp_path / "out",
        on_trial=seen.append,
        at_boundary=StopRules(run_cap_microusd=900),
    )
    assert run["halted"]["reason"] == "stop_rule"
    assert (run["halted"]["rule"], run["halted"]["repetition"]) == (rule, repetition)
    assert len(started) == 4 * repetition  # nothing runs after the boundary
    for arm in run["arms"].values():
        assert arm["attempted_trials"] == 2 * repetition
        assert arm["voided_trials"] == 0  # a boundary falls between match groups
        assert arm["not_run_trials"] == 2 * (3 - repetition)
    assert len(seen) == 4 * repetition  # every finished match group still counts
    trials = [json.loads(p.read_text()) for p in (tmp_path / "out").glob("*/trial-*.json")]
    assert len(trials) == 4 * repetition and not any(trial["voided"] for trial in trials)
    (summary,) = (tmp_path / "out").glob("*/summary.json")
    assert json.loads(summary.read_text())["halted"] == run["halted"]


async def test_the_boundary_hook_sees_the_committed_counts_and_not_the_last_repetition(tmp_path):
    prepare, _ = planted("uncertain")
    boundaries = []

    def watch(boundary):
        boundaries.append(boundary)
        return None

    run = await run_experiment(
        plan(tmp_path, repetitions=3, arms=Arms(widths=(1, 3))),
        prepare,
        tmp_path / "out",
        at_boundary=watch,
    )
    assert run["halted"] is None
    # After repetitions one and two; after the last there is nothing left to halt.
    assert [b.repetition for b in boundaries] == [1, 2]
    assert all(b.planned_trials == 12 for b in boundaries)
    first, second = boundaries
    assert first.arms["agents-1"].attempted == 2 and second.arms["agents-1"].attempted == 4
    assert first.arms["agents-3"].cost_microusd == 6  # two trials of three workers
    assert first.arms["agents-3"].uncertain_microusd == 6
    assert first.arms["agents-1"].reliable == 2 and first.arms["agents-1"].infrastructure == 0


async def test_a_spend_cap_halt_skips_the_boundary_check(tmp_path):
    called = []

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt("behavioral_failure")

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=2, arms=Arms(widths=(1,))),
        prepare,
        tmp_path / "out",
        spend_cap_hit=lambda: True,
        at_boundary=lambda boundary: called.append(boundary),
    )
    assert run["halted"]["rule"] == "R1" and called == []


# --- pins and times in run.json (G14) ---------------------------------------------------


async def test_run_json_records_the_pins_and_the_utc_start_and_end(tmp_path):
    from datetime import UTC, datetime

    times = iter(
        [datetime(2026, 12, 6, 9, 0, tzinfo=UTC), datetime(2026, 12, 6, 10, 30, tzinfo=UTC)]
    )
    pins = {"git_commit": "c" * 40, "image_digest": "sha256:" + "d" * 64}

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt(
                "completed", objectives=("cart",), reports=(fixture_report(verified=False),)
            )

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms(widths=(1,))),
        prepare,
        tmp_path / "out",
        pins=pins,
        clock=lambda: next(times),
    )
    (saved,) = (tmp_path / "out").glob("*/run.json")
    recorded = json.loads(saved.read_text())
    assert recorded["pins"] == pins
    assert recorded["started_utc"] == "2026-12-06T09:00:00+00:00"
    assert recorded["finished_utc"] == "2026-12-06T10:30:00+00:00"
    assert len(recorded["manifest_sha256"]) == 64
    assert (run["started_utc"], run["finished_utc"], run["pins"]) == (
        recorded["started_utc"],
        recorded["finished_utc"],
        pins,
    )


async def test_a_naive_clock_is_refused(tmp_path):
    from datetime import datetime

    @asynccontextmanager
    async def prepare(scenario):
        yield None

    with pytest.raises(ValueError, match="clock_not_utc"):
        await run_experiment(
            plan(tmp_path, repetitions=1),
            prepare,
            tmp_path / "out",
            clock=lambda: datetime(2026, 12, 6, 9, 0),
        )


# --- review of #134 ----------------------------------------------------------------------


async def test_a_model_side_journey_timeout_counts_toward_r5_not_r4(tmp_path):
    # The executor's own "timeout" is a journey that ran out of time (section 5: model side).
    from src.evaluation.stop_rules import StopRules

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            return WorkerReceipt("timeout")

        yield execute

    verdicts = []
    run = await run_experiment(
        plan(tmp_path, repetitions=3, arms=Arms(widths=(1, 3))),
        prepare,
        tmp_path / "out",
        on_trial=verdicts.append,
        at_boundary=StopRules(run_cap_microusd=900),
    )
    assert (run["halted"]["rule"], run["halted"]["repetition"]) == ("R5", 2)
    for arm in run["arms"].values():
        assert arm["infrastructure_trials"] == 0
        assert arm["reliable_trials"] == 0
    assert not any(verdict.infrastructure for verdict in verdicts)


@pytest.mark.parametrize("fault", ["deadline", "raised", "cancelled"])
async def test_an_interrupted_worker_is_infrastructure(tmp_path, fault):
    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            if fault == "deadline":
                await asyncio.sleep(5)
            if fault == "cancelled":
                raise asyncio.CancelledError
            raise RuntimeError("broker down")

        yield execute

    verdicts = []
    run = await run_experiment(
        plan(tmp_path, repetitions=1, arms=Arms(widths=(1,)), budget=Budget(1, 1, 1, 1, 0.05)),
        prepare,
        tmp_path / "out",
        on_trial=verdicts.append,
    )
    assert run["arms"]["agents-1"]["infrastructure_trials"] == 2
    assert all(verdict.infrastructure for verdict in verdicts)


async def test_r2_sees_an_interrupted_workers_ledger_hold_that_its_receipt_drops(tmp_path):
    # Each worker reserves 100 in the run's ledger account and is then cut off by the trial
    # deadline: its receipt says cost 0. Receipts alone would show no spend and halt on R4.
    from src.control_plane.budget import Account, BudgetLedger, RateCard
    from src.evaluation.stop_rules import LedgerSpend, StopRules

    ledger = BudgetLedger(str(tmp_path / "ledger.sqlite3"))
    rates = RateCard("openai", "m", "v1", 1, 5)
    reserved = []

    @asynccontextmanager
    async def prepare(scenario):
        async def execute(task):
            account = Account("tenant", f"job{len(reserved)}", "live-1000")
            ledger.configure(account, job_cap=1_000, run_cap=1_000)
            reserved.append(ledger.reserve(account, rates, 100, 0))
            await asyncio.sleep(5)

        yield execute

    run = await run_experiment(
        plan(tmp_path, repetitions=2, arms=Arms(widths=(1,)), budget=Budget(1, 1, 1, 1, 0.05)),
        prepare,
        tmp_path / "out",
        at_boundary=StopRules(
            run_cap_microusd=1_000, spend=LedgerSpend(ledger, "tenant", "live-1000")
        ),
    )
    # Two trials held 200; projected over four planned trials, 400 is under the cap of 1000.
    # R2 holds, so R4 fires on the interruptions. Now with a cap the projection passes:
    assert run["arms"]["agents-1"]["cost_microusd"] == 0
    assert run["halted"]["rule"] == "R4"
    run = await run_experiment(
        plan(tmp_path, repetitions=2, arms=Arms(widths=(1,)), budget=Budget(1, 1, 1, 1, 0.05)),
        prepare,
        tmp_path / "again",
        at_boundary=StopRules(
            run_cap_microusd=399, spend=LedgerSpend(ledger, "tenant", "live-1000")
        ),
    )
    assert run["halted"]["rule"] == "R2"
    assert run["halted"]["detail"]["spend_microusd"] == 200  # this run's holds only
