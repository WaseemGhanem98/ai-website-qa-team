from typing import Protocol

from src.control_plane.models import Job, Result


class Worker(Protocol):
    """start runs one attempt; status is process-local. Resume restarts from step 1."""

    name: str

    async def start(self, task: Job) -> Result: ...
    async def status(self, job_id: str) -> str: ...
    async def cancel(self, job_id: str) -> None: ...
    async def resume(self, job_id: str) -> None: ...
