"""Deterministic Login worker. Every browser action goes through the scoped gateway."""

from pathlib import Path

from src.browser.gateway import ActionRequest, ActionResult, Gateway, Locator, Scope
from src.control_plane.models import Job, Result

# Synthetic, public fixture account for the local demo website.
_USERNAME = "qa-user"
_SECRETS = {"qa_password": "demo-password"}
_EXPECTED = "Welcome qa-user"
_REJECTED = "Login rejected"


class LoginWorker:
    name = "deterministic-playwright-login"

    def __init__(self, origin: str, artifacts: Path):
        self.origin = origin.rstrip("/")
        self.artifacts = artifacts
        self.states: dict[str, str] = {}

    async def status(self, job_id: str) -> str:
        return self.states.get(job_id, "unknown")

    async def cancel(self, job_id: str) -> None:
        # Engine cancels the asyncio attempt; the gateway context closes the browser.
        self.states[job_id] = "cancelled"

    async def resume(self, job_id: str) -> None:
        self.states[job_id] = "ready_to_restart"

    async def start(self, task: Job) -> Result:
        if task.request.target_url != self.origin:
            raise ValueError("target_out_of_scope")
        self.states[task.id] = "running"
        root = self.artifacts.resolve()
        async with Gateway(
            Scope(origin=self.origin),
            job_id=task.id,
            attempt=task.attempt,
            artifacts=root,
            secrets=_SECRETS,
        ) as browser:
            steps: list[str] = []

            async def act(request: ActionRequest, step: str | None = None) -> ActionResult:
                result = await browser.perform(request)
                if result.outcome != "ok":
                    raise RuntimeError(f"{request.kind}_{result.outcome}")
                if step:
                    steps.append(step)
                return result

            opened = await browser.perform(ActionRequest(kind="navigate", path="/"))
            if opened.outcome != "ok":
                raise RuntimeError("login_page_unavailable")
            steps.append("Navigate to /")
            await act(
                ActionRequest(kind="fill", locator=Locator(label="Username"), value=_USERNAME),
                f'Fill "Username" with "{_USERNAME}"',
            )
            await act(
                ActionRequest(
                    kind="fill", locator=Locator(label="Password"), secret_ref="qa_password"
                ),
                'Fill "Password" with secret qa_password',
            )
            await act(
                ActionRequest(kind="click", locator=Locator(role="button", name="Log in")),
                'Click button "Log in"',
            )
            text = (await act(ActionRequest(kind="observe"))).text
            if _EXPECTED in text:
                observed = _EXPECTED
            elif _REJECTED in text:
                observed = _REJECTED
            else:
                raise RuntimeError("login_status_missing")
            shot = await act(ActionRequest(kind="screenshot", label="login"))
        assert shot.evidence is not None
        passed = observed == _EXPECTED
        self.states[task.id] = "completed"
        return Result(
            outcome="passed" if passed else "bug_candidate",
            expected=_EXPECTED,
            observed=observed,
            reproduction_steps=steps,
            severity="none" if passed else "high",
            artifacts=[
                str(root / shot.evidence.path),
                str(root / task.id / str(task.attempt) / "actions.jsonl"),
            ],
        )
