"""
playwright_manager.py  —  우선순위 4: Playwright 헤드리스 브라우저
───────────────────────────────────────────────────────────────────
React/Vue/Angular 등 SPA 사이트는 JS 실행 없이 빈 HTML만 반환한다.
일반 requests로 실패한 URL을 Playwright로 재시도한다.

pip install playwright playwright-stealth
python -m playwright install chromium
"""

import asyncio
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class PlaywrightManager:
    """
    Playwright Chromium 헤드리스 브라우저 관리자.
    stealth 플러그인으로 headless 탐지 신호를 제거한다.
    """

    def __init__(
        self,
        headless: bool = True,
        proxy: Optional[str] = None,
        timeout: int = 30000,
    ) -> None:
        self.headless = headless
        self.proxy = proxy
        self.timeout = timeout
        self._available: Optional[bool] = None

    def is_available(self) -> bool:
        if self._available is None:
            try:
                import playwright  # noqa: F401
                self._available = True
            except ImportError:
                self._available = False
                logger.warning("playwright 미설치 — JS 렌더링 비활성화. "
                               "pip install playwright && python -m playwright install chromium")
        return self._available

    # ─── 동기 래퍼 ──────────────────────────────────────

    def fetch(self, url: str, wait_for: str = "networkidle") -> Optional[str]:
        """단일 URL을 렌더링하고 HTML을 반환한다."""
        if not self.is_available():
            return None
        return asyncio.run(self._fetch_async(url, wait_for))

    def fetch_many(self, urls: list[str], wait_for: str = "networkidle") -> dict[str, Optional[str]]:
        """여러 URL을 배치로 렌더링한다."""
        if not self.is_available():
            return {u: None for u in urls}
        return asyncio.run(self._fetch_many_async(urls, wait_for))

    # ─── 비동기 구현 ─────────────────────────────────────

    async def _fetch_async(self, url: str, wait_for: str) -> Optional[str]:
        try:
            from playwright.async_api import async_playwright  # type: ignore
            async with async_playwright() as p:
                browser = await self._launch(p)
                page = await self._new_stealth_page(browser)
                try:
                    await page.goto(url, wait_until=wait_for, timeout=self.timeout)
                    html = await page.content()
                    logger.debug("Playwright 렌더링 성공: %s (%d chars)", url, len(html))
                    return html
                finally:
                    await browser.close()
        except Exception as e:
            logger.error("Playwright 오류 (%s): %s", url, e)
            return None

    async def _fetch_many_async(self, urls: list[str], wait_for: str) -> dict[str, Optional[str]]:
        results = {}
        try:
            from playwright.async_api import async_playwright  # type: ignore
            async with async_playwright() as p:
                browser = await self._launch(p)
                # 페이지를 재사용해 브라우저 시작 오버헤드를 줄인다
                sem = asyncio.Semaphore(3)  # 동시 탭 3개로 제한

                async def render(url):
                    async with sem:
                        page = await self._new_stealth_page(browser)
                        try:
                            await page.goto(url, wait_until=wait_for, timeout=self.timeout)
                            results[url] = await page.content()
                        except Exception as e:
                            logger.debug("렌더링 실패 (%s): %s", url, e)
                            results[url] = None
                        finally:
                            await page.close()

                await asyncio.gather(*[render(u) for u in urls])
                await browser.close()
        except Exception as e:
            logger.error("Playwright 배치 오류: %s", e)
        return results

    async def _launch(self, playwright):
        kwargs = {"headless": self.headless}
        if self.proxy:
            kwargs["proxy"] = {"server": self.proxy}
        return await playwright.chromium.launch(**kwargs)

    async def _new_stealth_page(self, browser):
        """
        stealth 모드 페이지 생성.
        navigator.webdriver, headless 탐지 신호 등을 제거한다.
        """
        context = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            locale="ko-KR",
            timezone_id="Asia/Seoul",
        )
        page = await context.new_page()

        # headless 탐지 우회 스크립트 주입
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['ko-KR', 'ko', 'en-US'] });
            window.chrome = { runtime: {} };
        """)

        # playwright-stealth 패키지가 있으면 추가 위장 적용
        try:
            from playwright_stealth import stealth_async  # type: ignore
            await stealth_async(page)
        except ImportError:
            pass  # 없어도 위의 스크립트로 기본 위장은 된다

        return page
