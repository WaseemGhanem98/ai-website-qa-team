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
