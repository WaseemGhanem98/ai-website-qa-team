"""Bounded, attempt-owned evidence reads shared by the worker and verification boundary."""

import json
import re
from pathlib import Path
from typing import Any


class EvidenceError(ValueError):
    pass


def attempt_file(root: Path, job_id: str, attempt: int, path: Path) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id) or attempt < 1:
        raise EvidenceError("invalid_evidence_identity")
    owned = root.resolve() / job_id / str(attempt)
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise EvidenceError("evidence_missing") from None
    if not resolved.is_relative_to(owned) or not resolved.is_file():
        raise EvidenceError("evidence_outside_attempt")
    return resolved


def read_attempt_actions(root: Path, job_id: str, attempt: int) -> dict[int, dict[str, Any]]:
    path = attempt_file(root, job_id, attempt, root / job_id / str(attempt) / "actions.jsonl")
    limit = 2 * 1024 * 1024
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise EvidenceError("action_log_too_large")
        entries: dict[int, dict[str, Any]] = {}
        for line in data.splitlines():
            row = json.loads(line)
            if not isinstance(row, dict):
                raise EvidenceError("invalid_action_log")
            index = row.get("action_id")
            if (
                row.get("job_id") != job_id
                or row.get("attempt") != attempt
                or type(index) is not int
                or index <= 0
                or index in entries
                or not isinstance(row.get("kind"), str)
                or not isinstance(row.get("outcome"), str)
            ):
                raise EvidenceError("invalid_action_log")
            entries[index] = row
        return entries
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise EvidenceError("invalid_action_log") from None
