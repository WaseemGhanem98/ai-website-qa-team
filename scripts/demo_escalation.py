"""Script a zero-cost operator grant without a browser or provider action."""

import asyncio
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from src.control_plane.engine import ControlPlane
from src.control_plane.escalation import ApprovalScope, Escalations
from src.control_plane.models import Job, JobRequest, Result
from src.control_plane.store import Store

Mode = Literal["approve", "deny", "expire"]


class FixtureWorker:
    name = "offline-escalation-fixture"

    def __init__(self, approvals: Escalations, marker: Path, ttl: float):
        self.approvals = approvals
        self.marker = marker
        self.ttl = ttl
        self.ready: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self.decided = asyncio.Event()

    async def start(self, task: Job) -> Result:
        scope = ApprovalScope(
            "demo", task.id, self.name, task.attempt, "fixture", "write-synthetic-marker", 0
        )
        key = self.approvals.request(scope, ttl_seconds=self.ttl)
        self.ready.set_result(key)
        await self.decided.wait()
        self.approvals.consume(key, scope)
        self.marker.write_text("authorized synthetic action\n", encoding="utf-8")
        return Result(
            outcome="passed",
            expected="One exact grant",
            observed="Marker written",
            reproduction_steps=["Consume fixture grant"],
            severity="none",
            artifacts=[str(self.marker)],
        )

    async def status(self, job_id: str) -> str:
        return "waiting" if not self.decided.is_set() else "decided"

    async def cancel(self, job_id: str) -> None:
        return None

    async def resume(self, job_id: str) -> None:
        raise ValueError("fixture_retry_disabled")


async def _case(root: Path, mode: Mode) -> dict[str, object]:
    store = Store(str(root / f"{mode}.sqlite3"))
    approvals = Escalations(store.path, require_live_attempt=True)
    plane = ControlPlane(store)
    marker = root / f"{mode}.txt"
    worker = FixtureWorker(approvals, marker, 0.05 if mode == "expire" else 30)
    plane.register(worker)
    job = store.create(JobRequest(target_url="http://127.0.0.1:8001", authorized=True))
    async with asyncio.TaskGroup() as group:
        running = group.create_task(plane.process_one())
        key = await asyncio.wait_for(worker.ready, timeout=5)
        if marker.exists():
            raise RuntimeError("fixture_action_before_approval")
        if mode == "expire":
            expires = approvals.get(key, tenant="demo").expires_at
            await asyncio.sleep(max(0.0, expires - time.time()) + 0.01)
        else:
            approvals.decide(
                key,
                tenant="demo",
                actor="scripted-operator",
                decision="approved" if mode == "approve" else "denied",
            )
        worker.decided.set()
    completed = running.result()
    if completed is None or completed.id != job.id:
        raise RuntimeError("fixture_job_missing")
    event = approvals.history(key, tenant="demo")[-1].event
    return {"action": marker.exists(), "approval": event, "job": completed.state.value}


async def run_demo(root: Path) -> dict[str, dict[str, object]]:
    cases: tuple[Mode, ...] = ("approve", "deny", "expire")
    return {mode: await _case(root, mode) for mode in cases}


def main() -> None:
    with TemporaryDirectory(prefix="qa-escalation-") as directory:
        print(json.dumps(asyncio.run(run_demo(Path(directory))), indent=2))


if __name__ == "__main__":
    main()
