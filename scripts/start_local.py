"""Foreground supervisor for the offline shop, API and Web services."""

import argparse
import asyncio
import fcntl
import importlib.util
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from decimal import Decimal
from http.client import HTTPConnection, HTTPException
from pathlib import Path

_LOOPBACK = "127.0.0.1"
# A Swarm has three specialists; more lanes than that would only add parallel spend.
_MAX_CONCURRENCY = 3
_PORTS = {"api": 8000, "shop": 8001, "admin": 8002, "web": 8003}
_HEALTH = {
    "api": ("/health", b"local-benchmark-only"),
    "shop": ("/", "· QA Shop</title>".encode()),
    "admin": ("/health", b'"defects"'),
    "web": ("/login", b'name="username"'),
}
# The local Django Oscar shop (benchmark/oscar_site) has no admin service on its own port.
_OSCAR_HEALTH = {
    **{name: check for name, check in _HEALTH.items() if name != "admin"},
    "shop": ("/basket/", b"Oscar test shop"),
}


def _health(site: str) -> dict[str, tuple[str, bytes]]:
    return dict(_OSCAR_HEALTH if site == "oscar" else _HEALTH)


_ENV_NAMES = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "XDG_CACHE_HOME",
    "PLAYWRIGHT_BROWSERS_PATH",
)


@dataclass
class Child:
    process: subprocess.Popen[bytes]
    name: str
    log: Path

    def check(self) -> None:
        if (code := self.process.poll()) is not None:
            raise RuntimeError(f"{self.name} exited with status {code}. See {self.log}.")


def _args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Start the scripted loopback QA application.")
    for service, port in _PORTS.items():
        parser.add_argument(f"--{service}-port", type=int, default=port)
    parser.add_argument("--state-dir", type=Path, default=Path("var"))
    parser.add_argument("--seed-cart", action="store_true", help="seed the Cart total defect")
    parser.add_argument(
        "--site",
        choices=("shop", "oscar"),
        default="shop",
        help="the benchmark shop, or the local Django Oscar shop (scripts/setup_oscar.py)",
    )
    parser.add_argument(
        "--concurrency",
        type=_concurrency,
        default=1,
        help="checks the API runs at once, 1 to 3; 3 runs a Swarm's three specialists together",
    )
    ai = parser.add_argument_group("AI model (paid; see README, 'Run with an AI model')")
    ai.add_argument(
        "--ai-model",
        action="store_true",
        help="detect with OpenAI gpt-5.4-mini instead of the scripted detector",
    )
    ai.add_argument("--ai-key-file", type=Path, default=Path("var/openai-api-key"))
    ai.add_argument("--ai-job-cap-usd", type=Decimal, default=Decimal("0.50"))
    ai.add_argument("--ai-total-cap-usd", type=Decimal, default=Decimal("5.00"))
    ai.add_argument(
        "--deep-scan-cap-usd",
        type=Decimal,
        help="explicit shared spending limit for one three-agent Deep Scan",
    )
    ai.add_argument(
        "--deep-scan-total-cap-usd",
        type=Decimal,
        help="explicit spending limit across all Deep Scans in this state directory",
    )
    args = parser.parse_args(argv)
    if args.site == "oscar" and args.seed_cart:
        parser.error("--seed-cart only applies to the benchmark shop; Oscar is run unchanged")
    if args.ai_model and args.site != "shop":
        parser.error("--ai-model runs on the benchmark shop only")
    job_cap, total_cap = args.ai_job_cap_usd, args.ai_total_cap_usd
    if not Decimal("0.01") <= job_cap <= total_cap <= Decimal("20"):
        parser.error(
            "AI spending caps must be between $0.01 and $20.00, and the per-check cap may "
            "not exceed the total"
        )
    scan_cap, scan_total = args.deep_scan_cap_usd, args.deep_scan_total_cap_usd
    if scan_cap is not None or scan_total is not None:
        from src.harnesses.live_openai import LiveOpenAIModel

        minimum = Decimal(3 * LiveOpenAIModel.pricing.reservation) / 1_000_000
        if (
            not args.ai_model
            or scan_cap is None
            or scan_total is None
            or not scan_cap.is_finite()
            or not scan_total.is_finite()
            or not minimum <= scan_cap <= scan_total <= Decimal("20")
        ):
            parser.error(
                "Deep Scan requires --ai-model and explicit shared and total caps, "
                f"with ${minimum} <= shared cap <= total cap <= $20.00"
            )
    ports = [getattr(args, f"{name}_port") for name in _PORTS]
    if len(set(ports)) != len(ports) or not all(1 <= port <= 65535 for port in ports):
        parser.error("API, shop, admin and web ports must be distinct and between 1 and 65535")
    return args


