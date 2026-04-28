"""
session_manager.py
──────────────────
세션(쿠키 + User-Agent + 헤더)을 관리한다.

핵심 전략:
  1. 각 (프록시, UA) 조합마다 독립된 세션을 유지해 동일 사용자처럼 보이게 한다.
  2. fake_useragent로 최신 브라우저 UA를 랜덤 선택해 봇 탐지를 피한다.
  3. Accept, Accept-Language 등 실제 브라우저 헤더를 함께 보낸다.
  4. 세션 쿠키를 파일로 직렬화해 프로세스를 재시작해도 재사용 가능하다.
"""

import json
import logging
import pickle
import random
import time
from pathlib import Path
from typing import Optional

import cloudscraper
import requests
from fake_useragent import UserAgent

from config import (
    CLOUDSCRAPER_DELAY,
    CLOUDSCRAPER_INTERPRETER,
    SESSION_DIR,
)

logger = logging.getLogger(__name__)

# fake_useragent 객체는 생성 비용이 크므로 모듈 수준에서 한 번만 만든다.
_ua = UserAgent(browsers=["chrome", "firefox", "edge"], os=["windows", "macos"])


# 실제 브라우저가 보내는 Accept-Language 후보 — 다양성을 위해 랜덤 선택
_ACCEPT_LANGUAGES = [
    "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "en-US,en;q=0.9",
    "en-GB,en;q=0.9",
    "ja-JP,ja;q=0.9,en-US;q=0.8,en;q=0.7",
    "zh-CN,zh;q=0.9,en;q=0.8",
]

# Referer 후보 — 검색엔진 등에서 방문한 것처럼 보이게 한다
_REFERERS = [
    "https://www.google.com/",
    "https://www.bing.com/",
    "https://search.naver.com/",
    "https://duckduckgo.com/",
]


def _build_headers(ua_string: str) -> dict:
    """주어진 UA로 사람처럼 보이는 HTTP 헤더 딕셔너리를 생성한다."""
    return {
        "User-Agent": ua_string,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,*/*;q=0.8"
        ),
        "Accept-Language": random.choice(_ACCEPT_LANGUAGES),
        "Accept-Encoding": "gzip, deflate, br",
        "Referer": random.choice(_REFERERS),
        # DNT(Do Not Track)와 Upgrade-Insecure-Requests는 실제 브라우저도 보낸다
        "DNT": "1",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-User": "?1",
    }


class SessionManager:
    """
    CloudScraper / requests.Session 풀.

    get_session() 호출마다:
      - 새 UA를 랜덤 선택
      - 실제 브라우저 헤더 적용
      - cloudscraper 세션 생성 (Cloudflare JS 챌린지를 자동 처리)

    cloudscraper는 다음 기능을 내장한다:
      - JavaScript VM 챌린지 해결 (js2py / nodejs)
      - 브라우저 지문 에뮬레이션
      - CAPTCHA 해결 서비스 연동
      - 프록시 및 스텔스 모드 지원
    """

    def __init__(self) -> None:
        # proxy_key → (session, ua_string) 매핑
        self._sessions: dict[str, tuple] = {}

    # ─── 퍼블릭 API ─────────────────────────────────────

    def get_session(
        self,
        proxy_key: str = "direct",
        proxies: Optional[dict] = None,
        force_new: bool = False,
    ) -> tuple:
        """
        주어진 proxy_key에 대응하는 (session, ua_string) 튜플을 반환한다.
        force_new=True면 새 세션을 강제 생성한다.
        """
        if force_new or proxy_key not in self._sessions:
            self._sessions[proxy_key] = self._create_session(proxies)
        return self._sessions[proxy_key]

    def invalidate(self, proxy_key: str) -> None:
        """차단되거나 만료된 세션을 풀에서 제거한다."""
        self._sessions.pop(proxy_key, None)
        logger.debug("세션 무효화: %s", proxy_key)

    def save_cookies(self, proxy_key: str, url: str) -> None:
        """현재 세션의 쿠키를 파일로 저장한다."""
        if proxy_key not in self._sessions:
            return
        session, _ = self._sessions[proxy_key]
        cookie_file = SESSION_DIR / f"{_safe_filename(proxy_key)}.pkl"
        with open(cookie_file, "wb") as f:
            pickle.dump(session.cookies, f)
        logger.debug("쿠키 저장: %s → %s", proxy_key, cookie_file)

    def load_cookies(self, proxy_key: str, proxies: Optional[dict] = None) -> None:
        """저장된 쿠키를 세션에 복원한다."""
        cookie_file = SESSION_DIR / f"{_safe_filename(proxy_key)}.pkl"
        if not cookie_file.exists():
            return
        session, ua = self.get_session(proxy_key, proxies)
        with open(cookie_file, "rb") as f:
            session.cookies.update(pickle.load(f))
        logger.debug("쿠키 복원: %s", proxy_key)

    # ─── 내부 구현 ──────────────────────────────────────

    def _create_session(self, proxies: Optional[dict]) -> tuple:
        """
        cloudscraper 세션을 생성한다.

        cloudscraper.create_scraper()는 requests.Session()을 상속하므로
        기존 requests 코드와 완전히 호환된다.
        interpreter 옵션으로 JS 챌린지를 처리하는 엔진을 선택한다.
        """
        ua_string = _ua.random  # 매번 다른 실제 브라우저 UA

        scraper = cloudscraper.create_scraper(
            browser={
                "browser": "chrome",
                "platform": "windows",
                "mobile": False,
            },
            # js2py: 순수 Python JS 인터프리터 — Node.js 불필요
            interpreter=CLOUDSCRAPER_INTERPRETER,
            # Cloudflare가 챌린지 해결을 확인하는 데 필요한 대기 시간
            delay=CLOUDSCRAPER_DELAY,
        )

        # 사람처럼 보이는 헤더를 기본값으로 설정
        scraper.headers.update(_build_headers(ua_string))

        # 프록시 적용
        if proxies:
            scraper.proxies.update(proxies)

        logger.debug("새 세션 생성 | UA: %s…", ua_string[:40])
        return scraper, ua_string


# ─── 유틸 ───────────────────────────────────────────────

def random_delay(min_sec: Optional[float] = None, max_sec: Optional[float] = None) -> None:
    """
    요청 사이에 랜덤 지연을 삽입해 일정한 요청 패턴을 피한다.
    실제 사람이 페이지를 읽고 다음 링크를 클릭하는 행동을 모방한다.
    """
    from config import DELAY_MIN, DELAY_MAX
    lo = min_sec if min_sec is not None else DELAY_MIN
    hi = max_sec if max_sec is not None else DELAY_MAX
    delay = random.uniform(lo, hi)
    logger.debug("지연: %.2f초", delay)
    time.sleep(delay)


def _safe_filename(s: str) -> str:
    """파일시스템에 안전한 문자만 남긴다."""
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in s)
