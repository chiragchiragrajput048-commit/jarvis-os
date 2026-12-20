"""Optional Playwright browser automation helper.

Install Playwright only if you want DOM-level browser control:
    pip install playwright && playwright install chromium
JarvisOS runs cleanly without this package installed.
"""

from __future__ import annotations

from typing import Any, Optional


def is_playwright_available() -> bool:
    try:
        import playwright  # noqa: F401

        return True
    except ImportError:
        return False


class OptionalBrowserHelper:
    """Lightweight lazy wrapper around Playwright async API."""

    def __init__(self) -> None:
        self._playwright: Any = None
        self._browser: Any = None
        self._page: Any = None

    @property
    def available(self) -> bool:
        return is_playwright_available()

    async def ensure_page(self, headless: bool = False) -> Any:
        if not self.available:
            raise RuntimeError(
                "Playwright is not installed. Run `pip install playwright && playwright install chromium`."
            )
        if self._page is not None:
            return self._page
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=headless)
        self._page = await self._browser.new_page()
        return self._page

    async def navigate(self, url: str) -> dict[str, Any]:
        page = await self.ensure_page(headless=False)
        await page.goto(url, wait_until="domcontentloaded", timeout=20_000)
        return {"ok": True, "url": page.url, "title": await page.title()}

    async def read_text(self, selector: str = "body", max_chars: int = 8000) -> dict[str, Any]:
        page = await self.ensure_page(headless=False)
        content = await page.locator(selector).inner_text(timeout=10_000)
        return {"ok": True, "text": content[:max_chars], "truncated": len(content) > max_chars}

    async def close(self) -> None:
        try:
            if self._browser is not None:
                await self._browser.close()
            if self._playwright is not None:
                await self._playwright.stop()
        finally:
            self._page = None
            self._browser = None
            self._playwright = None