def _concurrency(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        number = 0
    if not 1 <= number <= _MAX_CONCURRENCY:
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 to {_MAX_CONCURRENCY}")
    return number


def _microusd(usd: Decimal) -> str:
    return str(int(usd * 1_000_000))


def _ai_env(args: argparse.Namespace) -> dict[str, str]:
    """Settings for the API: the key file's path and the caps, never the key itself."""
    if not args.ai_model:
        return {}
    return {
        "QA_SHOP_DETECTOR": "ai-model",
        "QA_AI_KEY_FILE": str(args.ai_key_file.resolve()),
        "QA_AI_JOB_CAP_MICROUSD": _microusd(args.ai_job_cap_usd),
        "QA_AI_RUN_CAP_MICROUSD": _microusd(args.ai_total_cap_usd),
    }


def _service_env(args: argparse.Namespace, state: Path, ports: Mapping[str, int]) -> dict[str, str]:
    """What the shop, API and web services run with: a fixed allowlist plus our settings."""
    env = {key: os.environ[key] for key in _ENV_NAMES if key in os.environ}
    env.update(
        QA_DB=str(state / "qa.sqlite3"),
        QA_ARTIFACTS=str(state / "artifacts"),
        QA_BENCHMARK_KIND=args.site,
        QA_BENCHMARK_URL=_origin(ports["shop"]),
        QA_CONCURRENCY=str(args.concurrency),
        BENCHMARK_DEFECTS="cart.total_ignores_quantity" if args.seed_cart else "",
        **_ai_env(args),
    )
    return env


def _check_ai_key(args: argparse.Namespace) -> None:
    from src.harnesses.live_openai import check_key_file

    path = args.ai_key_file.resolve()
    try:
        check_key_file(path)
    except ValueError as error:
        raise RuntimeError(
            f"{error}: Put a new OpenAI API key in {path}, alone on one line, readable only "
            f"by you (chmod 600 {path}). See README, 'Run with an AI model'."
        ) from None


def _mode(args: argparse.Namespace) -> str:
    if args.ai_model:
        mode = (
            f"AI model (OpenAI gpt-5.4-mini), at most ${args.ai_job_cap_usd:.2f} per check "
            f"and ${args.ai_total_cap_usd:.2f} in total"
        )
        if args.concurrency > 1:
            mode += (
                f"; a Swarm run makes three paid checks, {args.concurrency} at a time, "
                f"each under the ${args.ai_job_cap_usd:.2f} per-check cap"
            )
        if args.deep_scan_cap_usd is not None:
            mode += (
                f"; Deep Scan shares ${args.deep_scan_cap_usd:.6f} across three agents "
                f"and has a separate ${args.deep_scan_total_cap_usd:.6f} total"
            )
        return mode
    mode = "scripted offline" if args.site == "shop" else "scripted, local Django Oscar shop"
    if args.concurrency > 1:
        mode += f", {args.concurrency} checks at a time"
    return mode


def _origin(port: int) -> str:
    return f"http://{_LOOPBACK}:{port}"


def _spawn(
    name: str,
    command: list[str],
    env: Mapping[str, str],
    log_dir: Path,
    sockets: Sequence[socket.socket] = (),
    python: str = sys.executable,
) -> Child:
    log = log_dir / f"{name}.log"
    with log.open("ab") as output:
        process = subprocess.Popen(
            [python, *command],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=tuple(listener.fileno() for listener in sockets),
        )
    return Child(process, name, log)


def _shutdown(children: Sequence[Child]) -> None:
    for child in children:
        if child.process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(child.process.pid, signal.SIGTERM)
    deadline = time.monotonic() + 8
    for child in children:
        with suppress(subprocess.TimeoutExpired):
            child.process.wait(timeout=max(0, deadline - time.monotonic()))
    for child in children:
        if child.process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(child.process.pid, signal.SIGKILL)
            child.process.wait()


def _port(stack: ExitStack, name: str, port: int) -> socket.socket:
    listener = stack.enter_context(socket.socket())
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((_LOOPBACK, port))
        listener.listen(2048)
    except OSError as error:
        label = "API" if name == "api" else name.capitalize()
        raise RuntimeError(
            f"{label} port {port} cannot be bound on {_LOOPBACK}: {error.strerror}"
        ) from error
    return listener


def _healthy(port: int, path: str, expected: bytes) -> bool:
    # Fixed numeric loopback and direct HTTP. urllib proxy and redirect settings cannot apply.
    conn = HTTPConnection(_LOOPBACK, port, timeout=0.3)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status == 200 and expected in response.read(128 * 1024)
    except (OSError, HTTPException):
        return False
    finally:
        conn.close()


def _serve_single(name: str, sockets: list[socket.socket], args: list[str]) -> None:
    import uvicorn

    if name == "api":
        config = uvicorn.Config("src.api.app:app", host=_LOOPBACK, workers=1, proxy_headers=False)
    else:
        from scripts.run_web import build_web, server_config

        config = server_config(build_web(args), sockets[0].getsockname()[1])
    uvicorn.Server(config).run(sockets=sockets)


async def _serve_shop(sockets: list[socket.socket]) -> None:
    import uvicorn

    from benchmark.shop.app import create_shop, defects_from_env

    shop = create_shop(defects_from_env())
    await asyncio.gather(
        *(
            uvicorn.Server(uvicorn.Config(app, host=_LOOPBACK, proxy_headers=False)).serve(
                sockets=[listener]
            )
            for app, listener in zip((shop.app, shop.admin), sockets, strict=True)
        )
    )


def _serve(argv: list[str]) -> None:
    name, *args = argv
    count = 2 if name == "shop" else 1
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket(fileno=int(fd))) for fd in args[:count]]
        if name == "shop":
            asyncio.run(_serve_shop(sockets))
        else:
            _serve_single(name, sockets, args[count:])


