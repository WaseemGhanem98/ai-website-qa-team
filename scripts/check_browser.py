"""CI preflight: expose launch diagnostics without running target content or credentials."""

import asyncio

from playwright.async_api import async_playwright


async def main() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, chromium_sandbox=True)
        await browser.close()
    print("Sandboxed Chromium launch: OK")


if __name__ == "__main__":
    asyncio.run(main())
