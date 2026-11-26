"""Private entry point for one supervised attempt."""

import asyncio
import ctypes
import json
import os
import signal
import sys
from importlib import import_module
from pathlib import Path

from src.control_plane.models import Job, Result
from src.harnesses.base import Worker

_PR_SET_PDEATHSIG = 1


def login_factory(origin: str, artifacts: str) -> Worker:
    from src.browser.login import LoginWorker

    return LoginWorker(origin, Path(artifacts))


async def run(request: Path, output: Path) -> None:
    data = json.loads(request.read_text(encoding="utf-8"))
    if sys.platform == "linux":
        # Linux only. Install before executing worker code and check the fork/exec race.
        if ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
            raise RuntimeError("parent_death_signal_failed")
    if os.getppid() != data["supervisor_pid"]:
        raise RuntimeError("supervisor_gone")

    main = asyncio.current_task()
    assert main is not None
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, main.cancel)
    module, symbol = data["factory"].split(":")
    factory = getattr(import_module(module), symbol)
    worker: Worker = factory(**data["config"])
    result = Result.model_validate(await worker.start(Job.model_validate(data["job"])))
    output.write_text(result.model_dump_json(), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), Path(sys.argv[2])))
