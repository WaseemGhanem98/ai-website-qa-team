"""Shared transactional helpers for operator-owned policy records."""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_LIMIT = 10**12


def identifier(value: str) -> None:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("invalid_policy_identifier")


def nonnegative(value: int) -> None:
    if type(value) is not int or not 0 <= value <= _LIMIT:
        raise ValueError("invalid_policy_quantity")


@contextmanager
def transaction(path: str) -> Iterator[sqlite3.Connection]:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()
