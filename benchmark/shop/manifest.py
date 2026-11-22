"""Hidden evaluation manifest: which defects are active in each scenario.

The manifest lives outside the repository and outside every worker's context.
Run receipts record only its SHA-256, never its content.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import ValidationError, field_validator

from benchmark.shop.defects import DEFECTS
from src.control_plane.models import StrictModel

REPOSITORY = Path(__file__).resolve().parents[2]


class ManifestError(ValueError):
    pass


class Scenario(StrictModel):
    id: str
    defects: tuple[str, ...]

    @field_validator("id")
    @classmethod
    def simple_id(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", value):
            raise ValueError("invalid scenario id")
        return value

    @field_validator("defects")
    @classmethod
    def known_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not set(value) <= DEFECTS.keys():
            raise ValueError("defects must be unique catalog ids")
        return value


class Manifest(StrictModel):
    version: Literal[1]
    scenarios: tuple[Scenario, ...]

    @field_validator("scenarios")
    @classmethod
    def unique_ids(cls, value: tuple[Scenario, ...]) -> tuple[Scenario, ...]:
        ids = [scenario.id for scenario in value]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("scenarios must be non-empty with unique ids")
        return value

    def oracle_for(self, defect: str) -> str:
        return DEFECTS[defect].oracle


def load_manifest(path: Path) -> Manifest:
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(REPOSITORY):
        raise ManifestError("inside_repository")
    try:
        return Manifest.model_validate(json.loads(resolved.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as error:
        raise ManifestError("invalid_manifest") from error


def manifest_hash(path: Path) -> str:
    return hashlib.sha256(path.expanduser().resolve().read_bytes()).hexdigest()
