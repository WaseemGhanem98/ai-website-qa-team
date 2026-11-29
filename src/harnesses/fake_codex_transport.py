"""Explicitly injected fake-only JSONL transport. No installed CLI can be selected."""

import asyncio
import json
import os
import signal
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, TypeAdapter

from src.control_plane.isolated_team import detector_python, detector_sandbox_command
from src.harnesses.agent import _unique_keys
from src.harnesses.contracts import HarnessError, JsonObject, ModelCall, Pricing, Strict
from src.harnesses.detector_ipc import CART_ASSERTION

FAKE_SCRIPT = Path(__file__).resolve().with_name("_fake_codex_fixture.py")
CART_STEPS = ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two")
CART_REPORT: JsonObject = {
    "property": CART_ASSERTION,
    "item": "Ceramic Mug",
    "quantity": 2,
    "evidence_action": 3,
}
_FRAME_LIMIT = 1024
_INPUT_PER_TURN = 2
_OUTPUT_PER_TURN = 1


@dataclass(frozen=True)
class FakeExecutable:
    script: Path
    mode: str = "normal"
    probe_port: int = 0
    canary_path: Path | None = None

    def __post_init__(self) -> None:
        if self.script.resolve() != FAKE_SCRIPT or FAKE_SCRIPT.is_symlink():
            raise ValueError("fake_executable_required")
        if not 0 <= self.probe_port <= 65535:
            raise ValueError("invalid_canary_port")


class ExecutionIdentity(Strict):
    run: str = Field(pattern=r"^[0-9a-f]{32}$")
    job: str = Field(pattern=r"^[0-9a-f]{32}$")
    worker: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    attempt: int = Field(ge=1, le=2)
    session: str = Field(pattern=r"^[0-9a-f]{32}$")

    @classmethod
    def create(cls, run: str, job: str, attempt: int) -> "ExecutionIdentity":
        return cls(
            run=run, job=job, worker="experimental-fake-codex", attempt=attempt, session=uuid4().hex
        )


class _Event(Strict):
    seq: int = Field(ge=1, le=6)
    identity: ExecutionIdentity


class _Start(_Event):
    event: Literal["start"]


class _Activate(_Event):
    event: Literal["activate"]
    control: Literal["find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"]


class _Claim(_Event):
    event: Literal["claim"]
    evidence_action: int = Field(ge=3, le=3)


class _Usage(_Event):
    event: Literal["usage"]
    input_tokens: int = Field(ge=0, le=8)
    output_tokens: int = Field(ge=0, le=4)


_EVENTS = TypeAdapter(Annotated[_Start | _Activate | _Claim | _Usage, Field(discriminator="event")])


class FakeSession:
    pricing = Pricing(
        max_input_tokens=_INPUT_PER_TURN,
        max_output_tokens=_OUTPUT_PER_TURN,
        input_microusd_per_token=0,
        output_microusd_per_token=0,
    )

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        identity: ExecutionIdentity,
        authorize: Callable[[], None],
    ):
        self.process = process
        self.identity = identity
        self.authorize = authorize
        self.sequence = 0
        self.steps = 0
        self.finished = False

    async def _event(self) -> _Start | _Activate | _Claim | _Usage:
        self.authorize()
        assert self.process.stdout is not None
        try:
            raw = await self.process.stdout.readuntil(b"\n")
        except asyncio.IncompleteReadError as error:
            code = "invalid_fake_event" if error.partial else "fake_event_missing"
            raise HarnessError(code) from None
        except asyncio.LimitOverrunError:
            raise HarnessError("invalid_fake_event") from None
        self.authorize()
        try:
            entry = _EVENTS.validate_python(json.loads(raw, object_pairs_hook=_unique_keys))
        except (ValueError, RecursionError):
            raise HarnessError("invalid_fake_event") from None
        if entry.identity != self.identity:
            raise HarnessError("fake_event_identity")
        if entry.seq != self.sequence + 1:
            raise HarnessError("fake_event_sequence")
        self.sequence = entry.seq
        return entry

    async def call(
        self, system: str, history: list[JsonObject], tools: list[JsonObject]
    ) -> ModelCall:
        if self.finished:
            raise HarnessError("fake_event_trailing")
        if not self.sequence and not isinstance(await self._event(), _Start):
            raise HarnessError("fake_event_sequence")
        event = await self._event()
        if isinstance(event, _Activate) and self.steps < len(CART_STEPS):
            if event.control != CART_STEPS[self.steps]:
                raise HarnessError("fake_event_sequence")
            self.steps += 1
            return self._call("activate", {"control": event.control})
        if not isinstance(event, _Claim) or self.steps != len(CART_STEPS):
            raise HarnessError("fake_event_sequence")
        usage = await self._event()
        if not isinstance(usage, _Usage):
            raise HarnessError("fake_event_sequence")
        turns = self.steps + 1
        if (usage.input_tokens, usage.output_tokens) != (
            turns * _INPUT_PER_TURN,
            turns * _OUTPUT_PER_TURN,
        ):
            raise HarnessError("fake_usage_mismatch")
        assert self.process.stdout is not None
        if await self.process.stdout.read(1):
            raise HarnessError("fake_event_trailing")
        if await self.process.wait():
            raise HarnessError("fake_process_failed")
        self.authorize()
        self.finished = True
        return self._call("report_assertion", CART_REPORT)

    @staticmethod
    def _call(name: str, arguments: JsonObject) -> ModelCall:
        return ModelCall(
            name=name,
            arguments=json.dumps(arguments),
            input_tokens=_INPUT_PER_TURN,
            output_tokens=_OUTPUT_PER_TURN,
        )


async def _stop(launch: asyncio.Task[asyncio.subprocess.Process]) -> None:
    try:
        process = await launch
    except OSError:
        return
    assert process.stdout is not None
    if process.returncode is None or not process.stdout.at_eof():
        # Bubblewrap's private PID namespace also contains descendants which leave the
        # process group. Pipe EOF checks that no inherited writer remains after teardown.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    async with asyncio.timeout(3):
        while await process.stdout.read(_FRAME_LIMIT):
            pass
        await process.wait()


@asynccontextmanager
async def launch_fake(
    executable: FakeExecutable, identity: ExecutionIdentity, authorize: Callable[[], None]
) -> AsyncIterator[FakeSession]:
    if FAKE_SCRIPT.is_symlink():
        raise HarnessError("fake_executable_required")
    with TemporaryDirectory(prefix="qa-fake-codex-") as directory:
        script = Path(directory) / "fixture.py"
        copyfile(FAKE_SCRIPT, script)
        launch = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *detector_sandbox_command(),
                "--ro-bind",
                str(script),
                "/fixture.py",
                "--chdir",
                "/tmp",
                detector_python(),
                "-I",
                "-S",
                "/fixture.py",
                identity.model_dump_json(),
                executable.mode,
                str(executable.probe_port),
                str(executable.canary_path or ""),
                env={"PATH": "/usr/bin:/bin", "LANG": "C"},
                start_new_session=True,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=_FRAME_LIMIT,
            )
        )
        session = None
        try:
            process = await asyncio.shield(launch)
            session = FakeSession(process, identity, authorize)
            yield session
        except OSError:
            raise HarnessError("fake_launch_failed") from None
        finally:
            if session is None or not session.finished:
                cleanup = asyncio.create_task(_stop(launch))
                try:
                    while not cleanup.done():
                        with suppress(asyncio.CancelledError):
                            await asyncio.shield(cleanup)
                    cleanup.result()
                except (OSError, TimeoutError):
                    raise HarnessError("fake_cleanup_unconfirmed") from None
