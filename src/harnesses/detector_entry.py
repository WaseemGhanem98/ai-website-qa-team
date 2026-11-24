"""Entry point with a projected checkout and one mounted broker capability."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import Assignment, Limits
from src.harnesses.detector_ipc import (
    CART_ASSERTION,
    CART_OBJECTIVE,
    MAX_TURNS,
    DetectorIPC,
    Endpoint,
)


async def main() -> None:
    config = json.loads(Path("/config").read_text())
    endpoint = Endpoint(
        Path("/broker"), config["token"], config["job"], config["run"], config["attempt"]
    )
    ipc = DetectorIPC(endpoint)

    @asynccontextmanager
    async def browser(_assignment):
        yield ipc

    harness = AgentHarness(
        model=ipc,
        browser=browser,
        origin=config["origin"],
        controls=tuple(config["controls"]),
        limits=Limits(turns=MAX_TURNS, actions=MAX_TURNS - 1),
        trace_root=Path("/tmp"),
        assertion_properties=(CART_ASSERTION,),
    )
    await harness.run(
        Assignment(
            job_id=UUID(endpoint.job),
            attempt=endpoint.attempt,
            origin=config["origin"],
            objective=CART_OBJECTIVE,
            timeout_seconds=config["seconds"],
        )
    )
    await ipc.complete()


if __name__ == "__main__":
    asyncio.run(main())
