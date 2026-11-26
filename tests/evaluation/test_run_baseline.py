"""The scripted-reference command keeps hidden labels on the trusted side.

The first test drives real Chromium through the detector, verifier and gate on a
public two-scenario manifest. The rest use a fixture prepare() or fail before any
browser starts.
"""

import asyncio
import json
import subprocess
import sys
import tempfile
from contextlib import asynccontextmanager

import pytest

from benchmark.shop.manifest import REPOSITORY, Manifest, Scenario, manifest_hash
from scripts import run_baseline
from src.evaluation.runner import WorkerReceipt

SEEDED = "cart.total_ignores_quantity"


def _manifest(path, scenarios):
    path.write_text(Manifest(version=1, scenarios=scenarios).model_dump_json())
    return path


def _public(tmp_path):
    return _manifest(
        tmp_path / "public.json",
        (Scenario(id="public-clean", defects=()), Scenario(id="public-cart", defects=(SEEDED,))),
    )


def test_reference_reports_per_scenario_aggregates_without_labels(tmp_path, capsys):
    manifest = _public(tmp_path)
    code = run_baseline.main([str(manifest), str(tmp_path / "out"), "--repetitions", "2"])
    out, err = capsys.readouterr()
    assert code == 0
    summary = json.loads(out)
    assert summary["label"] == "scripted reference (benchmark-aware, journey-level credit)"
    assert summary["credit_basis"] == "journey_oracle"
    assert summary["manifest_sha256"] == manifest_hash(manifest)
    assert summary["repetitions"] == 2
    assert (summary["seeded_detected_every_repetition"], summary["seeded_scenarios"]) == (1, 1)
    assert (summary["clean_with_any_false_positive"], summary["clean_scenarios"]) == (0, 1)
    assert (summary["scenarios_identical"], summary["scenarios"]) == (2, 2)
    assert (summary["reliable_trials"], summary["attempted_trials"]) == (4, 4)
    assert summary["flake_rate_upper_95"] == 0.5271  # exact one-sided 95%, 0 of 4 flaky
    assert summary["cost_microusd"] == 0
    for label in (SEEDED, "public-clean", "public-cart"):
        assert label not in out and label not in err
    receipts = "".join(p.read_text() for p in (tmp_path / "out").rglob("*.json"))
    for label in (SEEDED, "public-clean", "public-cart"):
        assert label not in receipts


