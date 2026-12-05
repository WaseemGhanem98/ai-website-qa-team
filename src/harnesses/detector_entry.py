"""Entry point with a projected checkout and one mounted broker capability."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from src.harnesses.agent import AgentHarness
from src.harnesses.contracts import Assignment, Limits
from src.harnesses.detector_ipc import DetectorConfig, DetectorIPC, Endpoint


async def run(config_path: Path, broker_path: Path, scratch: Path) -> None:
    """One attempt: the journey, controls and limits all come from the supervisor's config."""
    config = DetectorConfig.model_validate_json(config_path.read_text())
    endpoint = Endpoint(broker_path, config.token, config.job, config.run, config.attempt)
    ipc = DetectorIPC(
        endpoint,
        max_input_tokens=config.max_input_tokens,
        max_output_tokens=config.max_output_tokens,
    )

    @asynccontextmanager
    async def browser(_assignment: Assignment) -> AsyncIterator[DetectorIPC]:
        yield ipc

    harness = AgentHarness(
        model=ipc,
        browser=browser,
        origin=config.origin,
        controls=config.controls,
        limits=Limits(turns=config.turns, actions=config.actions),
        trace_root=scratch,
        assertion_properties=config.assertions,
    )
    await harness.run(
        Assignment(
            job_id=UUID(endpoint.job),
            attempt=endpoint.attempt,
            origin=config.origin,
            objective=config.objective,
            timeout_seconds=config.seconds,
        )
    )
    await ipc.complete()


async def main() -> None:
    await run(Path("/config"), Path("/broker"), Path("/tmp"))


if __name__ == "__main__":
    asyncio.run(main())
