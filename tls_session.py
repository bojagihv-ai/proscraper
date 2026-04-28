"""
tls_session.py  —  우선순위 1: TLS 지문 위장
────────────────────────────────────────────
일반 requests/cloudscraper는 Python 고유의 TLS 핸드셰이크(JA3 지문)를 그대로 노출한다.
Akamai Bot Manager, DataDome, PerimeterX 등은 이 JA3 값만으로도 봇을 탐지한다.

tls-client 라이브러리는 Go 기반 uTLS를 백엔드로 사용해
실제 Chrome/Firefox/Safari의 TLS 핸드셰이크를 완벽히 재현한다.

pip install tls-client
"""

import logging
import random
from typing import Optional

logger = logging.getLogger(__name__)

# 지원하는 브라우저 지문 프로파일 목록
# 실제 사용자 트래픽 비율에 따라 Chrome 계열을 더 자주 선택한다
_PROFILES = [
    # Chrome (점유율 가장 높음 — 가장 자주 선택)
    "chrome_120", "chrome_119", "chrome_118", "chrome_116",
    "chrome_120", "chrome_119",  # 가중치를 위한 중복
    # Firefox
    "firefox_120", "firefox_117",
    # Edge (Chrome 엔진 기반)
    "chrome_120",  # edge는 chrome 프로파일로 대체
    # Safari (macOS)
    "safari_16_0",
]

# (User-Agent, 프로파일) 매핑 — UA와 TLS 지문을 일치시켜야 탐지를 피할 수 있다
_UA_PROFILE_PAIRS = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "chrome_120",
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
        "chrome_119",
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "chrome_120",
    ),
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) "
        "Gecko/20100101 Firefox/120.0",
        "firefox_120",
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_1) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
        "safari_16_0",
    ),
]


class TLSSession:
    """
    tls-client 기반 세션.
    requests.Session과 동일한 .get() / .post() 인터페이스를 제공한다.
    tls-client가 설치되지 않았으면 자동으로 cloudscraper로 폴백한다.
    """

    def __init__(self, proxies: Optional[dict] = None) -> None:
        self._proxies = proxies
        ua, profile = random.choice(_UA_PROFILE_PAIRS)
        self.user_agent = ua
        self._profile = profile
        self._session = self._build_session(profile, proxies)
        logger.debug("TLS 세션 생성 | 프로파일=%s", profile)

    # ─── 퍼블릭 API ─────────────────────────────────────

    def get(self, url: str, **kwargs):
        return self._session.get(url, **self._inject(kwargs))

    def post(self, url: str, **kwargs):
        return self._session.post(url, **self._inject(kwargs))

    @property
    def cookies(self):
        return self._session.cookies

    def update_proxy(self, proxies: dict) -> None:
        self._proxies = proxies
        # tls-client는 프록시를 세션 생성 시 설정하므로 재생성
        self._session = self._build_session(self._profile, proxies)

    # ─── 내부 구현 ──────────────────────────────────────

    def _build_session(self, profile: str, proxies: Optional[dict]):
        try:
            import tls_client  # type: ignore

            session = tls_client.Session(
                client_identifier=profile,
                random_tls_extension_order=True,  # 확장 필드 순서 무작위화
            )
            session.headers.update(self._base_headers())

            if proxies:
                proxy_url = proxies.get("https") or proxies.get("http", "")
                if proxy_url:
                    session.proxies = {"https": proxy_url, "http": proxy_url}

            return session

        except ImportError:
            logger.warning(
                "tls-client 미설치 — cloudscraper로 폴백합니다. "
                "`pip install tls-client`로 설치하면 JA3 지문 위장이 활성화됩니다."
            )
            import cloudscraper  # type: ignore

            s = cloudscraper.create_scraper(
                browser={"browser": "chrome", "platform": "windows", "mobile": False}
            )
            s.headers.update(self._base_headers())
            if proxies:
                s.proxies.update(proxies)
            return s

    def _base_headers(self) -> dict:
        return {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate, br",
            "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }

    def _inject(self, kwargs: dict) -> dict:
        """timeout 기본값 삽입."""
        kwargs.setdefault("timeout", 30)
        return kwargs


def get_tls_session(proxies: Optional[dict] = None) -> TLSSession:
    """팩토리 함수 — 매번 새 TLS 세션 생성."""
    return TLSSession(proxies=proxies)
