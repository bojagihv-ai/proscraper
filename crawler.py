"""
crawler.py
──────────
크롤링의 핵심 로직.

처리 흐름:
  URL → 세션/프록시 선택 → 요청 → 차단/CAPTCHA 감지 → 해결 →
  BeautifulSoup 파싱 → 데이터 추출 → 저장 → 지연

주의사항:
  - 크롤링 전 반드시 대상 사이트의 robots.txt를 확인할 것.
  - 서버에 과부하를 주지 않도록 DELAY_MIN/DELAY_MAX를 적절히 설정할 것.
  - 수집한 데이터의 이용 목적이 해당 사이트의 이용약관에 부합하는지 확인할 것.
"""

import csv
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from captcha_solver import detect_captcha, extract_sitekey, get_solver
from config import MAX_RETRIES, OUTPUT_DIR, OUTPUT_FORMAT, REQUEST_TIMEOUT
from proxy_manager import ProxyManager
from session_manager import SessionManager, random_delay

logger = logging.getLogger(__name__)


# ─── 데이터 클래스 ─────────────────────────────────────

@dataclass
class CrawlResult:
    url: str
    status: str            # "ok" | "failed" | "blocked" | "skipped"
    title: str = ""
    data: dict = field(default_factory=dict)
    error: str = ""
    http_code: int = 0


# ─── robots.txt 캐시 ───────────────────────────────────

class RobotsCache:
    """
    robots.txt 파싱 결과를 메모리에 캐시한다.
    같은 도메인을 여러 번 크롤링할 때 반복 요청을 피한다.
    """

    def __init__(self) -> None:
        self._cache: dict[str, RobotFileParser] = {}

    def is_allowed(self, url: str, user_agent: str = "*") -> bool:
        """robots.txt 기준으로 해당 URL 크롤링 허용 여부를 반환한다."""
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        if base not in self._cache:
            rp = RobotFileParser()
            rp.set_url(f"{base}/robots.txt")
            try:
                rp.read()
            except Exception:
                # robots.txt를 읽을 수 없으면 허용으로 간주
                return True
            self._cache[base] = rp
        return self._cache[base].can_fetch(user_agent, url)


# ─── 메인 크롤러 ───────────────────────────────────────

