"""
link_tracker.py  —  우선순위 6: URL 큐 + 링크 추적기
──────────────────────────────────────────────────────
페이지에서 링크를 자동 발견해 큐에 추가한다 (BFS 크롤링).
방문한 URL은 Bloom Filter로 중복 차단 (메모리 효율적).

pip install bloom-filter2
"""

import logging
import re
import threading
from collections import deque
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class BloomTracker:
    """
    Bloom Filter 기반 방문 URL 추적기.
    100만 URL 기준 약 1.2MB 메모리 사용 (set 대비 ~30배 절약).
    bloom-filter2 미설치 시 일반 set으로 폴백한다.
    """

    def __init__(self, max_elements: int = 1_000_000, error_rate: float = 0.001) -> None:
        try:
            from bloom_filter2 import BloomFilter  # type: ignore
            self._bf = BloomFilter(max_elements=max_elements, error_rate=error_rate)
            self._use_bloom = True
            logger.debug("BloomFilter 활성화 (max=%d, error_rate=%.3f)", max_elements, error_rate)
        except ImportError:
            self._bf = set()
            self._use_bloom = False
            logger.debug("bloom-filter2 미설치 → set 사용. pip install bloom-filter2 권장")

    def add(self, url: str) -> None:
        if self._use_bloom:
            self._bf.add(url)
        else:
            self._bf.add(url)

    def __contains__(self, url: str) -> bool:
        return url in self._bf


class LinkTracker:
    """
    BFS(너비 우선) 링크 추적기.

    사용법:
        tracker = LinkTracker(base_domain="example.com", max_depth=3)
        tracker.seed(["https://example.com"])
        while (url := tracker.next_url()):
            html = crawl(url)
            tracker.extract_and_add(html, current_url=url, depth=tracker.current_depth)
    """

    def __init__(
        self,
        base_domain: Optional[str] = None,  # None이면 모든 도메인 허용
        max_depth: int = 3,
        max_urls: int = 10_000,
        url_patterns: Optional[list[str]] = None,   # 허용 URL 패턴 (regex)
        exclude_patterns: Optional[list[str]] = None,  # 제외 URL 패턴
    ) -> None:
        self.base_domain = base_domain
        self.max_depth = max_depth
        self.max_urls = max_urls

        self._allow_re = [re.compile(p) for p in (url_patterns or [])]
        self._exclude_re = [re.compile(p) for p in (exclude_patterns or [
            r"\.(jpg|jpeg|png|gif|svg|ico|pdf|zip|exe|css|js|woff|mp4|mp3)(\?.*)?$",
            r"(mailto:|tel:|javascript:)",
            r"#",
        ])]

        self._visited = BloomTracker()
        self._queue: deque[tuple[str, int]] = deque()  # (url, depth)
        self._lock = threading.Lock()
        self._total_added = 0

    # ─── 퍼블릭 API ─────────────────────────────────────

    def seed(self, urls: list[str]) -> None:
        """시작 URL 목록을 depth=0으로 큐에 추가한다."""
        for url in urls:
            self._enqueue(url, 0)

    def next_url(self) -> Optional[tuple[str, int]]:
        """(url, depth) 튜플 또는 큐가 비었으면 None을 반환한다."""
        with self._lock:
            return self._queue.popleft() if self._queue else None

    def extract_and_add(self, html: str, current_url: str, depth: int) -> int:
        """
        HTML에서 링크를 추출하고 다음 깊이로 큐에 추가한다.
        반환값: 새로 추가된 링크 수.
        """
        if depth >= self.max_depth:
            return 0

        soup = BeautifulSoup(html, "lxml")
        added = 0
        for tag in soup.find_all("a", href=True):
            href = tag["href"].strip()
            full_url = urljoin(current_url, href)
            full_url = self._normalize(full_url)
            if self._enqueue(full_url, depth + 1):
                added += 1
        return added

    def stats(self) -> dict:
        with self._lock:
            return {
                "queued": len(self._queue),
                "total_added": self._total_added,
            }

    # ─── 내부 유틸 ──────────────────────────────────────

    def _enqueue(self, url: str, depth: int) -> bool:
        if not self._is_valid(url):
            return False
        with self._lock:
            if url in self._visited:
                return False
            if self._total_added >= self.max_urls:
                return False
            self._visited.add(url)
            self._queue.append((url, depth))
            self._total_added += 1
        return True

    def _is_valid(self, url: str) -> bool:
        if not url.startswith(("http://", "https://")):
            return False
        # 제외 패턴
        for pat in self._exclude_re:
            if pat.search(url):
                return False
        # 도메인 필터
        if self.base_domain:
            domain = urlparse(url).netloc
            if self.base_domain not in domain:
                return False
        # 허용 패턴 (설정된 경우)
        if self._allow_re:
            return any(p.search(url) for p in self._allow_re)
        return True

    @staticmethod
    def _normalize(url: str) -> str:
        """URL 정규화: fragment 제거, 후행 슬래시 통일."""
        parsed = urlparse(url)
        normalized = parsed._replace(fragment="")
        return normalized.geturl().rstrip("/") or url
