from pathlib import Path

from playwright.async_api import Route, async_playwright

from src.control_plane.models import Job, Result


class LoginWorker:
    name = "deterministic-playwright-login"

    def __init__(self, origin: str, artifacts: Path):
        self.origin = origin.rstrip("/")
        self.artifacts = artifacts
        self.states: dict[str, str] = {}

    async def status(self, job_id: str) -> str:
        return self.states.get(job_id, "unknown")

    async def cancel(self, job_id: str) -> None:
        # Engine cancels the asyncio attempt; async context managers close the browser.
        self.states[job_id] = "cancelled"

    async def resume(self, job_id: str) -> None:
        self.states[job_id] = "ready_to_restart"

    async def start(self, task: Job) -> Result:
        if task.request.target_url != self.origin:
            raise ValueError("target_out_of_scope")
        self.states[task.id] = "running"
        directory = self.artifacts / task.id / str(task.attempt)
        directory.mkdir(parents=True, exist_ok=True)
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
            try:
                context = await browser.new_context(service_workers="block", accept_downloads=False)

                async def restrict(route: Route) -> None:
                    if (
                        route.request.url != self.origin + "/"
                        or route.request.method != "GET"
                        or route.request.resource_type != "document"
                    ):
                        await route.abort()
                        return

                    # Inspect the first response before Chromium can follow a redirect.
                    response = await route.fetch(max_redirects=0, timeout=5000)
                    try:
                        if 300 <= response.status < 400:
                            await route.abort()
                        else:
                            await route.fulfill(response=response)
                    finally:
                        await response.dispose()

                await context.route("**/*", restrict)
                await context.tracing.start(screenshots=True, snapshots=True)
                page = await context.new_page()
                page.set_default_timeout(5000)
                await page.goto(self.origin + "/", wait_until="domcontentloaded")
                await page.locator("#username").fill("qa-user")
                await page.locator("#password").fill("demo-password")
                await page.get_by_role("button", name="Log in").click()
                await page.wait_for_function(
                    "document.querySelector('#status').textContent.length > 0"
                )
                observed = await page.locator("#status").inner_text()
                passed = observed == "Welcome qa-user"
                await page.screenshot(path=str(directory / "login.png"))
                await context.tracing.stop(path=str(directory / "trace.zip"))
                await context.close()
            finally:
                await browser.close()
        self.states[task.id] = "completed"
        return Result(
            outcome="passed" if passed else "bug_candidate",
            expected="Welcome qa-user",
            observed=observed,
            reproduction_steps=["Open benchmark", "Enter synthetic valid account", "Click Log in"],
            severity="none" if passed else "high",
            artifacts=[str(directory / "login.png"), str(directory / "trace.zip")],
        )
