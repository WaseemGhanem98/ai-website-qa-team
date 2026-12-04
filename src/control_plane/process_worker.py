"""Supervisor for trusted local Worker factories on POSIX."""

import asyncio
import json
import logging
import os
import re
import signal
import stat
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from src.control_plane.models import Job, Result
from src.control_plane.worker_diagnostic import Diagnostic, WorkerFailure

_LOG = logging.getLogger(__name__)

_RESULT_LIMIT = 256 * 1024
_FACTORY = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Za-z_][A-Za-z0-9_]*:[A-Za-z_][A-Za-z0-9_]*")
_ENV_NAMES = {
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "XDG_CACHE_HOME",
    "PLAYWRIGHT_BROWSERS_PATH",
}


def _child_diagnostic(path: Path) -> Diagnostic:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return Diagnostic.PROCESS_FAILED
            return Diagnostic(handle.read(65).decode("ascii"))
    except (OSError, ValueError):
        return Diagnostic.PROCESS_FAILED


class ProcessWorker:
    """Run a fresh child per attempt. Factory and configuration are operator-owned."""

    def __init__(self, name: str, *, factory: str, config: dict[str, str], artifacts: Path):
        if os.name != "posix":
            raise ValueError("process_worker_requires_posix")
        if not _FACTORY.fullmatch(factory):
            raise ValueError("invalid_worker_factory")
        self.name = name
        self.factory = factory
        self.config = dict(config)
        self.artifacts = artifacts.resolve()
        self._tasks: dict[str, asyncio.Task[object]] = {}

    async def start(self, task: Job) -> Result:
        if not re.fullmatch(r"[0-9a-f]{32}", task.id) or task.attempt < 1:
            raise ValueError("invalid_attempt_identity")
        if task.id in self._tasks:
            raise ValueError("attempt_already_running")
        current = asyncio.current_task()
        assert current is not None
        self._tasks[task.id] = current
        try:
            return await self._start_attempt(task)
        except WorkerFailure as error:
            _LOG.warning(
                "Worker failed job=%s attempt=%d diagnostic=%s exit=%s",
                task.id,
                task.attempt,
                error.diagnostic.value,
                error.returncode,
            )
            raise
        finally:
            self._tasks.pop(task.id, None)

    async def _start_attempt(self, task: Job) -> Result:
        with TemporaryDirectory(prefix="qa-worker-") as scratch:
            request = Path(scratch) / "request.json"
            output = Path(scratch) / "result.json"
            request.write_text(
                json.dumps(
                    {
                        "job": task.model_dump(mode="json"),
                        "factory": self.factory,
                        "config": self.config,
                        "supervisor_pid": os.getpid(),
                    }
                ),
                encoding="utf-8",
            )
            failure = Path(scratch) / "diagnostic"
            try:
                await self._run_process(
                    sys.executable,
                    "-m",
                    "src.control_plane.process_entry",
                    str(request),
                    str(output),
                    str(failure),
                )
            except WorkerFailure as error:
                diagnostic = (
                    error.diagnostic if error.returncode is None else _child_diagnostic(failure)
                )
                raise WorkerFailure(diagnostic, error.returncode) from None
            try:
                with output.open("rb") as handle:
                    payload = handle.read(_RESULT_LIMIT + 1)
                if len(payload) > _RESULT_LIMIT:
                    raise ValueError("worker_result_too_large")
                result = Result.model_validate_json(payload)
                attempt_dir = self.artifacts / task.id / str(task.attempt)
                for reference in result.artifacts:
                    path = Path(reference).resolve(strict=True)
                    if not path.is_relative_to(attempt_dir) or not path.is_file():
                        raise ValueError("artifact_outside_attempt")
            except (OSError, ValueError):
                raise WorkerFailure(Diagnostic.RESULT_FAILED) from None
            return result

    async def _run_process(self, *command: str) -> None:
        launch = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *command,
                start_new_session=True,
                env={key: value for key, value in os.environ.items() if key in _ENV_NAMES},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        )
        try:
            process = await asyncio.shield(launch)
            returncode = await process.wait()
            if returncode:
                raise WorkerFailure(Diagnostic.PROCESS_FAILED, returncode)
        except OSError:
            raise WorkerFailure(Diagnostic.SETUP_FAILED) from None
        except asyncio.CancelledError:
            cleanup = asyncio.create_task(self._terminate(launch))
            while not cleanup.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.shield(cleanup)
            cleanup.result()
            raise

    @staticmethod
    async def _terminate(launch: asyncio.Task[asyncio.subprocess.Process]) -> None:
        try:
            process = await launch
        except OSError:
            return
        if process.returncode is not None:
            return
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(process.wait(), timeout=0.25)
        except TimeoutError:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            await process.wait()

    async def status(self, job_id: str) -> str:
        return "running" if job_id in self._tasks else "idle"

    async def cancel(self, job_id: str) -> None:
        task = self._tasks.get(job_id)
        if task is not None and not task.cancelling():
            task.cancel()

    async def resume(self, job_id: str) -> None:
        if job_id in self._tasks:
            raise ValueError("attempt_still_stopping")
