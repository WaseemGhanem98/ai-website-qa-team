"""Run the web tier on loopback in front of a running control-plane API.

    uv run python -m frontend.web.users alice --tenant team-a     # once, prompts for a password
    uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000
    QA_BENCHMARK_KIND=shop uv run python -m scripts.run_web    # offers Login, Search and Cart

Bind to loopback only: there is no TLS here. Use --secure-cookies behind an HTTPS proxy.

Operator approvals (#7) are opt-in. `--operators PATH` names a JSON file, kept outside the
repository, mapping each operator's web username to their own API bearer token:
`{"alice": "<the token the API maps to alice's tenant and actor>"}`. Only those users see the
Approvals page, and the tokens never reach the browser.
"""

import argparse
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import get_args

import uvicorn
from fastapi import FastAPI

from frontend.web.app import create_web
from frontend.web.users import UserStore
from src.control_plane.models import Journey

_JOURNEYS = frozenset(get_args(Journey))
# Match the API: shop mode runs every journey, the login fixture only Login.
_DEFAULT_JOURNEYS = {"shop": "login,search,cart", "login-fixture": "login"}


def build_web(
    argv: Sequence[str] | None = None, environ: Mapping[str, str] = os.environ
) -> FastAPI:
    """The web app exactly as `python -m scripts.run_web` would serve it."""
    return _create(_parse(argv, environ))


def _journeys(value: str) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(name.strip() for name in value.split(",") if name.strip()))
    unknown = [name for name in names if name not in _JOURNEYS]
    if not names or unknown:
        raise argparse.ArgumentTypeError(
            f"journeys must be a comma-separated subset of {sorted(_JOURNEYS)}"
        )
    return names


def _parse(argv: Sequence[str] | None, environ: Mapping[str, str]) -> argparse.Namespace:
    kind = environ.get("QA_BENCHMARK_KIND", "login-fixture")
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8003)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--target", default=environ.get("QA_BENCHMARK_URL", "http://127.0.0.1:8001")
    )
    parser.add_argument("--db", default="var/web.sqlite3")
    parser.add_argument("--artifacts", default=environ.get("QA_ARTIFACTS", "var/artifacts"))
    parser.add_argument(
        "--journeys",
        type=_journeys,
        default=_journeys(_DEFAULT_JOURNEYS.get(kind, "login")),
        help="comma-separated; defaults to every journey QA_BENCHMARK_KIND runs",
    )
    parser.add_argument("--secure-cookies", action="store_true")
    parser.add_argument("--operators", type=Path, help="JSON file: username -> API bearer token")
    return parser.parse_args(argv)


def server_config(app: FastAPI, port: int) -> uvicorn.Config:
    """The uvicorn settings `main` serves with, shared with the tests.

    Forwarded headers stay off. uvicorn trusts them from 127.0.0.1 by default, and on
    loopback every client is 127.0.0.1, so any client could choose its login-limit key.
    """
    return uvicorn.Config(app, host="127.0.0.1", port=port, proxy_headers=False)


def main() -> None:
    args = _parse(None, os.environ)
    uvicorn.Server(server_config(_create(args), args.port)).run()


def _create(args: argparse.Namespace) -> FastAPI:
    return create_web(
        users=UserStore(args.db),
        api_url=args.api,
        target_url=args.target,
        artifacts=Path(args.artifacts),
        secure_cookies=args.secure_cookies,
        journeys=args.journeys,
        operator_tokens=_operators(args.operators),
    )


def _operators(path: Path | None) -> dict[str, str] | None:
    if path is None:
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict) or not all(
        isinstance(name, str) and isinstance(token, str) for name, token in loaded.items()
    ):
        raise ValueError("invalid_operator_token")
    return loaded


if __name__ == "__main__":
    main()
