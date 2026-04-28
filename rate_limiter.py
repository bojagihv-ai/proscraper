"""
rate_limiter.py  —  우선순위 5: 적응형 속도 제한
──────────────────────────────────────────────────
에러율이 올라가면 자동으로 요청 속도를 낮추고,
정상 상태가 지속되면 다시 빠르게 높인다.

수동 튜닝 없이 최적 속도를 자동 탐색한다.
"""

import logging
import threading
import time
from collections import deque

logger = logging.getLogger(__name__)


class AdaptiveRateLimiter:
    """
    슬라이딩 윈도우 에러율 기반 속도 제한기.

    최근 N개 요청의 성공/실패 비율을 추적한다.
    에러율이 임계값을 초과하면 delay를 증가시키고,
    에러율이 낮은 상태가 지속되면 delay를 줄인다.
    """

    def __init__(
        self,
        min_delay: float = 0.3,
        max_delay: float = 30.0,
        initial_delay: float = 1.0,
        window_size: int = 20,       # 최근 N개 요청 기준
        error_threshold: float = 0.3,  # 에러율 30% 초과 시 속도 감소
        scale_up: float = 1.5,       # 에러 시 delay 배율
        scale_down: float = 0.95,    # 성공 시 delay 감소율
    ) -> None:
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.delay = initial_delay
        self.window_size = window_size
        self.error_threshold = error_threshold
        self.scale_up = scale_up
        self.scale_down = scale_down

        self._window: deque[bool] = deque(maxlen=window_size)  # True=성공
        self._lock = threading.Lock()
        self._last_request_time: float = 0.0

    # ─── 퍼블릭 API ─────────────────────────────────────

    def wait(self) -> None:
        """다음 요청 전에 현재 delay만큼 대기한다."""
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request_time
            wait_time = max(0.0, self.delay - elapsed)
            self._last_request_time = now + wait_time

        if wait_time > 0:
            time.sleep(wait_time)

    def record_success(self) -> None:
        with self._lock:
            self._window.append(True)
            self._adjust()

    def record_failure(self, is_block: bool = False) -> None:
        """
        is_block=True: 차단(429/403) — 더 공격적으로 속도를 줄인다.
        is_block=False: 일반 오류 — 부드럽게 감속.
        """
        with self._lock:
            self._window.append(False)
            if is_block:
                # 차단 시 즉시 2배
                self.delay = min(self.delay * 2.0, self.max_delay)
                logger.info("차단 감지 → delay=%.1fs", self.delay)
            else:
                self._adjust()

    @property
    def current_delay(self) -> float:
        return self.delay

    @property
    def error_rate(self) -> float:
        if not self._window:
            return 0.0
        return sum(1 for x in self._window if not x) / len(self._window)

    def status(self) -> dict:
        return {
            "delay_sec": round(self.delay, 2),
            "error_rate_pct": round(self.error_rate * 100, 1),
            "window_samples": len(self._window),
        }

    # ─── 내부 조정 ──────────────────────────────────────

    def _adjust(self) -> None:
        if len(self._window) < 5:
            return  # 샘플 부족 시 판단 보류

        rate = self.error_rate
        if rate > self.error_threshold:
            old = self.delay
            self.delay = min(self.delay * self.scale_up, self.max_delay)
            logger.debug("속도 감소: %.2f → %.2f (에러율 %.0f%%)", old, self.delay, rate * 100)
        else:
            self.delay = max(self.delay * self.scale_down, self.min_delay)
