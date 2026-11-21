import asyncio

from src.control_plane.models import Job, Result, State
from src.control_plane.store import Store
from src.harnesses.base import Worker


class ControlPlane:
    def __init__(self, store: Store):
        self.store = store
        self.workers: dict[str, Worker] = {}
        self.active: dict[str, asyncio.Task[Result]] = {}
        self._dispatch_lock = asyncio.Lock()

    def register(self, worker: Worker) -> None:
        if worker.name in self.workers:
            raise ValueError("duplicate_worker")
        self.workers[worker.name] = worker

    async def process_one(self) -> Job | None:
        async with self._dispatch_lock:
            if not self.workers:
                return None
            worker = next(iter(self.workers.values()))
            job = self.store.claim(worker.name)
            if job is None:
                return None
            task = asyncio.create_task(worker.start(job))
            self.active[job.id] = task
            try:
                result = await asyncio.wait_for(task, timeout=job.request.timeout_seconds)
                # Validate even a worker implemented without static type checks.
                result = Result.model_validate(result)
                return self.store.transition(job.id, State.COMPLETED, result=result)
            except TimeoutError:
                await worker.cancel(job.id)
                return self.store.transition(job.id, State.TIMED_OUT, error="worker_timeout")
            except asyncio.CancelledError:
                if self.store.get(job.id).state == State.CANCELLED:
                    return self.store.get(job.id)
                await worker.cancel(job.id)
                self.store.transition(job.id, State.CANCELLED, error="dispatcher_stopped")
                raise
            except Exception:
                # Never persist raw provider/browser exceptions, URLs or credentials.
                return self.store.transition(job.id, State.FAILED, error="worker_failed")
            finally:
                self.active.pop(job.id, None)

    async def cancel(self, identifier: str) -> Job:
        job = self.store.get(identifier)
        if job.state not in {State.PENDING, State.RUNNING}:
            raise ValueError("job_not_cancellable")
        result = self.store.transition(identifier, State.CANCELLED)
        if job.worker and job.id in self.active:
            self.active[job.id].cancel()
            await self.workers[job.worker].cancel(job.id)
        return result

    async def resume(self, identifier: str) -> Job:
        if identifier in self.active:
            raise ValueError("attempt_still_stopping")
        job = self.store.get(identifier)
        if job.state not in {State.FAILED, State.TIMED_OUT, State.CANCELLED}:
            raise ValueError("job_not_resumable")
        if job.worker:
            worker = self.workers.get(job.worker)
            if worker is None:
                raise ValueError("worker_unavailable")
            await worker.resume(identifier)
        return self.store.transition(identifier, State.PENDING)

    async def run(self) -> None:
        while True:
            if await self.process_one() is None:
                await asyncio.sleep(0.1)