def _spawn_oscar(state: Path, env: Mapping[str, str], logs: Path, listener: socket.socket) -> Child:
    """Oscar in its own interpreter, on a fresh copy of the seeded database in `state`."""
    from benchmark.oscar import serve as oscar

    data = state / "oscar"
    data.mkdir(exist_ok=True)
    shutil.copyfile(oscar.STATE / "db.sqlite3", data / "db.sqlite3")
    command = ["-m", "benchmark.oscar_site.serve_socket", str(listener.fileno())]
    return _spawn(
        "shop", command, oscar.environment(data, env), logs, [listener], str(oscar.python())
    )


def _supervise(args: argparse.Namespace, stopping: Callable[[], bool]) -> None:
    if sys.version_info[:2] != (3, 12) or any(
        importlib.util.find_spec(name) is None
        for name in ("fastapi", "uvicorn", "playwright", "httpx")
    ):
        raise RuntimeError("Set up the Python 3.12 dependencies first. See README.md.")
    from benchmark.oscar import serve as oscar

    if args.site == "oscar" and not oscar.installed():
        raise RuntimeError(
            "The Oscar shop is not installed. Run: uv run python -m scripts.setup_oscar"
        )
    if args.ai_model:
        _check_ai_key(args)
    state = args.state_dir.resolve()
    state.mkdir(parents=True, exist_ok=True)
    children: list[Child] = []
    ports = {name: getattr(args, f"{name}_port") for name in _PORTS}
    env = _service_env(args, state, ports)
    deep_env = {}
    if args.deep_scan_cap_usd is not None:
        deep_env = {
            "QA_DEEP_SCAN_TOKEN": secrets.token_urlsafe(32),
            "QA_DEEP_SCAN_CAP_MICROUSD": _microusd(args.deep_scan_cap_usd),
            "QA_DEEP_SCAN_TOTAL_CAP_MICROUSD": _microusd(args.deep_scan_total_cap_usd),
        }
    logs = state / "logs"
    with ExitStack() as stack:
        lock = stack.enter_context((state / ".startup.lock").open("a"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(f"A launcher already uses this state directory: {state}") from error
        stack.callback(_shutdown, children)
        with ExitStack() as reserved:
            health = _health(args.site)
            listeners = {
                name: _port(reserved, name, port) for name, port in ports.items() if name in health
            }
            logs.mkdir(exist_ok=True)
            browser = _spawn("chromium", ["-m", "scripts.check_browser"], env, logs)
            children.append(browser)
            deadline = time.monotonic() + 30
            while browser.process.poll() is None and not stopping():
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"Sandboxed Chromium preflight timed out. See {browser.log}."
                    )
                time.sleep(0.1)
            if stopping():
                return
            if browser.process.returncode != 0:
                raise RuntimeError(f"Sandboxed Chromium could not launch. See {browser.log}.")

            if args.site == "oscar":
                children.append(_spawn_oscar(state, env, logs, listeners["shop"]))
            for name, names in (
                ("shop", ("shop", "admin")),
                ("api", ("api",)),
                ("web", ("web",)),
            ):
                if name == "shop" and args.site == "oscar":
                    continue
                sockets = [listeners[item] for item in names]
                command = ["-m", "scripts.start_local", "_serve", name]
                command.extend(str(sock.fileno()) for sock in sockets)
                if name == "web":
                    command.extend(
                        ["--api", _origin(ports["api"]), "--db", str(state / "web.sqlite3")]
                    )
                service_env = env | deep_env if name in {"api", "web"} else env
                children.append(_spawn(name, command, service_env, logs, sockets))
        services = children[1:]
        pending = health
        deadline = time.monotonic() + 20
        while pending and not stopping():
            for child in services:
                child.check()
            for name, (path, expected) in tuple(pending.items()):
                if _healthy(ports[name], path, expected):
                    del pending[name]
            if pending and time.monotonic() >= deadline:
                raise RuntimeError(f"Health checks failed for {', '.join(pending)}. See {logs}.")
            time.sleep(0.1)
        if stopping():
            return
        for child in services:
            child.check()
        print(f"Web application ready at {_origin(ports['web'])}", flush=True)
        print(f"Mode: {_mode(args)} • Logs: {logs} • Stop with Ctrl-C.", flush=True)
        while not stopping():
            for child in services:
                child.check()
            time.sleep(0.15)


def main() -> int:
    argv = sys.argv[1:]
    if argv[:1] == ["_serve"]:
        _serve(argv[1:])
        return 0
    stopped = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopped
        stopped = True

    args = _args(argv)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        _supervise(args, lambda: stopped)
        if stopped:
            print("Stopped local QA services.", flush=True)
    except (RuntimeError, OSError) as error:
        print(f"Startup failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
