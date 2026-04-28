"""
distributed_crawler.py  —  4번: 분산 크롤링 (Celery + Redis)
──────────────────────────────────────────────────────────────
여러 워커 프로세스/서버에서 URL을 병렬로 처리한다.
워커를 추가하면 처리량이 선형으로 증가한다(수평 확장).

아키텍처:
  URL 큐 (Redis) → Celery Worker 1 ─┐
                 → Celery Worker 2 ─┼→ 결과 저장 (MongoDB/SQLite)
                 → Celery Worker N ─┘

사전 준비:
  pip install celery redis
  # Redis 서버 실행 (Docker 사용 시):
  # docker run -d -p 6379:6379 redis:alpine

워커 실행:
  celery -A distributed_crawler worker --loglevel=info --concurrency=4

태스크 발행:
  from distributed_crawler import submit_urls
  submit_urls(["https://a.com", "https://b.com"])

Redis 없이 테스트 (단일 프로세스 모드):
  from distributed_crawler import crawl_local
  crawl_local(["https://a.com"])
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


# ─── Celery 앱 ──────────────────────────────────────────

def _make_celery_app():
    """Celery 앱 인스턴스를 생성한다. Redis 미설치 시 None 반환."""
    try:
        from celery import Celery  # type: ignore
        app = Celery(
            "proscraper",
            broker=REDIS_URL,
            backend=REDIS_URL,
        )
        app.conf.update(
            task_serializer="json",
            result_serializer="json",
            accept_content=["json"],
            timezone="Asia/Seoul",
            # 실패한 태스크를 3번까지 자동 재시도 (지수 백오프)
            task_acks_late=True,
            task_reject_on_worker_lost=True,
            worker_prefetch_multiplier=1,   # 워커당 1개씩 가져가야 균등 분배됨
        )
        return app
    except ImportError:
        logger.warning("celery/redis 미설치. pip install celery redis")
        return None


celery_app = _make_celery_app()


# ─── Celery 태스크 정의 ─────────────────────────────────

def _define_tasks(app):
    if app is None:
        return

    @app.task(
        name="proscraper.crawl_url",
        bind=True,
        max_retries=3,
        default_retry_delay=10,  # 10초 후 재시도
    )
    def crawl_url_task(self, url: str, proxy: Optional[str] = None) -> dict:
        """
        단일 URL을 크롤링하는 Celery 태스크.
        워커 프로세스에서 실행된다.
        """
        try:
            from tls_session import get_tls_session
            from bs4 import BeautifulSoup
            import time

            proxies = {"http": proxy, "https": proxy} if proxy else None
            session = get_tls_session(proxies=proxies)

            start = time.monotonic()
            resp = session.get(url)
            elapsed = time.monotonic() - start

            if resp.status_code in (429, 503):
                # 차단 시 지수 백오프로 재시도
                raise self.retry(countdown=30 * (self.request.retries + 1))

            soup = BeautifulSoup(resp.text, "lxml")
            title = soup.title.get_text(strip=True) if soup.title else ""

            return {
                "url": url,
                "status": "ok",
                "http_code": resp.status_code,
                "title": title,
                "elapsed": round(elapsed, 2),
            }

        except Exception as exc:
            logger.error("태스크 실패 (%s): %s", url, exc)
            # Celery가 자동으로 재시도를 처리한다
            raise self.retry(exc=exc, countdown=15)

    app.crawl_url_task = crawl_url_task


_define_tasks(celery_app)


# ─── 발행 API ────────────────────────────────────────────

def submit_urls(
    urls: list[str],
    proxy_list: Optional[list[str]] = None,
    queue_name: str = "default",
) -> list:
    """
    URL 목록을 Celery 큐에 발행한다.
    반환값: AsyncResult 목록 (결과를 나중에 .get()으로 수집)

    proxy_list가 있으면 라운드로빈으로 각 URL에 프록시를 할당한다.
    """
    if celery_app is None:
        logger.error("Celery 미설치. pip install celery redis")
        return []

    import itertools
    proxy_cycle = itertools.cycle(proxy_list) if proxy_list else itertools.cycle([None])
    results = []

    for url in urls:
        proxy = next(proxy_cycle)
        task = celery_app.send_task(
            "proscraper.crawl_url",
            args=[url],
            kwargs={"proxy": proxy},
            queue=queue_name,
        )
        results.append(task)
        logger.debug("태스크 발행: %s (task_id=%s)", url, task.id)

    logger.info("%d개 URL 발행 완료", len(urls))
    return results


def collect_results(async_results: list, timeout: int = 60) -> list[dict]:
    """발행된 태스크 결과를 수집한다."""
    collected = []
    for ar in async_results:
        try:
            result = ar.get(timeout=timeout)
            collected.append(result)
        except Exception as e:
            collected.append({"status": "failed", "error": str(e)})
    return collected


# ─── Redis 없이 단일 프로세스 폴백 ──────────────────────

def crawl_local(urls: list[str], proxy_list: Optional[list[str]] = None) -> list[dict]:
    """
    Celery/Redis 없이 로컬 단일 프로세스로 실행하는 폴백.
    개발/테스트 또는 단일 서버 환경에 적합하다.
    """
    import itertools
    from tls_session import get_tls_session
    from bs4 import BeautifulSoup
    import time

    proxy_cycle = itertools.cycle(proxy_list) if proxy_list else itertools.cycle([None])
    results = []

    for url in urls:
        proxy_str = next(proxy_cycle)
        proxies = {"http": proxy_str, "https": proxy_str} if proxy_str else None

        try:
            session = get_tls_session(proxies=proxies)
            start = time.monotonic()
            resp = session.get(url)
            elapsed = time.monotonic() - start

            soup = BeautifulSoup(resp.text, "lxml")
            title = soup.title.get_text(strip=True) if soup.title else ""

            results.append({
                "url": url, "status": "ok",
                "http_code": resp.status_code,
                "title": title, "elapsed": round(elapsed, 2),
            })
            logger.info("[%d] %s — %.1fs", resp.status_code, url[:60], elapsed)

        except Exception as e:
            results.append({"url": url, "status": "failed", "error": str(e)})
            logger.error("실패: %s — %s", url, e)

    return results


# ─── 워커 상태 확인 ─────────────────────────────────────

def worker_status() -> dict:
    """현재 활성 Celery 워커 목록과 큐 길이를 반환한다."""
    if celery_app is None:
        return {"available": False, "reason": "celery not installed"}

    try:
        inspect = celery_app.control.inspect(timeout=3)
        active = inspect.active() or {}
        stats  = inspect.stats() or {}
        return {
            "available": True,
            "worker_count": len(stats),
            "workers": list(stats.keys()),
            "active_tasks": sum(len(v) for v in active.values()),
        }
    except Exception as e:
        return {"available": False, "reason": str(e)}