class Crawler:
    """
    단일 크롤러 인스턴스.

    사용법:
        crawler = Crawler()
        results = crawler.crawl_urls(["https://example.com/page1", ...])
        crawler.save_results(results)
    """

    def __init__(
        self,
        proxy_manager: Optional[ProxyManager] = None,
        session_manager: Optional[SessionManager] = None,
        respect_robots: bool = True,
    ) -> None:
        self._pm = proxy_manager or ProxyManager()
        self._sm = session_manager or SessionManager()
        self._solver = get_solver()
        self._robots = RobotsCache() if respect_robots else None
        self._respect_robots = respect_robots

    # ─── 퍼블릭 API ─────────────────────────────────────

    def crawl_urls(self, urls: list[str]) -> list[CrawlResult]:
        """URL 목록을 순차 처리하고 결과 리스트를 반환한다."""
        results = []
        total = len(urls)
        for idx, url in enumerate(urls, 1):
            logger.info("[%d/%d] 크롤링 시작: %s", idx, total, url)
            result = self._crawl_one(url)
            results.append(result)
            logger.info(
                "[%d/%d] 완료 → 상태=%s, 제목=%r",
                idx, total, result.status, result.title[:40],
            )
            # 마지막 URL이 아니면 지연 삽입
            if idx < total:
                random_delay()
        return results

    def save_results(self, results: list[CrawlResult], filename: str = "results") -> Path:
        """결과를 CSV 또는 JSON으로 저장하고 파일 경로를 반환한다."""
        if OUTPUT_FORMAT == "csv":
            return self._save_csv(results, filename)
        return self._save_json(results, filename)

    # ─── 단일 URL 처리 ──────────────────────────────────

    def _crawl_one(self, url: str, attempt: int = 0) -> CrawlResult:
        """단일 URL을 크롤링한다. 실패 시 재귀적으로 재시도한다."""

        # 1) robots.txt 확인
        if self._respect_robots and self._robots:
            if not self._robots.is_allowed(url):
                logger.warning("robots.txt에 의해 차단된 URL: %s", url)
                return CrawlResult(url=url, status="skipped", error="robots.txt disallowed")

        # 2) 프록시 선택
        proxies = self._pm.get()
        proxy_key = proxies.get("http", "direct") if proxies else "direct"

        # 3) 세션 가져오기 (쿠키 포함)
        session, ua = self._sm.get_session(proxy_key=proxy_key, proxies=proxies)

        try:
            # 4) 페이지 요청
            response = session.get(url, timeout=REQUEST_TIMEOUT, allow_redirects=True)
            http_code = response.status_code

            # 5) 상태 코드로 1차 차단 여부 판단
            if http_code in (403, 429, 503):
                logger.warning("차단 응답 코드 %d: %s", http_code, url)
                self._pm.report_failure(proxy_key)
                self._sm.invalidate(proxy_key)
                return self._retry_or_fail(url, attempt, f"HTTP {http_code}")

            if http_code != 200:
                return CrawlResult(url=url, status="failed", http_code=http_code,
                                   error=f"HTTP {http_code}")

            html = response.text

            # 6) CAPTCHA 감지
            captcha_type = detect_captcha(html)
            if captcha_type and captcha_type != "cloudflare":
                logger.info("CAPTCHA 감지 (%s): %s", captcha_type, url)
                html = self._handle_captcha(session, url, html, captcha_type)
                if html is None:
                    return self._retry_or_fail(url, attempt, "CAPTCHA 해결 실패")

            # 7) 성공 기록 및 쿠키 저장
            self._pm.report_success(proxy_key)
            self._sm.save_cookies(proxy_key, url)

            # 8) 파싱 및 데이터 추출
            return self._parse(url, html, http_code)

        except Exception as e:
            logger.error("요청 오류 (%s): %s", url, e)
            self._pm.report_failure(proxy_key)
            self._sm.invalidate(proxy_key)
            return self._retry_or_fail(url, attempt, str(e))

    def _retry_or_fail(self, url: str, attempt: int, reason: str) -> CrawlResult:
        """재시도 횟수가 남아 있으면 재시도, 아니면 실패 결과 반환."""
        if attempt < MAX_RETRIES:
            wait = 5 * (attempt + 1)  # 지수 백오프 근사: 5s, 10s, 15s
            logger.info("재시도 %d/%d (%.0fs 후): %s", attempt + 1, MAX_RETRIES, wait, url)
            time.sleep(wait)
            return self._crawl_one(url, attempt + 1)
        logger.error("최대 재시도 초과, 건너뜀: %s | 원인: %s", url, reason)
        return CrawlResult(url=url, status="failed", error=reason)

    # ─── CAPTCHA 처리 ────────────────────────────────────

    def _handle_captcha(self, session, url: str, html: str, captcha_type: str) -> Optional[str]:
        """
        CAPTCHA 토큰을 해결하고 페이지를 다시 요청한다.
        성공하면 새 HTML, 실패하면 None을 반환한다.
        """
        sitekey = extract_sitekey(html)
        if not sitekey:
            logger.warning("sitekey를 찾을 수 없음 — CAPTCHA 건너뜀")
            return None

        token: Optional[str] = None
        if captcha_type == "recaptcha_v2":
            token = self._solver.solve_recaptcha_v2(sitekey, url)
        elif captcha_type == "recaptcha_v3":
            token = self._solver.solve_recaptcha_v3(sitekey, url)
        elif captcha_type == "hcaptcha":
            token = self._solver.solve_hcaptcha(sitekey, url)

        if not token:
            return None

        # 토큰을 폼 데이터에 포함해 POST 제출
        field_map = {
            "recaptcha_v2": "g-recaptcha-response",
            "recaptcha_v3": "g-recaptcha-response",
            "hcaptcha": "h-captcha-response",
        }
        field_name = field_map.get(captcha_type, "g-recaptcha-response")
        try:
            resp = session.post(url, data={field_name: token}, timeout=REQUEST_TIMEOUT)
            if resp.status_code == 200:
                return resp.text
        except Exception as e:
            logger.error("CAPTCHA 제출 후 요청 실패: %s", e)
        return None

    # ─── 파싱 및 데이터 추출 ─────────────────────────────

    def _parse(self, url: str, html: str, http_code: int) -> CrawlResult:
        """
        BeautifulSoup으로 HTML을 파싱하고 기본 데이터를 추출한다.
        실제 사용 시에는 이 메서드를 서브클래스에서 오버라이드해
        사이트별 CSS 셀렉터나 XPath를 적용한다.
        """
        soup = BeautifulSoup(html, "lxml")

        title = soup.title.get_text(strip=True) if soup.title else ""

        # 예시: 메타 설명, OG 태그, 첫 번째 h1 추출
        data: dict[str, Any] = {
            "meta_description": _meta(soup, "description"),
            "og_title": _meta(soup, "og:title", prop=True),
            "og_image": _meta(soup, "og:image", prop=True),
            "h1": soup.h1.get_text(strip=True) if soup.h1 else "",
            # 페이지 내 모든 링크 — 필요 없으면 제거
            "links": [
                a["href"] for a in soup.find_all("a", href=True)
                if a["href"].startswith("http")
            ][:20],  # 최대 20개로 제한
        }

        return CrawlResult(url=url, status="ok", title=title,
                           data=data, http_code=http_code)

    # ─── 저장 ────────────────────────────────────────────

    def _save_json(self, results: list[CrawlResult], filename: str) -> Path:
        path = OUTPUT_DIR / f"{filename}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump([asdict(r) for r in results], f, ensure_ascii=False, indent=2)
        logger.info("JSON 저장: %s (%d건)", path, len(results))
        return path

    def _save_csv(self, results: list[CrawlResult], filename: str) -> Path:
        path = OUTPUT_DIR / f"{filename}.csv"
        if not results:
            return path
        fieldnames = list(asdict(results[0]).keys())
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in results:
                row = asdict(r)
                # dict 타입 필드는 JSON 문자열로 직렬화
                row["data"] = json.dumps(row["data"], ensure_ascii=False)
                writer.writerow(row)
        logger.info("CSV 저장: %s (%d건)", path, len(results))
        return path


# ─── 파싱 헬퍼 ───────────────────────────────────────────

def _meta(soup: BeautifulSoup, name: str, prop: bool = False) -> str:
    """메타 태그 내용을 추출한다."""
    attr = "property" if prop else "name"
    tag = soup.find("meta", attrs={attr: name})
    return tag.get("content", "") if tag else ""