def _refuse_browsers(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("an experiment started")

    monkeypatch.setattr(run_baseline, "run_experiment", forbidden)


def test_output_inside_repository_is_refused_before_any_trial(tmp_path, monkeypatch):
    _refuse_browsers(monkeypatch)
    manifest = _public(tmp_path)
    with pytest.raises(SystemExit, match="^output_inside_repository$"):
        run_baseline.main([str(manifest), str(REPOSITORY / "var" / "reference")])


def test_symlinked_output_into_repository_is_refused(tmp_path, monkeypatch):
    _refuse_browsers(monkeypatch)
    manifest = _public(tmp_path)
    link = tmp_path / "looks-outside"
    link.symlink_to(REPOSITORY, target_is_directory=True)
    with pytest.raises(SystemExit, match="^output_inside_repository$"):
        run_baseline.main([str(manifest), str(link / "var" / "reference")])


def test_manifest_inside_repository_is_refused(tmp_path, monkeypatch):
    _refuse_browsers(monkeypatch)
    with pytest.raises(SystemExit, match="^manifest_error: inside_repository$"):
        run_baseline.main([str(REPOSITORY / "pyproject.toml"), str(tmp_path / "out")])


def test_invalid_manifest_exits_without_echoing_its_contents(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({"version": 1, "scenarios": [{"id": "s-01", "defects": ["hidden.label_x"]}]})
    )
    run = subprocess.run(
        [sys.executable, "-m", "scripts.run_baseline", str(bad), str(tmp_path / "out")],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode != 0
    assert run.stderr.strip() == "manifest_error: invalid_manifest"
    assert "hidden.label_x" not in run.stdout + run.stderr
    assert not (tmp_path / "out").exists()


ALL = ("login", "search", "cart")


def _report(*, verified):
    finding = {
        "finding_id": "f1",
        "journey": "cart",
        "title": "Fixture",
        "severity": "high",
        "claim": "The total looks wrong.",
        "steps": [],
        "expected": "x",
        "observed": "y",
        "oracle_id": "cart.total_reflects_quantity",
        "detector_evidence": [],
        "verifier_evidence": [],
    }
    return {
        "job_id": "a" * 32,
        "generated_at": "2026-11-24T00:00:00+00:00",
        "verified": [finding] if verified else [],
        "unresolved": [],
        "counts": {"verified": int(verified), "unresolved": 0},
        "attempt": 1,
        "invalid_findings": [],
    }


def _fake(receipt_for):
    """A prepare() whose receipts come from receipt_for(scenario, call_number)."""
    calls = []

    @asynccontextmanager
    async def prepare(scenario):
        calls.append(scenario.id)
        receipt = receipt_for(scenario, len(calls))
        if receipt == "session_fails":
            raise RuntimeError(f"fixture failed for {scenario.defects}")

        async def execute(task):
            return receipt

        yield execute

    return prepare


def _found(*, verified, actions=0):
    return WorkerReceipt(
        outcome="completed",
        objectives=ALL,
        reports=(_report(verified=verified),),
        actions=actions,
    )


def _reference(tmp_path, prepare, repetitions=2):
    return asyncio.run(
        run_baseline.reference(
            _public(tmp_path), tmp_path / "out", repetitions=repetitions, prepare=prepare
        )
    )


def test_summary_has_no_pooled_report_and_names_its_condition(tmp_path):
    summary = _reference(tmp_path, _fake(lambda s, n: _found(verified=bool(s.defects))))
    assert summary["condition"] == "scripted_reference"
    assert "runner_report" not in summary and "metrics" not in json.dumps(summary)
    assert (summary["seeded_detected_every_repetition"], summary["scenarios_identical"]) == (1, 2)
    assert summary["unscored_trials"] == 0
    assert summary["scenarios_fully_scored"] == 2
    assert summary["flake_rate_upper_95"] == 0.5271


def test_a_detection_that_varies_is_neither_every_repetition_nor_identical(tmp_path):
    seen = {}

    def varying(scenario, number):
        seen.setdefault(scenario.id, 0)
        seen[scenario.id] += 1
        return _found(verified=bool(scenario.defects) and seen[scenario.id] == 1)

    summary = _reference(tmp_path, _fake(varying))
    assert summary["seeded_detected_every_repetition"] == 0
    assert summary["seeded_detected_any_repetition"] == 1
    assert summary["scenarios_identical"] == 1  # only the clean scenario
    assert summary["reliable_trials"] == 4  # reliability is not recall


def test_a_clean_finding_counts_as_a_false_positive(tmp_path):
    summary = _reference(tmp_path, _fake(lambda s, n: _found(verified=True)))
    assert (summary["clean_with_any_false_positive"], summary["clean_scenarios"]) == (1, 1)


def test_trials_the_runner_rejects_are_unscored_even_if_the_worker_found_the_defect(tmp_path):
    over = run_baseline._actions() + 1
    summary = _reference(tmp_path, _fake(lambda s, n: _found(verified=True, actions=over)))
    assert (summary["reliable_trials"], summary["attempted_trials"]) == (0, 4)
    assert summary["unscored_trials"] == 4
    assert summary["seeded_detected_every_repetition"] == 0
    assert summary["seeded_detected_any_repetition"] == 0
    assert summary["clean_with_any_false_positive"] == 0
    assert summary["scenarios_identical"] == 0
    assert summary["scenarios_fully_scored"] == 0
    assert summary["flake_rate_upper_95"] == 1.0


def test_a_failed_session_is_unscored_and_its_message_stays_private(tmp_path, capsys):
    def flaky(scenario, number):
        return "session_fails" if number == 1 else _found(verified=bool(scenario.defects))

    summary = _reference(tmp_path, _fake(flaky))
    assert (summary["reliable_trials"], summary["unscored_trials"]) == (3, 1)
    assert summary["scenarios_fully_scored"] == 1  # an unmeasured trial is not a pass
    assert summary["scenarios_identical"] == 1
    out, err = capsys.readouterr()
    assert SEEDED not in out + err + json.dumps(summary)


def test_the_aggregate_follows_verdicts_not_trial_file_names(tmp_path, monkeypatch):
    """Reversing which trial-*.json name holds which receipt changes no verdict."""
    real = run_baseline.run_experiment

    async def then_shuffle_receipts(experiment, prepare, output, **kwargs):
        result = await real(experiment, prepare, output, **kwargs)
        files = sorted((output / str(result["run_id"])).glob("trial-*.json"))
        assert len(files) == 4
        texts = [file.read_text() for file in files]
        for file, text in zip(files, reversed(texts), strict=True):
            file.write_text(text)
        return result

    monkeypatch.setattr(run_baseline, "run_experiment", then_shuffle_receipts)
    failed = []

    def cart_fails_once(scenario, number):
        if scenario.defects and not failed:
            failed.append(number)
            return "session_fails"  # an infrastructure trial: attempted, never scored
        return _found(verified=bool(scenario.defects))

    summary = _reference(tmp_path, _fake(cart_fails_once))
    assert (summary["reliable_trials"], summary["attempted_trials"]) == (3, 4)
    assert (summary["unscored_trials"], summary["flaky_trials"]) == (1, 1)
    assert summary["seeded_detected_every_repetition"] == 0  # one cart run is missing
    assert summary["seeded_detected_any_repetition"] == 1
    assert (summary["clean_with_any_false_positive"], summary["clean_scenarios"]) == (0, 1)
    assert (summary["scenarios_fully_scored"], summary["scenarios_identical"]) == (1, 1)


def test_a_scored_but_unreliable_verdict_is_unscored(tmp_path):
    """A worker that skips assigned journeys still gets a runner score, but no credit."""
    partial = WorkerReceipt(
        outcome="completed", objectives=("cart",), reports=(_report(verified=True),)
    )
    summary = _reference(tmp_path, _fake(lambda s, n: partial))
    assert (summary["reliable_trials"], summary["attempted_trials"]) == (0, 4)
    assert summary["unscored_trials"] == 4
    assert summary["seeded_detected_any_repetition"] == 0
    assert summary["clean_with_any_false_positive"] == 0


def test_flake_bound_is_the_exact_one_sided_clopper_pearson_limit():
    assert run_baseline.flake_upper_95(0, 0) is None
    assert run_baseline.flake_upper_95(0, 4) == round(1 - 0.05 ** (1 / 4), 4) == 0.5271
    assert run_baseline.flake_upper_95(0, 210) == round(1 - 0.05 ** (1 / 210), 4)
    assert run_baseline.flake_upper_95(1, 10) == 0.3942  # beta.ppf(0.95, 2, 9)
    assert run_baseline.flake_upper_95(5, 5) == 1.0


def test_an_exception_carrying_a_label_exits_with_its_type_only(tmp_path, monkeypatch):
    async def leaks(*args, **kwargs):
        raise RuntimeError(f"scenario public-cart has {SEEDED}")

    monkeypatch.setattr(run_baseline, "reference", leaks)
    with pytest.raises(SystemExit) as stopped:
        run_baseline.main([str(_public(tmp_path)), str(tmp_path / "out")])
    assert str(stopped.value) == "reference_run_failed: RuntimeError"
    assert stopped.value.__cause__ is None and stopped.value.__suppress_context__


def test_a_temporary_directory_inside_the_repository_is_refused(tmp_path, monkeypatch):
    _refuse_browsers(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(REPOSITORY / "var" / "tmp"))
    with pytest.raises(SystemExit, match="^scratch_inside_repository$"):
        run_baseline.main([str(_public(tmp_path)), str(tmp_path / "out")])


def test_a_scenario_counts_as_detected_only_when_every_seeded_defect_is_found(tmp_path):
    manifest = _manifest(
        tmp_path / "pair.json",
        (Scenario(id="pair", defects=(SEEDED, "search.drops_last_result")),),
    )
    summary = asyncio.run(
        run_baseline.reference(
            manifest, tmp_path / "out", prepare=_fake(lambda s, n: _found(verified=True))
        )
    )
    assert (summary["seeded_detected_every_repetition"], summary["seeded_scenarios"]) == (0, 1)


def test_a_temporary_directory_symlinked_into_the_repository_is_refused(tmp_path, monkeypatch):
    _refuse_browsers(monkeypatch)
    link = tmp_path / "tmp-looks-outside"
    link.symlink_to(REPOSITORY, target_is_directory=True)
    monkeypatch.setattr(tempfile, "tempdir", str(link))
    with pytest.raises(SystemExit, match="^scratch_inside_repository$"):
        run_baseline.main([str(_public(tmp_path)), str(tmp_path / "out")])
