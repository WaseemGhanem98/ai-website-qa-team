import asyncio
import math
from collections.abc import Sequence

from src.control_plane.attempts import Attempt, Batch
from src.control_plane.models import Job, JobRequest, Journey, Result, State
from src.control_plane.store import Store
from src.control_plane.worker_diagnostic import WorkerFailure
from src.harnesses.base import Worker


class ControlPlane:
    def __init__(self, store: Store, *, concurrency: int = 1, lease_seconds: float = 5.0):
        if not 1 <= concurrency <= 32:
            raise ValueError("invalid_concurrency")
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise ValueError("invalid_lease")
        self.store = store
        self.concurrency = concurrency
        self.lease_seconds = lease_seconds
        self.workers: dict[str, Worker] = {}
        self.active: dict[str, asyncio.Task[Result]] = {}
        self._available: asyncio.Queue[Worker] = asyncio.Queue()
        self._slots = asyncio.Semaphore(concurrency)

    def register(self, worker: Worker) -> None:
        if worker.name in self.workers:
            raise ValueError("duplicate_worker")
        self.workers[worker.name] = worker
        self._available.put_nowait(worker)

    def submit_specialists(self, request: JobRequest, journeys: Sequence[Journey]) -> Batch:
        """Enqueue one non-retryable specialist per journey, preserving job provenance."""
        if not journeys or len(journeys) > 3 or len(set(journeys)) != len(journeys):
            raise ValueError("invalid_specialist_journeys")
        requests = [request.model_copy(update={"journey": journey}) for journey in journeys]
        return self.store.fan_out(requests)

    async def process_one(self) -> Job | None:
        if not self.workers:
            return None
        async with self._slots:
            worker = await self._available.get()
            try:
                claimed = self.store.claim_attempt(worker.name, lease_seconds=self.lease_seconds)
                if claimed is None:
                    return None
                return await self._execute(worker, *claimed)
            finally:
                self._available.put_nowait(worker)

    async def _heartbeat(self, attempt: Attempt, task: asyncio.Task[Result]) -> None:
        try:
            while not task.done():
                await asyncio.sleep(self.lease_seconds / 3)
                if not task.done() and not self.store.renew(
                    attempt, lease_seconds=self.lease_seconds
                ):
                    if not task.cancelling():
                        task.cancel()
                    return
        except Exception:
            # Fail closed if we cannot establish ownership.
            if not task.done() and not task.cancelling():
                task.cancel()
            raise

    async def _execute(self, worker: Worker, job: Job, attempt: Attempt) -> Job:
        clock = asyncio.get_running_loop()
        deadline = clock.time() + job.request.timeout_seconds
        task = asyncio.create_task(worker.start(job))
        self.active[job.id] = task
        heartbeat = asyncio.create_task(self._heartbeat(attempt, task))
        dispatcher = asyncio.current_task()
        assert dispatcher is not None
        initial_cancellations = dispatcher.cancelling()
        try:
            result: Result | None
            error: str | None
            try:
                async with asyncio.timeout_at(deadline) as timer:
                    candidate = await task
                if timer.expired() or clock.time() >= deadline:
                    raise TimeoutError
                result = Result.model_validate(candidate)
            except TimeoutError:
                await self._notify_cancel(worker, job.id)
                state, result, error = State.TIMED_OUT, None, "worker_timeout"
            except WorkerFailure as failure:
                state, result, error = State.FAILED, None, failure.diagnostic.job_error
            except Exception:
                state, result, error = State.FAILED, None, "worker_failed"
            else:
                state, error = State.COMPLETED, None
            if dispatcher.cancelling() > initial_cancellations:
                raise asyncio.CancelledError
            return self._finish(attempt, state, result=result, error=error)
        except asyncio.CancelledError:
            stopping = dispatcher.cancelling() > initial_cancellations
            await self._notify_cancel(worker, job.id)
            current = self._finish(
                attempt,
                State.CANCELLED,
                error="dispatcher_stopped" if stopping else "worker_cancelled",
            )
            if stopping:
                raise
            return current
        finally:
            try:
                heartbeat.cancel()
                (outcome,) = await asyncio.gather(heartbeat, return_exceptions=True)
                if isinstance(outcome, Exception):
                    raise outcome
            finally:
                self.active.pop(job.id, None)

    def _finish(
        self,
        attempt: Attempt,
        state: State,
        *,
        result: Result | None = None,
        error: str | None = None,
    ) -> Job:
        recorded = self.store.finish(attempt, state, result=result, error=error)
        if recorded is None:
            self.store.recover_expired()
            return self.store.get(attempt.job_id)
        return recorded

    @staticmethod
    async def _notify_cancel(worker: Worker, job_id: str) -> None:
        # Legacy hooks are advisory. A hook exception must not stop the queue.
        lane = asyncio.current_task()
        assert lane is not None
        cancellations = lane.cancelling()
        try:
            await asyncio.wait_for(worker.cancel(job_id), timeout=0.25)
        except asyncio.CancelledError:
            if lane.cancelling() > cancellations:
                raise
        except Exception:
            pass

    async def cancel(self, identifier: str) -> Job:
        result = self.store.transition(identifier, State.CANCELLED)
        self.signal_cancel(identifier)
        return result

    def signal_cancel(self, identifier: str) -> None:
        """Interrupt a local worker after its cancellation is recorded in the store."""
        task = self.active.get(identifier)
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()

    async def resume(self, identifier: str) -> Job:
        if identifier in self.active:
            raise ValueError("attempt_still_stopping")
        job = self.store.check_resume(identifier)
        if job.worker and (worker := self.workers.get(job.worker)) is not None:
            await worker.resume(identifier)
        return self.store.transition(identifier, State.PENDING)

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            group.create_task(self._reap())
            for _ in range(self.concurrency):
                group.create_task(self._lane())

    async def _lane(self) -> None:
        while True:
            if await self.process_one() is None:
                await asyncio.sleep(0.05)

    async def _reap(self) -> None:
        while True:
            self.store.recover_expired()
            await asyncio.sleep(min(0.1, self.lease_seconds / 3))
