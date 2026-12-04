"""Deterministic local child workers for the process tests."""

import asyncio
import os
import signal
import sys
import time
from pathlib import Path

from src.control_plane.engine import ControlPlane
from src.control_plane.models import Job, Result
from src.control_plane.process_worker import ProcessWorker
from src.control_plane.store import Store
from src.harnesses.contracts import HarnessError


class Fixture:
    def __init__(self, root: str, marker: str, behavior: str):
        self.root = Path(root)
        self.marker = Path(marker)
        self.behavior = behavior

    async def start(self, job: Job) -> Result:
        assert "OPENAI_API_KEY" not in os.environ
        if self.behavior == "provider_diagnostic":
            print("private-fixture-marker" * 10000, file=sys.stderr)
            print("private-fixture-marker", file=sys.stdout)
            raise HarnessError("provider_authentication_failed")
        if self.behavior == "private_diagnostic":
            raise ValueError("private-fixture-marker")
        if self.behavior == "hang":
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if self.behavior == "fail_first" and job.attempt == 1:
            with self.marker.open("a") as handle:
                handle.write(f"{job.id}\n")
            os._exit(70)
        if self.behavior == "hang":
            self.marker.write_text(str(os.getpid()))
            time.sleep(60)
        if self.behavior == "barrier":
            self.marker.mkdir(exist_ok=True)
            (self.marker / job.id).write_text(str(os.getpid()))
            while not (self.marker / "release").exists():
                await asyncio.sleep(0.01)
        if self.behavior == "orphan":
            self.marker.write_text(str(os.getpid()))
            await asyncio.sleep(3)
            self.marker.with_suffix(".late").touch()
        attempt = job.attempt - 1 if self.behavior == "wrong_attempt" else job.attempt
        directory = self.root / job.id / str(attempt)
        directory.mkdir(parents=True, exist_ok=True)
        artifact = directory / "evidence.txt"
        artifact.write_text("fixture evidence")
        return Result(
            outcome="passed",
            expected="x",
            observed="x",
            reproduction_steps=["fixture"],
            severity="none",
            artifacts=[str(artifact)],
        )


def make_worker(root: str, marker: str, behavior: str) -> Fixture:
    return Fixture(root, marker, behavior)


async def supervise(database: str, root: str, marker: str) -> None:
    plane = ControlPlane(Store(database), lease_seconds=0.5)
    plane.register(
        ProcessWorker(
            "orphan-fixture",
            factory="tests.control_plane.process_fixtures:make_worker",
            config={"root": root, "marker": marker, "behavior": "orphan"},
            artifacts=Path(root),
        )
    )
    await plane.run()


if __name__ == "__main__":
    asyncio.run(supervise(*sys.argv[1:]))
