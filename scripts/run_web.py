"""Run the web tier on loopback in front of a running control-plane API.

    uv run python -m frontend.web.users alice --tenant team-a     # once, prompts for a password
    uv run python -m scripts.run_web --port 8003 --api http://127.0.0.1:8000

Bind to loopback only: there is no TLS here. Use --secure-cookies behind an HTTPS proxy.
"""

import argparse
import os
from pathlib import Path

import uvicorn

from frontend.web.app import create_web
from frontend.web.users import UserStore


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8003)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--target", default=os.getenv("QA_BENCHMARK_URL", "http://127.0.0.1:8001"))
    parser.add_argument("--db", default="var/web.sqlite3")
    parser.add_argument("--artifacts", default=os.getenv("QA_ARTIFACTS", "var/artifacts"))
    parser.add_argument("--secure-cookies", action="store_true")
    args = parser.parse_args()
    web = create_web(
        users=UserStore(args.db),
        api_url=args.api,
        target_url=args.target,
        artifacts=Path(args.artifacts),
        secure_cookies=args.secure_cookies,
    )
    uvicorn.run(web, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
