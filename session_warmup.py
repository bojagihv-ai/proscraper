"""
session_warmup.py  —  13번: 세션 워밍업 (Pre-crawl Warming)
──────────────────────────────────────────────────────────────
봇 탐지 원리: 첫 방문에서 바로 데이터 페이지로 이동하면 비정상.
실제 사용자는 홈 → 검색 → 카테고리 → 상품 순서로 자연스럽게 탐색한다.

워밍업 전략:
  1. 도메인 홈페이지 방문 → 페이지 읽기 (스크롤/마우스 이동)
  2. 내부 링크 2~3개 랜덤 탐색
  3. 검색창이 있으면 랜덤 키워드 검색
  4. 30~90초 자연스러운 탐색 후 목표 URL로 이동

이 과정에서 정상 쿠키(세션 ID, CSRF 토큰 등)를 자동으로 수집한다.
"""

import asyncio
import logging
import random
import re
from typing import Optional
from urllib.parse import urljoin, urlparse

logger = logging.getLogger(__name__)

# 검색창에 입력할 랜덤 키워드 (너무 구체적이지 않게)
_WARMUP_KEYWORDS = [
    "best products", "popular items", "sale", "new arrivals",
    "top rated", "recommended", "featured",
]

# 사람이 실제로 방문할 법한 내부 링크 패턴
_NAV_LINK_PATTERNS = [
    r"/(about|contact|faq|help|support)",
    r"/(category|categories|catalog|shop)",
    r"/(blog|news|articles)",
    r"/(products|items|goods)",
]


class SessionWarmup:
    """
    Playwright 기반 세션 워밍업.
    목표 URL 방문 전에 자연스러운 탐색 시퀀스를 수행한다.
    """

    def __init__(
        self,
        warmup_duration: float = 30.0,   # 총 워밍업 시간 (초)
        nav_pages: int = 3,               # 방문할 내부 페이지 수
        use_search: bool = True,          # 검색 시뮬레이션 여부
    ) -> None:
        self.warmup_duration = warmup_duration
        self.nav_pages = nav_pages
        self.use_search = use_search

    # ─── 메인 워밍업 ────────────────────────────────────

    async def warmup(self, page, target_url: str) -> bool:
        """
        target_url의 도메인에서 워밍업을 수행하고
        완료 후 target_url로 이동한다.
        반환값: 워밍업 성공 여부
        """
        from human_behavior import HumanBehavior
        behavior = HumanBehavior()

        parsed = urlparse(target_url)
        home_url = f"{parsed.scheme}://{parsed.netloc}"

        logger.info("워밍업 시작: %s", home_url)

        try:
            # 1단계: 홈페이지 방문
            await page.goto(home_url, wait_until="domcontentloaded", timeout=20000)
            await behavior.natural_page_entry(page)
            await behavior.random_scroll_session(page, duration=random.uniform(3, 6))

            visited = {home_url}
            nav_count = 0

            # 2단계: 내부 링크 탐색
            for _ in range(self.nav_pages):
                link = await self._find_nav_link(page, home_url, visited)
                if link:
                    await behavior.move_to(
                        page,
                        random.randint(400, 800),
                        random.randint(200, 500),
                    )
                    await asyncio.sleep(random.uniform(0.5, 1.5))

                    await page.goto(link, wait_until="domcontentloaded", timeout=15000)
                    await behavior.natural_page_entry(page)
                    await behavior.random_scroll_session(
                        page, duration=random.uniform(2, 5)
                    )
                    visited.add(link)
                    nav_count += 1
                    logger.debug("내부 탐색: %s", link)

            # 3단계: 검색 시뮬레이션 (검색창이 있는 경우)
            if self.use_search:
                await self._simulate_search(page, behavior, home_url)

            # 4단계: 목표 URL로 이동 (자연스러운 전환)
            await asyncio.sleep(random.uniform(1.0, 2.5))
            logger.info("워밍업 완료 (%d페이지 탐색) → 목표 URL로 이동", nav_count)
            await page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            return True

        except Exception as e:
            logger.warning("워밍업 실패, 직접 이동: %s", e)
            try:
                await page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
            except Exception:
                pass
            return False

    # ─── 내부 유틸 ──────────────────────────────────────

    async def _find_nav_link(
        self,
        page,
        base_url: str,
        visited: set,
    ) -> Optional[str]:
        """
        페이지에서 방문할 만한 내부 링크를 찾는다.
        nav, header, footer 내의 링크를 우선한다.
        """
        # 우선순위: 내비게이션 > 일반 링크
        selectors = [
            "nav a[href]",
            "header a[href]",
            ".menu a[href]",
            "a[href]",
        ]

        for sel in selectors:
            elements = await page.query_selector_all(sel)
            candidates = []
            for el in elements:
                href = await el.get_attribute("href")
                if not href:
                    continue
                full = urljoin(base_url, href)
                parsed = urlparse(full)
                base_parsed = urlparse(base_url)

                # 같은 도메인, 미방문, 파일/앵커 제외
                if (
                    parsed.netloc == base_parsed.netloc
                    and full not in visited
                    and not parsed.path.endswith(
                        ('.jpg', '.png', '.pdf', '.zip', '.js', '.css')
                    )
                    and '#' not in full
                ):
                    candidates.append(full)

            if candidates:
                return random.choice(candidates[:10])  # 상위 10개 중 랜덤

        return None

    async def _simulate_search(
        self,
        page,
        behavior,
        base_url: str,
    ) -> None:
        """검색창에 키워드를 입력하고 결과를 잠깐 본다."""
        search_selectors = [
            "input[type='search']",
            "input[name='q']",
            "input[name='query']",
            "input[placeholder*='search' i]",
            "input[placeholder*='검색' i]",
            ".search-input",
            "#search",
        ]

        for sel in search_selectors:
            el = await page.query_selector(sel)
            if el:
                keyword = random.choice(_WARMUP_KEYWORDS)
                logger.debug("검색 시뮬레이션: '%s'", keyword)
                try:
                    await behavior.type_text(page, sel, keyword)
                    await asyncio.sleep(random.uniform(0.5, 1.2))
                    await page.keyboard.press("Enter")
                    await asyncio.sleep(random.uniform(1.5, 3.0))
                    # 검색 결과 잠깐 스크롤
                    await behavior.random_scroll_session(page, duration=2.0)
                except Exception as e:
                    logger.debug("검색 시뮬레이션 실패: %s", e)
                return  # 하나만 시도

    # ─── 경량 requests 기반 워밍업 ──────────────────────

    @staticmethod
    async def lightweight_warmup(session, base_url: str, pages: int = 2) -> None:
        """
        Playwright 없이 requests/tls-client 세션으로 간단히 워밍업한다.
        홈페이지 + 몇 개 페이지를 방문해 쿠키를 수집한다.
        """
        import time

        logger.info("경량 워밍업 시작: %s", base_url)
        try:
            resp = session.get(base_url, timeout=15)
            logger.debug("홈 방문: %d", resp.status_code)
            time.sleep(random.uniform(2, 4))

            # 간단한 링크 추출
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp.text, "lxml")
            links = []
            for a in soup.find_all("a", href=True):
                href = urljoin(base_url, a["href"])
                if href.startswith(base_url) and href != base_url:
                    links.append(href)

            for link in random.sample(links, min(pages, len(links))):
                try:
                    session.get(link, timeout=10)
                    logger.debug("내부 페이지 방문: %s", link[:60])
                    time.sleep(random.uniform(1.5, 3.5))
                except Exception:
                    pass

        except Exception as e:
            logger.warning("경량 워밍업 실패: %s", e)
