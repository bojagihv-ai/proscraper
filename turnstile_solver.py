"""
turnstile_solver.py  —  20번: Cloudflare Turnstile 자동 해결
───────────────────────────────────────────────────────────────
Cloudflare Turnstile은 reCAPTCHA의 대체제로 최신 사이트에서 빠르게 확산 중.
"나는 로봇이 아닙니다" 클릭 없이 브라우저 지문으로 자동 검증한다.

탐지 방법:
  - cf-turnstile-response 토큰이 없거나 유효하지 않으면 차단
  - HTML에 <div class="cf-turnstile" data-sitekey="..."> 포함

해결 방법 1 (권장): 외부 CAPTCHA 서비스 (2Captcha, CapSolver)
  - sitekey + URL을 서비스에 전송 → 약 5~10초 후 토큰 반환
  - 가장 안정적, 비용은 1000개당 약 $2

해결 방법 2: Playwright로 직접 해결
  - stealth 모드 브라우저로 Turnstile 위젯과 직접 상호작용
  - 무료지만 탐지될 수 있음
"""

import asyncio
import logging
import re
import time
from typing import Optional

logger = logging.getLogger(__name__)


class TurnstileSolver:
    """
    Cloudflare Turnstile 해결기.
    외부 서비스(2Captcha/CapSolver)와 Playwright 직접 해결을 모두 지원한다.
    """

    def __init__(
        self,
        api_key: str = "",
        provider: str = "2captcha",   # "2captcha" | "capsolver" | "playwright"
        timeout: int = 120,
    ) -> None:
        self._api_key = api_key
        self._provider = provider
        self._timeout = timeout

    # ─── 메인 해결 API ──────────────────────────────────

    async def solve(self, url: str, sitekey: str) -> Optional[str]:
        """
        Turnstile을 해결하고 cf-turnstile-response 토큰을 반환한다.
        반환값을 폼 데이터에 포함시키거나 헤더에 넣어 제출한다.
        """
        logger.info("Turnstile 해결 시작 | sitekey=%s…", sitekey[:20])

        if self._provider == "2captcha" and self._api_key:
            return await self._solve_2captcha(url, sitekey)
        elif self._provider == "capsolver" and self._api_key:
            return await self._solve_capsolver(url, sitekey)
        else:
            return await self._solve_playwright(url, sitekey)

    def detect(self, html: str) -> Optional[str]:
        """
        HTML에서 Turnstile sitekey를 추출한다.
        반환값: sitekey 문자열 또는 None
        """
        patterns = [
            r'cf-turnstile[^>]+data-sitekey=["\']([^"\']+)["\']',
            r'data-sitekey=["\']([0-9A-Za-z_-]{20,})["\']',
            r'turnstile\.render\([^,]+,\s*\{[^}]*sitekey:\s*["\']([^"\']+)["\']',
        ]
        for pat in patterns:
            m = re.search(pat, html, re.IGNORECASE)
            if m:
                return m.group(1)
        return None

    # ─── 2Captcha 해결 ──────────────────────────────────

    async def _solve_2captcha(self, url: str, sitekey: str) -> Optional[str]:
        """
        2Captcha API를 통해 Turnstile을 해결한다.
        1. 작업 제출 → task_id 획득
        2. 결과 폴링 (보통 5~15초 소요)
        3. token 반환
        """
        import aiohttp  # type: ignore
        try:
            async with aiohttp.ClientSession() as session:
                # 1단계: 작업 제출
                submit_data = {
                    "key": self._api_key,
                    "method": "turnstile",
                    "sitekey": sitekey,
                    "pageurl": url,
                    "json": 1,
                }
                async with session.post(
                    "https://2captcha.com/in.php",
                    data=submit_data, timeout=aiohttp.ClientTimeout(total=30)
                ) as resp:
                    data = await resp.json()
                    if data.get("status") != 1:
                        logger.error("2Captcha 제출 실패: %s", data.get("error_text"))
                        return None
                    task_id = data["request"]
                    logger.debug("2Captcha 작업 ID: %s", task_id)

                # 2단계: 결과 폴링 (5초 간격)
                for attempt in range(self._timeout // 5):
                    await asyncio.sleep(5)
                    async with session.get(
                        f"https://2captcha.com/res.php?key={self._api_key}"
                        f"&action=get&id={task_id}&json=1"
                    ) as resp:
                        data = await resp.json()
                        if data.get("status") == 1:
                            token = data["request"]
                            logger.info("Turnstile 해결 성공 (2Captcha): %s…", token[:30])
                            return token
                        if data.get("request") != "CAPCHA_NOT_READY":
                            logger.error("2Captcha 오류: %s", data.get("request"))
                            return None

        except Exception as e:
            logger.error("2Captcha Turnstile 해결 실패: %s", e)
        return None

    # ─── CapSolver 해결 ─────────────────────────────────

    async def _solve_capsolver(self, url: str, sitekey: str) -> Optional[str]:
        """CapSolver API를 통해 Turnstile을 해결한다."""
        import aiohttp  # type: ignore
        try:
            async with aiohttp.ClientSession() as session:
                # 작업 생성
                payload = {
                    "clientKey": self._api_key,
                    "task": {
                        "type": "AntiTurnstileTaskProxyLess",
                        "websiteURL": url,
                        "websiteKey": sitekey,
                    }
                }
                async with session.post(
                    "https://api.capsolver.com/createTask",
                    json=payload
                ) as resp:
                    data = await resp.json()
                    task_id = data.get("taskId")
                    if not task_id:
                        return None

                # 결과 폴링
                for _ in range(self._timeout // 3):
                    await asyncio.sleep(3)
                    async with session.post(
                        "https://api.capsolver.com/getTaskResult",
                        json={"clientKey": self._api_key, "taskId": task_id}
                    ) as resp:
                        data = await resp.json()
                        if data.get("status") == "ready":
                            token = data["solution"]["token"]
                            logger.info("Turnstile 해결 성공 (CapSolver)")
                            return token
                        if data.get("status") == "failed":
                            return None

        except Exception as e:
            logger.error("CapSolver 실패: %s", e)
        return None

    # ─── Playwright 직접 해결 ────────────────────────────

    async def _solve_playwright(self, url: str, sitekey: str) -> Optional[str]:
        """
        Playwright로 Turnstile 위젯을 직접 클릭/완료한다.
        API 키 없이 무료로 사용 가능하지만 성공률이 낮다.
        """
        try:
            from playwright.async_api import async_playwright  # type: ignore
            from fingerprint import get_stealth_script
            from human_behavior import HumanBehavior

            behavior = HumanBehavior()
            token = None

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(
                    viewport={"width": 1920, "height": 1080},
                )
                page = await context.new_page()
                await page.add_init_script(get_stealth_script())

                # Turnstile 토큰 인터셉트
                async def on_response(resp):
                    nonlocal token
                    if "challenges.cloudflare.com" in resp.url:
                        try:
                            body = await resp.text()
                            m = re.search(r'"token":"([^"]+)"', body)
                            if m:
                                token = m.group(1)
                        except Exception:
                            pass

                page.on("response", on_response)

                await page.goto(url, wait_until="networkidle", timeout=25000)

                # Turnstile iframe 찾아 클릭
                iframe_el = await page.query_selector("iframe[src*='challenges.cloudflare']")
                if iframe_el:
                    frame = await iframe_el.content_frame()
                    if frame:
                        checkbox = await frame.query_selector("input[type='checkbox']")
                        if checkbox:
                            await behavior.click_element(frame, "input[type='checkbox']")

                await behavior.natural_page_entry(page)

                # 토큰 대기
                for _ in range(20):
                    if token:
                        break
                    # 페이지 JS에서 직접 추출 시도
                    token = await page.evaluate(
                        "document.querySelector('[name=\"cf-turnstile-response\"]')?.value || ''"
                    )
                    if not token:
                        token = None
                    await asyncio.sleep(0.5)

                await browser.close()
                if token:
                    logger.info("Turnstile 직접 해결 성공")
                return token

        except Exception as e:
            logger.error("Playwright Turnstile 해결 실패: %s", e)
            return None
