"""
monitor.py  —  우선순위 8: 실시간 모니터링
────────────────────────────────────────────
크롤링 통계를 스레드 안전하게 수집하고
GUI 또는 CLI에서 실시간으로 조회할 수 있게 한다.
"""

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class CrawlStats:
    total: int = 0
    success: int = 0
    failed: int = 0
    blocked: int = 0
    skipped: int = 0
    captcha_hits: int = 0
    total_bytes: int = 0
    start_time: float = field(default_factory=time.monotonic)

    # 최근 50개 응답 시간 (RPS 계산용)
    recent_times: deque = field(default_factory=lambda: deque(maxlen=50))

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.start_time

    @property
    def rps(self) -> float:
        """현재 초당 요청 수 (최근 50개 기준)."""
        if len(self.recent_times) < 2:
            return 0.0
        span = self.recent_times[-1] - self.recent_times[0]
        return len(self.recent_times) / span if span > 0 else 0.0

    @property
    def success_rate(self) -> float:
        return self.success / self.total * 100 if self.total else 0.0

    @property
    def mb_downloaded(self) -> float:
        return self.total_bytes / 1_048_576


class Monitor:
    """
    크롤링 진행 상태를 실시간으로 추적한다.
    GUI 위젯에서 poll()을 주기적으로 호출해 표시를 갱신한다.
    """

    def __init__(self) -> None:
        self._stats = CrawlStats()
        self._lock = threading.Lock()
        self._listeners: list[Callable] = []
        # 최근 로그 메시지 100개
        self._log_buffer: deque[str] = deque(maxlen=100)

    # ─── 이벤트 기록 API ────────────────────────────────

    def record(
        self,
        url: str,
        status: str,           # "ok" | "failed" | "blocked" | "skipped"
        http_code: int = 0,
        elapsed: float = 0.0,
        bytes_size: int = 0,
        captcha: bool = False,
    ) -> None:
        with self._lock:
            s = self._stats
            s.total += 1
            s.recent_times.append(time.monotonic())
            s.total_bytes += bytes_size

            if status == "ok":
                s.success += 1
            elif status == "blocked":
                s.blocked += 1
            elif status == "failed":
                s.failed += 1
            elif status == "skipped":
                s.skipped += 1

            if captcha:
                s.captcha_hits += 1

            short_url = url[:60] + "…" if len(url) > 60 else url
            icon = {"ok": "✓", "failed": "✗", "blocked": "⊘", "skipped": "–"}.get(status, "?")
            msg = f"{icon} [{http_code}] {elapsed:.1f}s  {short_url}"
            self._log_buffer.append(msg)

        self._notify()

    def log(self, message: str) -> None:
        with self._lock:
            self._log_buffer.append(message)
        self._notify()

    # ─── 조회 API ────────────────────────────────────────

    def snapshot(self) -> dict:
        """현재 통계 스냅샷을 딕셔너리로 반환한다."""
        with self._lock:
            s = self._stats
            return {
                "total": s.total,
                "success": s.success,
                "failed": s.failed,
                "blocked": s.blocked,
                "skipped": s.skipped,
                "captcha_hits": s.captcha_hits,
                "success_rate": round(s.success_rate, 1),
                "rps": round(s.rps, 2),
                "elapsed_sec": round(s.elapsed, 1),
                "mb_downloaded": round(s.mb_downloaded, 2),
            }

    def recent_logs(self, n: int = 20) -> list[str]:
        with self._lock:
            return list(self._log_buffer)[-n:]

    def reset(self) -> None:
        with self._lock:
            self._stats = CrawlStats()
            self._log_buffer.clear()

    # ─── 리스너 (GUI 업데이트 콜백) ──────────────────────

    def add_listener(self, fn: Callable) -> None:
        self._listeners.append(fn)

    def _notify(self) -> None:
        snap = self.snapshot()
        for fn in self._listeners:
            try:
                fn(snap)
            except Exception:
                pass


# 전역 싱글톤 — 모든 모듈에서 import해서 사용
monitor = Monitor()
