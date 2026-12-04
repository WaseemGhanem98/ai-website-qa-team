"""Private entry point for one supervised attempt."""

import asyncio
import ctypes
import json
import os
import signal
import sys
from contextlib import suppress
from importlib import import_module
from pathlib import Path

from src.control_plane.models import Job, Result
from src.control_plane.worker_diagnostic import Diagnostic
from src.harnesses.base import Worker
from src.harnesses.contracts import HarnessError

_PR_SET_PDEATHSIG = 1


def login_factory(origin: str, artifacts: str) -> Worker:
    from src.browser.login import LoginWorker

    return LoginWorker(origin, Path(artifacts))


async def run(request: Path, output: Path, failure: Path) -> int:
    diagnostic = Diagnostic.SETUP_FAILED
    try:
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
        diagnostic = Diagnostic.EXECUTION_FAILED
        candidate = await worker.start(Job.model_validate(data["job"]))
        diagnostic = Diagnostic.RESULT_FAILED
        result = Result.model_validate(candidate)
        output.write_text(result.model_dump_json(), encoding="utf-8")
    except Exception as error:
        if isinstance(error, TimeoutError) and error.args == ("provider_timeout",):
            diagnostic = Diagnostic.PROVIDER_TIMEOUT
        elif isinstance(error, HarnessError) and len(error.args) == 1:
            code = error.args[0]
            if type(code) is str and len(code) <= 64:
                with suppress(ValueError):
                    diagnostic = Diagnostic(code)
        with suppress(OSError), failure.open("x", encoding="ascii") as handle:
            handle.write(diagnostic.value)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))))
