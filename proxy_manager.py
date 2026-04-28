"""
proxy_manager.py
────────────────
프록시 풀을 관리한다.

  - 라운드 로빈(round-robin) 방식으로 요청마다 다른 IP를 사용해
    한 IP에서 과도한 트래픽이 발생하지 않도록 분산한다.
  - 거주형(Residential) / 모바일 프록시는 데이터센터 IP보다
    웹사이트 탐지 위험이 훨씬 낮다. 가능하면 해당 유형을 사용한다.
  - 연속 실패 횟수가 임계값을 초과한 프록시는 자동으로 비활성화한다.
"""

import logging
import threading
from dataclasses import dataclass, field
from itertools import cycle
from typing import Optional

from config import PROXY_LIST, USE_PROXY, PROXY_FAIL_THRESHOLD

logger = logging.getLogger(__name__)


@dataclass
class ProxyEntry:
    """단일 프록시의 상태를 추적한다."""
    url: str                     # 예: "http://user:pass@1.2.3.4:8080"
    fail_count: int = 0
    active: bool = True

    def as_dict(self) -> dict:
        """requests/cloudscraper의 proxies= 인수에 바로 쓸 수 있는 형식."""
        return {"http": self.url, "https": self.url}


class ProxyManager:
    """
    스레드 안전한 프록시 풀.

    사용법:
        pm = ProxyManager()
        proxy_dict = pm.get()          # {'http': ..., 'https': ...} 또는 None
        pm.report_failure(proxy_url)   # 실패 기록
        pm.report_success(proxy_url)   # 성공 시 실패 카운터 초기화
    """

    def __init__(self, proxy_list: Optional[list[str]] = None) -> None:
        raw = proxy_list if proxy_list is not None else PROXY_LIST
        self._entries: list[ProxyEntry] = [ProxyEntry(url=p) for p in raw]
        self._lock = threading.Lock()
        self._cycle = cycle(self._entries) if self._entries else None
        logger.info("프록시 풀 초기화: %d개 로드", len(self._entries))

    # ─── 퍼블릭 API ─────────────────────────────────────

    def get(self) -> Optional[dict]:
        """
        활성 프록시 중 다음 것을 반환한다.
        USE_PROXY=False이거나 활성 프록시가 없으면 None을 반환한다.
        """
        if not USE_PROXY or not self._entries:
            return None

        with self._lock:
            for _ in range(len(self._entries)):  # 한 바퀴 이상 돌지 않도록
                entry = next(self._cycle)
                if entry.active:
                    logger.debug("프록시 선택: %s", self._mask(entry.url))
                    return entry.as_dict()

        logger.warning("활성 프록시가 없습니다. 직접 연결을 시도합니다.")
        return None

    def report_failure(self, proxy_url: str) -> None:
        """실패를 기록하고 임계값 초과 시 비활성화한다."""
        with self._lock:
            entry = self._find(proxy_url)
            if entry is None:
                return
            entry.fail_count += 1
            if entry.fail_count >= PROXY_FAIL_THRESHOLD:
                entry.active = False
                logger.warning(
                    "프록시 비활성화 (연속 실패 %d회): %s",
                    entry.fail_count,
                    self._mask(proxy_url),
                )

    def report_success(self, proxy_url: str) -> None:
        """성공 시 실패 카운터를 0으로 초기화한다."""
        with self._lock:
            entry = self._find(proxy_url)
            if entry:
                entry.fail_count = 0

    def active_count(self) -> int:
        return sum(1 for e in self._entries if e.active)

    # ─── 내부 유틸 ──────────────────────────────────────

    def _find(self, url: str) -> Optional[ProxyEntry]:
        for e in self._entries:
            if e.url == url:
                return e
        return None

    @staticmethod
    def _mask(url: str) -> str:
        """로그 출력 시 인증 정보를 가린다."""
        # http://user:pass@host:port → http://***@host:port
        if "@" in url:
            scheme_creds, rest = url.rsplit("@", 1)
            scheme = scheme_creds.split("://")[0]
            return f"{scheme}://***@{rest}"
        return url
