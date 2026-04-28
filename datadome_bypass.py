"""
datadome_bypass.py  —  18번: DataDome 우회
────────────────────────────────────────────
DataDome는 뉴스/미디어/이커머스 사이트에서 많이 사용.

탐지 메커니즘:
  1. dd 쿠키: JS 챌린지 해결 후 발급되는 세션 쿠키
  2. /js/ 엔드포인트: 동적 JS 챌린지 페이지로 리다이렉트
  3. 행동 분석: 마우스/스크롤/클릭 패턴 모니터링
  4. 브라우저 지문: Canvas, WebGL, 폰트 지문

DataDome 차단 신호:
  - 응답에 "datadome" 문자열 포함
  - 302 → /js/?... 로 리다이렉트
  - Set-Cookie에 "datadome=" 포함 + 403/429

우회 전략:
  Playwright로 /js/ 챌린지를 실제 브라우저처럼 해결 → dd 쿠키 획득
"""

import asyncio
import json
import logging
import re
import time
from typing import Optional
from urllib.parse import urljoin, urlparse

logger = logging.getLogger(__name__)

_DD_CACHE: dict[str, tuple[str, float]] = {}  # domain → (dd_cookie, expire)
_DD_TTL = 1800  # 30분


class DataDomeBypass:
    """DataDome 챌린지 자동 해결기."""

    def __init__(self) -> None:
        self._playwright_available = self._check_playwright()

    def is_datadome_blocked(self, response) -> bool:
        """응답이 DataDome 차단인지 확인한다."""
        if hasattr(response, 'status_code'):
            code = response.status_code
            text = getattr(response, 'text', '')
        else:
            return False

        if code in (403, 429) and "datadome" in text.lower():
            return True
        if "datadome" in str(response.headers).lower():
            return True
        location = response.headers.get("Location", "")
        if "/js/" in location and "datadome" in location:
            return True
        return False

    async def solve(self, url: str, proxy: Optional[str] = None) -> Optional[str]:
        """
        DataDome 챌린지를 해결하고 dd 쿠키를 반환한다.
        캐시에 유효한 쿠키가 있으면 재사용한다.
        """
        domain = urlparse(url).netloc
        cached = self._get_cached(domain)
        if cached:
            return cached

        logger.info("DataDome 챌린지 해결 시작: %s", domain)

        if self._playwright_available:
            cookie = await self._solve_with_playwright(url, proxy)
        else:
            logger.warning("Playwright 미설치 — DataDome 해결 불가")
            return None

        if cookie:
            _DD_CACHE[domain] = (cookie, time.monotonic() + _DD_TTL)
            logger.info("DataDome 쿠키 획득: %s…", cookie[:30])
        return cookie

    def inject(self, session, url: str, dd_cookie: str) -> None:
        """dd 쿠키를 세션에 주입한다."""
        domain = urlparse(url).netloc
        session.cookies.set("datadome", dd_cookie, domain=domain)
        logger.debug("DataDome 쿠키 주입 완료")

    # ─── Playwright 챌린지 해결 ─────────────────────────

    async def _solve_with_playwright(
        self, url: str, proxy: Optional[str] = None
    ) -> Optional[str]:
        try:
            from playwright.async_api import async_playwright  # type: ignore
            from human_behavior import HumanBehavior
            from fingerprint import get_stealth_script

            behavior = HumanBehavior()

            async with async_playwright() as p:
                opts = {"headless": True}
                if proxy:
                    opts["proxy"] = {"server": proxy}
                browser = await p.chromium.launch(**opts)
                context = await browser.new_context(
                    viewport={"width": 1920, "height": 1080},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                )
                page = await context.new_page()
                await page.add_init_script(get_stealth_script())

                dd_cookie = None

                # 쿠키 변경 감지
                async def on_response(response):
                    nonlocal dd_cookie
                    if "datadome" in response.url:
                        headers = response.headers
                        set_cookie = headers.get("set-cookie", "")
                        m = re.search(r"datadome=([^;]+)", set_cookie)
                        if m:
                            dd_cookie = m.group(1)

                page.on("response", on_response)

                # 1단계: 원본 URL 방문 → DataDome /js/ 리다이렉트 유발
                try:
                    await page.goto(url, wait_until="networkidle", timeout=20000)
                except Exception:
                    pass

                # 2단계: 인간 행동으로 챌린지 통과
                await behavior.natural_page_entry(page)
                await behavior.random_scroll_session(page, duration=3.0)

                # dd 쿠키가 발급될 때까지 대기
                for _ in range(20):
                    if dd_cookie:
                        break
                    # 브라우저 쿠키에서 직접 확인
                    cookies = await context.cookies()
                    for c in cookies:
                        if c["name"] == "datadome":
                            dd_cookie = c["value"]
                            break
                    await asyncio.sleep(0.5)

                await browser.close()
                return dd_cookie

        except Exception as e:
            logger.error("DataDome 챌린지 해결 실패: %s", e)
            return None

    # ─── 유틸 ────────────────────────────────────────────

    def _get_cached(self, domain: str) -> Optional[str]:
        entry = _DD_CACHE.get(domain)
        if entry and time.monotonic() < entry[1]:
            return entry[0]
        return None

    @staticmethod
    def _check_playwright() -> bool:
        try:
            import playwright  # noqa: F401
            return True
        except ImportError:
            return False
