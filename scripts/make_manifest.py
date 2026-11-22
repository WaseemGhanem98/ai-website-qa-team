"""Write a hidden evaluation manifest outside the repository.

    uv run python -m scripts.make_manifest ~/qa-private/manifest.json

Layout: three clean scenarios per journey and one scenario per seeded defect, in a
seeded random order. Only the printed SHA-256 belongs in run receipts.
"""

import argparse
import json
import random
from pathlib import Path

from benchmark.shop.defects import DEFECTS
from benchmark.shop.manifest import REPOSITORY, load_manifest, manifest_hash


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    path = args.path.expanduser().resolve()
    if path.is_relative_to(REPOSITORY):
        parser.error("the manifest must live outside the repository")
    scenarios = [
        {"id": f"clean-{journey}-{n}", "defects": []}
        for journey in ("login", "search", "cart")
        for n in (1, 2, 3)
    ]
    scenarios += [{"id": f"s-{index:02d}", "defects": [d]} for index, d in enumerate(DEFECTS)]
    random.Random(args.seed).shuffle(scenarios)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump({"version": 1, "scenarios": scenarios}, handle, indent=2)
    load_manifest(path)
    print(f"wrote {len(scenarios)} scenarios; sha256 {manifest_hash(path)}")


if __name__ == "__main__":
    main()
