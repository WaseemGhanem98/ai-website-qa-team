"""Load private operator credentials for the trusted localhost API at startup."""

import json
import os
import stat
from pathlib import Path
from typing import Any

from src.api.operator import OperatorIdentity, validate_tokens

_REPOSITORY = Path(__file__).resolve().parents[2]
_MAX_CONFIG_BYTES = 64 * 1024


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_operator_field")
        result[key] = value
    return result


def load_operator_tokens() -> dict[str, OperatorIdentity] | None:
    configured = os.getenv("QA_OPERATOR_TOKENS")
    if configured is None:
        return None
    try:
        path = Path(configured)
        if not path.is_absolute() or path.resolve().is_relative_to(_REPOSITORY):
            raise ValueError("invalid_operator_path")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            metadata = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077
            ):
                raise ValueError("invalid_operator_permissions")
            raw = source.read(_MAX_CONFIG_BYTES + 1)
        if len(raw) > _MAX_CONFIG_BYTES:
            raise ValueError("operator_configuration_too_large")
        entries = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(entries, dict):
            raise ValueError("invalid_operator_entries")
        tokens = {token: OperatorIdentity(**fields) for token, fields in entries.items()}
        validate_tokens(tokens)
        return tokens
    except (OSError, ValueError, RuntimeError, TypeError, RecursionError):
        raise ValueError("invalid_operator_configuration") from None
