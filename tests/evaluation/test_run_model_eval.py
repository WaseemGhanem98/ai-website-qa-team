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


@pytest.mark.parametrize("cap", ["0", "-1", "20.01", "nan"])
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
