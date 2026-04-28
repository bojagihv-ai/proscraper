"""
job_queue.py  —  우선순위 3: 영속적 작업 큐
─────────────────────────────────────────────
SQLite로 URL 상태를 영속화한다.
크롤러가 중단되어도 재시작 시 미완료 URL부터 이어서 처리한다.

상태 흐름:
  pending → in_progress → done
                       ↘ failed (retry_count 초과 시)
"""

import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DB_PATH = Path("scraper_jobs.db")


class JobQueue:
    """
    SQLite 기반 URL 작업 큐.

    사용법:
        q = JobQueue()
        q.add_urls(["https://a.com", "https://b.com"])
        job = q.next_job()
        if job:
            # ... 크롤링 ...
            q.mark_done(job["url"])
    """

    def __init__(self, db_path: Path = DB_PATH, max_retry: int = 3) -> None:
        self.db_path = db_path
        self.max_retry = max_retry
        self._lock = threading.Lock()
        self._init_db()

    # ─── 초기화 ─────────────────────────────────────────

    def _init_db(self) -> None:
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    url           TEXT PRIMARY KEY,
                    status        TEXT NOT NULL DEFAULT 'pending',
                    retry_count   INTEGER NOT NULL DEFAULT 0,
                    priority      INTEGER NOT NULL DEFAULT 0,
                    created_at    TEXT,
                    updated_at    TEXT,
                    error         TEXT,
                    result_path   TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON jobs(status, priority)")
        logger.debug("JobQueue DB 초기화: %s", self.db_path)

    # ─── 큐 조작 API ────────────────────────────────────

    def add_urls(self, urls: list[str], priority: int = 0) -> int:
        """
        URL 목록을 큐에 추가한다.
        이미 존재하는 URL은 무시한다(INSERT OR IGNORE).
        반환값: 새로 추가된 URL 수.
        """
        now = datetime.now().isoformat()
        added = 0
        with self._lock, self._conn() as conn:
            for url in urls:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO jobs(url, status, priority, created_at, updated_at) "
                    "VALUES (?, 'pending', ?, ?, ?)",
                    (url, priority, now, now),
                )
                added += cur.rowcount
        logger.info("%d개 URL 추가 (전체 %d개 중 신규)", added, len(urls))
        return added

    def next_job(self) -> Optional[dict]:
        """
        pending 상태의 최우선 작업을 꺼내 in_progress로 전환한다.
        동시 실행 시 같은 URL이 두 번 처리되지 않도록 잠금을 사용한다.
        """
        now = datetime.now().isoformat()
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT url FROM jobs WHERE status='pending' "
                "ORDER BY priority DESC, created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            url = row[0]
            conn.execute(
                "UPDATE jobs SET status='in_progress', updated_at=? WHERE url=?",
                (now, url),
            )
        return {"url": url}

    def mark_done(self, url: str, result_path: str = "") -> None:
        self._update_status(url, "done", result_path=result_path)

    def mark_failed(self, url: str, error: str = "") -> None:
        """
        실패 처리. retry_count가 max_retry 미만이면 pending으로 되돌린다.
        초과 시 영구 failed로 기록한다.
        """
        now = datetime.now().isoformat()
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT retry_count FROM jobs WHERE url=?", (url,)
            ).fetchone()
            if not row:
                return
            retry = row[0] + 1
            new_status = "pending" if retry < self.max_retry else "failed"
            conn.execute(
                "UPDATE jobs SET status=?, retry_count=?, error=?, updated_at=? WHERE url=?",
                (new_status, retry, error, now, url),
            )
        logger.debug("실패 처리: %s → %s (재시도 %d회)", url, new_status, retry)

    def reset_stale(self) -> int:
        """
        in_progress 상태로 멈춘 작업(크롤러 비정상 종료 잔재)을 pending으로 복구한다.
        재시작 시 호출하면 된다.
        """
        with self._lock, self._conn() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='pending' WHERE status='in_progress'"
            )
            count = cur.rowcount
        if count:
            logger.info("비정상 종료 작업 %d개 복구 → pending", count)
        return count

    # ─── 통계 API ────────────────────────────────────────

    def stats(self) -> dict:
        """현재 큐 상태를 딕셔너리로 반환한다."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) FROM jobs GROUP BY status"
            ).fetchall()
        result = {r[0]: r[1] for r in rows}
        result.setdefault("pending", 0)
        result.setdefault("in_progress", 0)
        result.setdefault("done", 0)
        result.setdefault("failed", 0)
        result["total"] = sum(result.values())
        return result

    def failed_urls(self) -> list[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT url FROM jobs WHERE status='failed'"
            ).fetchall()
        return [r[0] for r in rows]

    def retry_failed(self) -> int:
        """실패한 URL을 전부 pending으로 되돌린다."""
        now = datetime.now().isoformat()
        with self._lock, self._conn() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='pending', retry_count=0, updated_at=? "
                "WHERE status='failed'",
                (now,),
            )
        return cur.rowcount

    def clear(self) -> None:
        """모든 작업을 삭제한다."""
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM jobs")
        logger.warning("JobQueue 전체 초기화 완료")

    # ─── 내부 유틸 ──────────────────────────────────────

    def _update_status(self, url: str, status: str, result_path: str = "") -> None:
        now = datetime.now().isoformat()
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status=?, result_path=?, updated_at=? WHERE url=?",
                (status, result_path, now, url),
            )

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
