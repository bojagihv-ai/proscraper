"""
akamai_bypass.py  —  17번: Akamai Bot Manager 우회
────────────────────────────────────────────────────
Akamai는 전 세계 상위 사이트 30%가 사용하는 가장 광범위한 봇 방어 시스템이다.

탐지 메커니즘:
  1. sensor_data 토큰: 페이지 로드 시 JS로 수집한 브라우저 지문
     (마우스 이동, 키보드, 터치, 배터리, 화면 크기 등 수십 개 파라미터)
  2. _abck 쿠키: Akamai 서버가 발급하는 세션 쿠키
  3. bm_sz 쿠키: 브라우저 지문 기반 토큰

우회 전략:
  1. Playwright + stealth로 실제 브라우저처럼 행동 → _abck 쿠키 획득
  2. 획득한 쿠키를 requests 세션에 이식해 빠른 크롤링
  3. _abck 쿠키가 만료되면 재발급 (보통 1시간 유효)
"""

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Akamai 쿠키 캐시
_COOKIE_CACHE: dict[str, dict] = {}  # domain → {cookies, expire_time}
_CACHE_TTL = 3000  # 50분 (Akamai _abck은 보통 1시간 유효)


class AkamaiBypass:
    """
    Akamai Bot Manager 우회기.

    전략:
      1단계: Playwright로 실제 브라우저처럼 페이지 방문 → _abck, bm_sz 쿠키 획득
      2단계: 획득한 쿠키를 requests 세션에 이식 → 빠른 대량 크롤링
      3단계: 쿠키 만료 감지 시 자동 재발급
    """

    def __init__(self, cookie_cache_dir: Path = Path("akamai_cookies")) -> None:
        self._cache_dir = cookie_cache_dir
        self._cache_dir.mkdir(exist_ok=True)

    # ─── 퍼블릭 API ─────────────────────────────────────

    async def get_cookies(self, url: str, proxy: Optional[str] = None) -> dict:
        """
        Akamai 보호 사이트에서 유효한 쿠키 세트를 획득한다.
        캐시에 유효한 쿠키가 있으면 재사용한다.
        """
        from urllib.parse import urlparse
        domain = urlparse(url).netloc

        # 캐시 확인
        cached = self._get_cached(domain)
        if cached:
            logger.debug("Akamai 쿠키 캐시 히트: %s", domain)
            return cached

        logger.info("Akamai 쿠키 획득 시작: %s", url)
        cookies = await self._acquire_cookies_playwright(url, proxy)

        if cookies:
            self._set_cached(domain, cookies)
            logger.info("Akamai 쿠키 획득 성공: %s (%d개)", domain, len(cookies))
        else:
            logger.warning("Akamai 쿠키 획득 실패: %s", domain)

        return cookies

    def inject_cookies(self, session, cookies: dict) -> None:
        """획득한 쿠키를 requests/tls-client 세션에 주입한다."""
        for name, value in cookies.items():
            session.cookies.set(name, value)

    def is_akamai_blocked(self, response_text: str) -> bool:
        """응답이 Akamai 차단 페이지인지 확인한다."""
        indicators = [
            "ak_bmsc",
            "akamai-bot-manager",
            "You've been blocked",
            "_abck",
            "bm_sz",
            "bmak.js",
        ]
        return any(ind.lower() in response_text.lower() for ind in indicators)

    # ─── Playwright 쿠키 획득 ────────────────────────────

    async def _acquire_cookies_playwright(
        self,
        url: str,
        proxy: Optional[str] = None,
    ) -> dict:
        """
        Playwright로 실제 브라우저처럼 방문해 Akamai 쿠키를 획득한다.

        Akamai는 페이지 로드 후 JS로 브라우저를 검사한다.
        stealth 모드로 headless 탐지를 우회하고,
        인간 행동 시뮬레이션으로 sensor_data를 정상적으로 생성시킨다.
        """
        try:
            from playwright.async_api import async_playwright  # type: ignore
            from human_behavior import HumanBehavior
            from fingerprint import get_stealth_script

            behavior = HumanBehavior()

            async with async_playwright() as p:
                launch_opts = {"headless": True}
                if proxy:
                    launch_opts["proxy"] = {"server": proxy}

                browser = await p.chromium.launch(**launch_opts)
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

                # 고급 지문 위장 스크립트 주입
                await page.add_init_script(get_stealth_script())

                # Akamai sensor_data 수집용 이벤트 리스너 모니터링
                sensor_data_collected = {"value": False}

                async def on_request(request):
                    if "sensor_data" in request.url or "_bm_" in request.url:
                        sensor_data_collected["value"] = True

                page.on("request", on_request)

                await page.goto(url, wait_until="networkidle", timeout=30000)

                # 인간 행동으로 sensor_data 생성 유발
                await behavior.natural_page_entry(page)
                await behavior.random_scroll_session(page, duration=4.0)

                # sensor_data가 수집될 때까지 최대 5초 대기
                for _ in range(10):
                    if sensor_data_collected["value"]:
                        break
                    await asyncio.sleep(0.5)

                # 쿠키 추출
                cookies = await context.cookies()
                result = {}
                for cookie in cookies:
                    # Akamai 핵심 쿠키 우선 저장
                    result[cookie["name"]] = cookie["value"]

                await browser.close()
                return result

        except Exception as e:
            logger.error("Playwright 쿠키 획득 실패: %s", e)
            return {}

    # ─── 캐시 관리 ──────────────────────────────────────

    def _get_cached(self, domain: str) -> Optional[dict]:
        entry = _COOKIE_CACHE.get(domain)
        if entry and time.monotonic() < entry["expire"]:
            return entry["cookies"]
        # 파일 캐시도 확인
        cache_file = self._cache_dir / f"{domain.replace('.', '_')}.json"
        if cache_file.exists():
            try:
                data = json.loads(cache_file.read_text())
                if time.time() < data.get("expire", 0):
                    return data["cookies"]
            except Exception:
                pass
        return None

    def _set_cached(self, domain: str, cookies: dict) -> None:
        expire = time.monotonic() + _CACHE_TTL
        _COOKIE_CACHE[domain] = {"cookies": cookies, "expire": expire}
        # 파일 캐시 저장
        cache_file = self._cache_dir / f"{domain.replace('.', '_')}.json"
        cache_file.write_text(json.dumps({
            "cookies": cookies,
            "expire": time.time() + _CACHE_TTL,
        }, ensure_ascii=False))


# ─── 헤더 빌더 ──────────────────────────────────────────

def build_akamai_headers(url: str) -> dict:
    """
    Akamai가 기대하는 헤더 세트를 생성한다.
    Akamai는 헤더 순서와 특정 헤더의 존재 여부도 검사한다.
    """
    from urllib.parse import urlparse
    domain = urlparse(url).netloc

    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Cache-Control": "max-age=0",
        "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
    }
