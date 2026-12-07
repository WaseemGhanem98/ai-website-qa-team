"""Run the web tier on loopback in front of a running control-plane API.

    uv run python -m frontend.web.users alice --tenant team-a     # once, prompts for a password
    uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000
    QA_BENCHMARK_KIND=shop uv run python -m scripts.run_web    # offers Login, Search and Cart
    QA_BENCHMARK_KIND=oscar uv run python -m scripts.run_web   # local Oscar shop: Search, Cart

Bind to loopback only: there is no TLS here. Use --secure-cookies behind an HTTPS proxy.

Operator approvals (#7) are opt-in. `--operators PATH` names a JSON file mapping each
operator's web username to their own API bearer token:
`{"alice": "<the token the API maps to tenant team-a, actor alice>"}`. The file must be an
absolute path outside the repository, owned by you, mode 0600. `--api` must then be a loopback
origin such as `http://127.0.0.1:8000`. Only those users see the Approvals page, and the tokens
never reach the browser.
"""

import argparse
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import get_args

import uvicorn
from fastapi import FastAPI

from benchmark.oscar.controls import OSCAR_CONTROLS
from benchmark.shop.controls import SHOP_CONTROLS, Control
from frontend.web.app import create_web
from frontend.web.operators import load_operator_file
from frontend.web.users import UserStore
from src.control_plane.models import Journey

_JOURNEYS = frozenset(get_args(Journey))
# Match the API: shop mode runs every journey, the login fixture only Login.
_DEFAULT_JOURNEYS = {"shop": "login,search,cart", "oscar": "search,cart", "login-fixture": "login"}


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
    detector = "ai-model" if environ.get("QA_SHOP_DETECTOR") == "ai-model" else "scripted"
    parser.set_defaults(
        kind=kind,
        detector=detector,
        deep_scan_token=environ.get("QA_DEEP_SCAN_TOKEN"),
        ai_job_cap=int(environ.get("QA_AI_JOB_CAP_MICROUSD", "500000")),
        ai_total_cap=int(environ.get("QA_AI_RUN_CAP_MICROUSD", "5000000")),
    )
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


def site_controls(kind: str) -> Mapping[str, Mapping[str, Control]]:
    """The named controls of the site QA_BENCHMARK_KIND selects, to write out detector steps."""
    return OSCAR_CONTROLS if kind == "oscar" else SHOP_CONTROLS


def site_name(kind: str) -> str:
    """What job pages call the target, so a run on Oscar is not presented as the benchmark."""
    return (
        "Local Django Oscar shop (open source, unmodified)"
        if kind == "oscar"
        else "Offline benchmark"
    )


def _create(args: argparse.Namespace) -> FastAPI:
    return create_web(
        users=UserStore(args.db),
        api_url=args.api,
        target_url=args.target,
        artifacts=Path(args.artifacts),
        secure_cookies=args.secure_cookies,
        journeys=args.journeys,
        operator_tokens=_operators(args.operators),
        controls=site_controls(args.kind),
        site_name=site_name(args.kind),
        detector=args.detector,
        deep_scan_token=args.deep_scan_token,
        ai_job_cap=args.ai_job_cap,
        ai_total_cap=args.ai_total_cap,
    )


def _operators(path: Path | None) -> dict[str, str] | None:
    return None if path is None else load_operator_file(path)


if __name__ == "__main__":
    main()
