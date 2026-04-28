"""
hpack_fingerprint.py  —  22번: HTTP/2 HPACK 지문 위장
───────────────────────────────────────────────────────
Akamai의 고급 봇 탐지는 HTTP/2 레벨의 지문을 사용한다.

HTTP/2 지문 구성요소:
  1. SETTINGS 프레임: 초기 윈도우 크기, 헤더 테이블 크기, MAX_CONCURRENT_STREAMS 등
  2. WINDOW_UPDATE 프레임: 흐름 제어 윈도우 크기
  3. 헤더 전송 순서: pseudo-header(:method, :path, :authority, :scheme)가 먼저
  4. HPACK 압축: 동적/정적 테이블 사용 패턴

Python httpx의 HTTP/2 SETTINGS vs 실제 Chrome:
  Python: HEADER_TABLE_SIZE=4096, MAX_CONCURRENT_STREAMS=100
  Chrome: HEADER_TABLE_SIZE=65536, MAX_CONCURRENT_STREAMS=1000, INITIAL_WINDOW_SIZE=6291456

이 모듈은 Chrome과 동일한 HTTP/2 SETTINGS를 사용하도록 httpx를 구성한다.
완전한 HPACK 위장은 tls-client(Go/uTLS) 라이브러리가 더 효과적이다.
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


# Chrome 120의 실제 HTTP/2 SETTINGS 값
CHROME_H2_SETTINGS = {
    # SETTINGS_HEADER_TABLE_SIZE: HPACK 동적 테이블 크기 (Chrome: 65536, Python 기본: 4096)
    "header_table_size":      65536,
    # SETTINGS_ENABLE_PUSH: 서버 푸시 허용 (Chrome: 1)
    "enable_push":            1,
    # SETTINGS_MAX_CONCURRENT_STREAMS: 동시 스트림 수 (Chrome: 1000)
    "max_concurrent_streams": 1000,
    # SETTINGS_INITIAL_WINDOW_SIZE: 스트림 초기 윈도우 (Chrome: 6291456 = 6MB)
    "initial_window_size":    6291456,
    # SETTINGS_MAX_FRAME_SIZE: 최대 프레임 크기 (Chrome: 16384)
    "max_frame_size":         16384,
    # SETTINGS_MAX_HEADER_LIST_SIZE: 최대 헤더 크기 (Chrome: 262144)
    "max_header_list_size":   262144,
}

# Chrome이 헤더를 전송하는 순서
# HTTP/2에서 pseudo-header는 반드시 일반 헤더보다 먼저 와야 한다
CHROME_HEADER_ORDER = [
    ":method",
    ":authority",
    ":scheme",
    ":path",
    "cache-control",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "upgrade-insecure-requests",
    "user-agent",
    "accept",
    "sec-fetch-site",
    "sec-fetch-mode",
    "sec-fetch-user",
    "sec-fetch-dest",
    "accept-encoding",
    "accept-language",
    "cookie",
]


class H2FingerprintSession:
    """
    Chrome과 동일한 HTTP/2 SETTINGS를 사용하는 httpx 세션.

    주의: httpx는 h2 라이브러리를 통해 HTTP/2를 지원하는데
    h2 라이브러리의 일부 설정은 내부 API로만 변경 가능하다.
    완전한 위장은 tls-client(Go 기반)가 더 효과적이다.
    """

    def __init__(
        self,
        proxies: Optional[dict] = None,
        timeout: int = 30,
    ) -> None:
        self._proxies = proxies
        self._timeout = timeout
        self._client = None

    async def __aenter__(self):
        self._client = await self._build_client()
        return self

    async def __aexit__(self, *args):
        if self._client:
            await self._client.aclose()

    async def get(self, url: str, **kwargs):
        if not self._client:
            self._client = await self._build_client()
        headers = self._chrome_headers(url, kwargs.pop("headers", {}))
        return await self._client.get(url, headers=headers, **kwargs)

    async def post(self, url: str, **kwargs):
        if not self._client:
            self._client = await self._build_client()
        headers = self._chrome_headers(url, kwargs.pop("headers", {}))
        return await self._client.post(url, headers=headers, **kwargs)

    async def _build_client(self):
        try:
            import httpx  # type: ignore

            # h2 설정 커스터마이징
            client = httpx.AsyncClient(
                http2=True,
                timeout=self._timeout,
                follow_redirects=True,
                verify=False,
            )

            # h2 라이브러리의 connection config 직접 수정
            self._patch_h2_settings(client)
            return client

        except ImportError:
            logger.warning("httpx 미설치: pip install httpx[http2]")
            raise

    @staticmethod
    def _patch_h2_settings(client) -> None:
        """
        httpx 내부의 h2 연결 설정을 Chrome과 동일하게 패치한다.
        h2 라이브러리가 변경되면 이 코드도 업데이트 필요.
        """
        try:
            import h2.config  # type: ignore
            import h2.connection  # type: ignore

            # h2 클라이언트 설정 오버라이드
            original_init = h2.connection.H2Connection.__init__

            def patched_init(self, config=None):
                original_init(self, config)
                # Chrome의 SETTINGS 값 적용
                self.local_settings.header_table_size      = CHROME_H2_SETTINGS["header_table_size"]
                self.local_settings.initial_window_size    = CHROME_H2_SETTINGS["initial_window_size"]
                self.local_settings.max_concurrent_streams = CHROME_H2_SETTINGS["max_concurrent_streams"]
                self.local_settings.max_frame_size         = CHROME_H2_SETTINGS["max_frame_size"]

            h2.connection.H2Connection.__init__ = patched_init
            logger.debug("HTTP/2 SETTINGS 패치 적용 완료")

        except (ImportError, AttributeError) as e:
            logger.debug("HTTP/2 설정 패치 불가 (무시): %s", e)

    @staticmethod
    def _chrome_headers(url: str, extra: dict) -> dict:
        """
        Chrome과 동일한 순서로 헤더를 배열한다.
        HTTP/2는 헤더 전송 순서를 HPACK으로 최적화하며
        이 순서 자체가 지문이 된다.
        """
        from urllib.parse import urlparse
        parsed = urlparse(url)

        base = {
            "cache-control":             "max-age=0",
            "sec-ch-ua":                 '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
            "sec-ch-ua-mobile":          "?0",
            "sec-ch-ua-platform":        '"Windows"',
            "upgrade-insecure-requests": "1",
            "user-agent":                (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "accept":           "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "sec-fetch-site":   "none",
            "sec-fetch-mode":   "navigate",
            "sec-fetch-user":   "?1",
            "sec-fetch-dest":   "document",
            "accept-encoding":  "gzip, deflate, br",
            "accept-language":  "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        base.update(extra)

        # Chrome의 헤더 순서로 정렬된 OrderedDict 반환
        ordered = {}
        for key in CHROME_HEADER_ORDER:
            if key in base and not key.startswith(":"):
                ordered[key] = base[key]
        # 순서에 없는 추가 헤더
        for key, val in base.items():
            if key not in ordered:
                ordered[key] = val

        return ordered


def get_http2_client_kwargs() -> dict:
    """
    일반 httpx.AsyncClient에 전달할 HTTP/2 최적화 kwargs.
    완전한 위장은 H2FingerprintSession을 사용할 것.
    """
    return {
        "http2": True,
        "follow_redirects": True,
        "verify": False,
        "limits": {
            "max_connections": 100,
            "max_keepalive_connections": 20,
        },
    }
