"""How to run the local Oscar shop: its own interpreter, loopback only, state under var/.

The shop runs in `var/oscar/.venv` (installed by scripts/setup_oscar.py), never in the project
environment, so Django and Oscar are not project dependencies.
"""

import os
import secrets
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "var" / "oscar"


def python(state: Path = STATE) -> Path:
    return state / ".venv" / "bin" / "python"


def installed(state: Path = STATE) -> bool:
    """True once setup has run: the shop's interpreter and seeded database both exist."""
    return python(state).is_file() and (state / "db.sqlite3").is_file()


def command(port: int, state: Path = STATE) -> list[str]:
    return [
        str(python(state)),
        "-m",
        "django",
        "runserver",
        f"127.0.0.1:{port}",
        "--insecure",  # serve Oscar's own CSS with DEBUG off
        "--noreload",
        "--settings",
        "benchmark.oscar_site.settings",
    ]


def environment(data: Path, base: Mapping[str, str] = os.environ) -> dict[str, str]:
    """`base` plus the shop's state directory (database, media), a fresh key and the repo."""
    return {
        **base,
        "QA_OSCAR_DIR": str(data),
        "QA_OSCAR_SECRET": secrets.token_urlsafe(48),
        "PYTHONPATH": str(ROOT),
    }
