"""Load the web tier's operator tokens: web username -> that operator's own API bearer token.

The file holds credentials, so it gets the same checks as the API's `QA_OPERATOR_TOKENS` file:
an absolute path outside the checkout, a regular file (not a symlink) owned by this user with no
group or other permissions, a size cap, and no duplicate usernames. Any problem raises one
sanitized error that names neither the path nor anything in the file.
"""

import json
import os
import stat
from pathlib import Path
from typing import Any

_REPOSITORY = Path(__file__).resolve().parents[2]
_MAX_BYTES = 64 * 1024
INVALID = "invalid_operator_configuration"


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(INVALID)
        result[key] = value
    return result


def valid_token(token: str) -> bool:
    """The API's token rule: at least 32 printable ASCII characters, no spaces."""
    return len(token) >= 32 and token.isascii() and all(33 <= ord(c) <= 126 for c in token)


def load_operator_file(path: Path) -> dict[str, str]:
    try:
        if not path.is_absolute() or path.resolve().is_relative_to(_REPOSITORY):
            raise ValueError(INVALID)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            metadata = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077
            ):
                raise ValueError(INVALID)
            raw = source.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError(INVALID)
        loaded = json.loads(raw, object_pairs_hook=_no_duplicates)
        if not isinstance(loaded, dict) or not all(
            isinstance(name, str) and name and isinstance(token, str) and valid_token(token)
            for name, token in loaded.items()
        ):
            raise ValueError(INVALID)
        return loaded
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError(INVALID) from None
