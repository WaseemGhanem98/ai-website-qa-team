"""What a study run records about the code and inputs it ran (preregistration check D2).

- `git_commit`: `git rev-parse HEAD` of the repository, and `git_dirty` when a tracked file
  differs from it or a file that git does not ignore is untracked. Both are null where git cannot answer (for example a container without
  git); then check D2 fails and the run is not the study's.
- `plans_sha256`: sha256 of the AI test plans as canonical JSON, the digest that
  `tests/benchmark/test_blind_plans.py` pins.
- `controls_sha256`, `properties_sha256`: sha256 of the bytes of `benchmark/shop/controls.py`
  and `benchmark/shop/properties.py` (the public property catalog, real and decoy).
- `assertions_sha256`, `oracles_sha256`: sha256 of the bytes of `benchmark/shop/assertions.py`
  (how each property, decoys included, is checked and which oracle it maps to) and
  `benchmark/shop/oracles.py` (`DECOY_ORACLES`, the ids that score nothing). With the catalog
  they pin the real and decoy split.
- `image_digest`: the Linux host image, as the operator passes it with `--image-digest`
  (`docker image inspect --format '{{.Id}}' <image>`), or null. Nothing inside a container
  can read its own image digest, so it is given, not discovered.

The manifest's hash is recorded by the runner as `manifest_sha256`.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from benchmark.shop.manifest import REPOSITORY
from src.harnesses.live_shop import TEST_PLANS

CONTROLS = REPOSITORY / "benchmark" / "shop" / "controls.py"
PROPERTIES = REPOSITORY / "benchmark" / "shop" / "properties.py"
ASSERTIONS = REPOSITORY / "benchmark" / "shop" / "assertions.py"
ORACLES = REPOSITORY / "benchmark" / "shop" / "oracles.py"
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def image_digest(text: str) -> str:
    if not _DIGEST.fullmatch(text):
        raise ValueError("invalid_image_digest")
    return text


def _git(*arguments: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", *arguments],
            cwd=REPOSITORY,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def study_pins(digest: str | None) -> dict[str, object]:
    head = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=all")
    plans = json.dumps(TEST_PLANS, sort_keys=True).encode()
    return {
        "git_commit": head.strip() if head else None,
        "git_dirty": bool(status.strip()) if status is not None and head else None,
        "plans_sha256": hashlib.sha256(plans).hexdigest(),
        "controls_sha256": _file(CONTROLS),
        "properties_sha256": _file(PROPERTIES),
        "assertions_sha256": _file(ASSERTIONS),
        "oracles_sha256": _file(ORACLES),
        "image_digest": None if digest is None else image_digest(digest),
    }
