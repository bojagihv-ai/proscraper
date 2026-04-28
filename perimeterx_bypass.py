"""
perimeterx_bypass.py  —  19번: PerimeterX / HUMAN 우회
────────────────────────────────────────────────────────
PerimeterX(현 HUMAN Security)는 광고/마케팅/항공권 사이트에서 사용.

탐지 메커니즘:
  1. _pxhd 쿠키: 브라우저 지문 + 행동 데이터 기반 토큰
  2. _px3 쿠키: PerimeterX 세션 토큰 (가장 중요)
  3. px-captcha: 슬라이더/클릭 CAPTCHA
  4. /api/v2/collector: 행동 데이터 수집 엔드포인트

차단 신호:
  - 403 응답 + "px-captcha" 포함
  - "PXID" 헤더 또는 "_px" 쿠키

우회 전략:
  Playwright로 행동 데이터를 자연스럽게 생성 → _px3 쿠키 획득
  획득 쿠키를 requests 세션에 이식해 빠른 크롤링
"""

import asyncio
import logging
import re
import time
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_PX_CACHE: dict[str, tuple[dict, float]] = {}
_PX_TTL = 1200  # 20분


class PerimeterXBypass:
    """PerimeterX 챌린지 자동 해결기."""

    # ─── 탐지 ────────────────────────────────────────────

    @staticmethod
    def is_blocked(response) -> bool:
        """PerimeterX 차단 여부를 판별한다."""
        text = getattr(response, 'text', '')
        headers = getattr(response, 'headers', {})
        status = getattr(response, 'status_code', 200)

        if status == 403:
            if any(s in text for s in ["px-captcha", "_pxid", "PerimeterX", "HUMAN"]):
                return True
        if "pxid" in str(headers).lower():
            return True
        return False

    # ─── 쿠키 획득 ──────────────────────────────────────

    async def get_px_cookies(
        self, url: str, proxy: Optional[str] = None
    ) -> dict:
        """_px3, _pxhd 등 PerimeterX 쿠키를 획득한다."""
        domain = urlparse(url).netloc
        cached = _PX_CACHE.get(domain)
        if cached and time.monotonic() < cached[1]:
            logger.debug("PX 쿠키 캐시 히트: %s", domain)
            return cached[0]

        logger.info("PerimeterX 쿠키 획득 시작: %s", domain)
        cookies = await self._collect_with_playwright(url, proxy)

        if cookies:
            _PX_CACHE[domain] = (cookies, time.monotonic() + _PX_TTL)
            logger.info("PX 쿠키 획득 성공: %s", list(cookies.keys()))

        return cookies

    def inject(self, session, cookies: dict, url: str) -> None:
        """PX 쿠키를 세션에 주입한다."""
        domain = urlparse(url).netloc
        for name, value in cookies.items():
            if name.startswith("_px"):
                session.cookies.set(name, value, domain=domain)

    # ─── Playwright 쿠키 수집 ───────────────────────────

    async def _collect_with_playwright(
        self, url: str, proxy: Optional[str] = None
    ) -> dict:
        try:
            from playwright.async_api import async_playwright  # type: ignore
            from human_behavior import HumanBehavior
            from fingerprint import get_stealth_script

            behavior = HumanBehavior()
            collected_cookies = {}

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

                # PerimeterX collector 요청 모니터링
                px_requests = []

                async def on_request(req):
                    if "/api/v2/collector" in req.url or "px-cloud" in req.url:
                        px_requests.append(req.url)

                page.on("request", on_request)

                await page.goto(url, wait_until="networkidle", timeout=25000)

                # 자연스러운 행동으로 PX 행동 점수 높이기
                await behavior.natural_page_entry(page)

                # PX 슬라이더 CAPTCHA가 있으면 처리
                await self._handle_px_captcha(page, behavior)

                # 추가 행동 시뮬레이션
                await behavior.random_scroll_session(page, duration=5.0)

                # 쿠키 수집
                for _ in range(15):
                    cookies = await context.cookies()
                    for c in cookies:
                        if c["name"].startswith("_px") or c["name"] == "pxcts":
                            collected_cookies[c["name"]] = c["value"]
                    if "_px3" in collected_cookies:
                        break
                    await asyncio.sleep(0.5)

                await browser.close()
                return collected_cookies

        except Exception as e:
            logger.error("PX 쿠키 수집 실패: %s", e)
            return {}

    async def _handle_px_captcha(self, page, behavior) -> None:
        """
        PerimeterX 슬라이더 CAPTCHA를 처리한다.
        슬라이더를 인간처럼 드래그한다.
        """
        try:
            slider = await page.query_selector("#px-captcha")
            if not slider:
                return

            box = await slider.bounding_box()
            if not box:
                return

            logger.info("PX 슬라이더 CAPTCHA 감지 → 드래그 시뮬레이션")

            start_x = box["x"] + 20
            start_y = box["y"] + box["height"] / 2
            end_x = box["x"] + box["width"] - 10

            # 슬라이더를 자연스럽게 드래그 (Bezier 곡선 경로)
            await page.mouse.move(start_x, start_y)
            await asyncio.sleep(0.3)
            await page.mouse.down()
            await asyncio.sleep(0.1)

            # 드래그 경로: 느리게 시작, 가속, 오버슈트 후 제자리
            steps = 30
            for i in range(steps):
                progress = i / steps
                # ease-in-out + 약간의 오버슈트
                if progress < 0.5:
                    eased = 2 * progress * progress
                else:
                    eased = -1 + (4 - 2 * progress) * progress
                cur_x = start_x + (end_x - start_x) * eased
                cur_y = start_y + (0 if i < steps - 3 else -2)  # 끝에서 약간 위로
                await page.mouse.move(cur_x, cur_y)
                await asyncio.sleep(0.01 + (0.03 if i < 5 else 0))

            await page.mouse.up()
            await asyncio.sleep(2.0)

        except Exception as e:
            logger.debug("PX CAPTCHA 처리 스킵: %s", e)
