"""The study's pins (G14, check D2): what run.json records about the code and inputs it ran."""

import hashlib
import subprocess

import pytest

from benchmark.shop.manifest import REPOSITORY
from src.evaluation import pins

BLIND_PLANS = "c18ba7ea6940691f5184790c12294caa6670d7e754da73f0caa8f7641d832831"


def test_the_pins_name_the_commit_and_hash_the_plans_controls_and_properties():
    recorded = pins.study_pins(None)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=REPOSITORY, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert recorded["git_commit"] == head
    assert isinstance(recorded["git_dirty"], bool)
    # The same digest tests/benchmark/test_blind_plans.py pins.
    assert recorded["plans_sha256"] == BLIND_PLANS
    for key, path in (
        ("controls_sha256", "benchmark/shop/controls.py"),
        ("properties_sha256", "benchmark/shop/properties.py"),
    ):
        assert recorded[key] == hashlib.sha256((REPOSITORY / path).read_bytes()).hexdigest()
    assert recorded["image_digest"] is None


def test_a_changed_control_or_property_file_changes_its_pin(tmp_path, monkeypatch):
    before = pins.study_pins(None)
    for name in ("CONTROLS", "PROPERTIES"):
        original = getattr(pins, name)
        changed = tmp_path / original.name
        changed.write_bytes(original.read_bytes() + b"\n")
        monkeypatch.setattr(pins, name, changed)
    after = pins.study_pins(None)
    assert after["controls_sha256"] != before["controls_sha256"]
    assert after["properties_sha256"] != before["properties_sha256"]
    assert after["plans_sha256"] == before["plans_sha256"]


def test_a_changed_plan_changes_its_pin(monkeypatch):
    from src.harnesses import live_shop

    plans = dict(live_shop.TEST_PLANS)
    plans["cart"] += " "
    monkeypatch.setattr(pins, "TEST_PLANS", plans)
    assert pins.study_pins(None)["plans_sha256"] != BLIND_PLANS


def test_the_image_digest_is_recorded_as_given():
    digest = "sha256:" + "0123456789abcdef" * 4
    assert pins.study_pins(digest)["image_digest"] == digest


@pytest.mark.parametrize(
    "digest",
    [
        "",
        "sha256:" + "a" * 63,
        "sha256:" + "A" * 64,
        "md5:" + "a" * 64,
        "a" * 64,
        "sha256:" + "a" * 64 + "\n",
    ],
)
def test_a_malformed_image_digest_is_refused(digest):
    with pytest.raises(ValueError, match="invalid_image_digest"):
        pins.study_pins(digest)


def test_without_git_the_commit_is_recorded_as_unknown(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(pins.subprocess, "run", missing)
    recorded = pins.study_pins(None)
    assert (recorded["git_commit"], recorded["git_dirty"]) == (None, None)


def test_a_dirty_tree_is_recorded(monkeypatch):
    real = subprocess.run

    def run(command, **kwargs):
        if "status" in command:
            return subprocess.CompletedProcess(command, 0, stdout=" M src/x.py\n", stderr="")
        return real(command, **kwargs)

    monkeypatch.setattr(pins.subprocess, "run", run)
    assert pins.study_pins(None)["git_dirty"] is True


# --- review of #134 ----------------------------------------------------------------------


def test_the_decoy_split_and_its_checks_are_pinned():
    # Which properties are decoys, and how each is checked, live in assertions.py and in
    # oracles.py's DECOY_ORACLES. The pin is over the real and decoy list, so both are hashed.
    recorded = pins.study_pins(None)
    for key, path in (
        ("assertions_sha256", "benchmark/shop/assertions.py"),
        ("oracles_sha256", "benchmark/shop/oracles.py"),
    ):
        assert recorded[key] == hashlib.sha256((REPOSITORY / path).read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("name", "key"), [("ORACLES", "oracles_sha256"), ("ASSERTIONS", "assertions_sha256")]
)
def test_a_decoy_change_alters_the_pin(tmp_path, monkeypatch, name, key):
    before = pins.study_pins(None)
    original = getattr(pins, name)
    text = original.read_text()
    decoy = '"decoy.cart.prices_match_catalog"'
    assert text.count(decoy) == 1
    changed = tmp_path / original.name
    changed.write_text(text.replace(decoy, '"decoy.cart.prices_match_catalog_v2"'))
    monkeypatch.setattr(pins, name, changed)
    after = pins.study_pins(None)
    assert after[key] != before[key]
    assert {k: v for k, v in after.items() if k != key} == {
        k: v for k, v in before.items() if k != key
    }


def _repository(tmp_path):
    def git(*arguments):
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / ".gitignore").write_text("ignored.txt\n")
    (tmp_path / "kept.py").write_text("x = 1\n")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "c")
    return tmp_path


def test_an_untracked_file_makes_the_tree_dirty_and_an_ignored_one_does_not(tmp_path, monkeypatch):
    monkeypatch.setattr(pins, "REPOSITORY", _repository(tmp_path))
    assert pins.study_pins(None)["git_dirty"] is False
    (tmp_path / "ignored.txt").write_text("scratch\n")
    assert pins.study_pins(None)["git_dirty"] is False
    (tmp_path / "new_module.py").write_text("y = 2\n")
    assert pins.study_pins(None)["git_dirty"] is True
