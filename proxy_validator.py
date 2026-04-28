"""
proxy_validator.py  —  15번: SOCKS5 + 프록시 자동 품질 검증
──────────────────────────────────────────────────────────────
프록시 사용 전 다음을 자동 검증한다:
  1. 연결 가능 여부 + 응답 속도 측정
  2. 익명성 레벨 (투명 < 익명 < 엘리트)
     - 투명: X-Forwarded-For에 실제 IP 노출 → 최악
     - 익명: 프록시 사용 사실은 알리지만 실제 IP 숨김
     - 엘리트: 프록시 사용 사실 자체를 숨김 → 최선
  3. IP 블랙리스트 포함 여부 (proxycheck.io API)
  4. IP 국가 및 ISP 정보 (지역 기반 차단 우회 확인용)

SOCKS5 프록시는 HTTP 프록시와 달리 X-Forwarded-For 헤더를 추가하지 않아
엘리트 수준의 익명성을 기본 제공한다.
"""

import asyncio
import concurrent.futures
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class AnonymityLevel(str, Enum):
    TRANSPARENT = "transparent"   # 실제 IP 노출
    ANONYMOUS   = "anonymous"     # 프록시 사용 알려짐
    ELITE       = "elite"         # 완전 익명
    UNKNOWN     = "unknown"


@dataclass
class ProxyResult:
    url: str
    alive: bool = False
    latency_ms: float = 0.0
    anonymity: AnonymityLevel = AnonymityLevel.UNKNOWN
    country: str = ""
    isp: str = ""
    ip: str = ""
    blacklisted: bool = False
    error: str = ""
    score: int = 0          # 0~100, 높을수록 좋음

    def is_usable(self) -> bool:
        return (
            self.alive
            and not self.blacklisted
            and self.anonymity in (AnonymityLevel.ANONYMOUS, AnonymityLevel.ELITE)
            and self.latency_ms < 5000
        )


# ─── 검증 로직 ──────────────────────────────────────────

class ProxyValidator:
    """
    프록시 풀에서 사용 가능한 것만 필터링한다.
    병렬 검증으로 대량의 프록시를 빠르게 처리한다.
    """

    def __init__(
        self,
        timeout: int = 10,
        workers: int = 20,
        check_blacklist: bool = False,   # proxycheck.io API 키 필요
        proxycheck_api_key: str = "",
    ) -> None:
        self.timeout = timeout
        self.workers = workers
        self.check_blacklist = check_blacklist
        self._api_key = proxycheck_api_key

    # ─── 퍼블릭 API ─────────────────────────────────────

    def validate_all(self, proxy_urls: list[str]) -> list[ProxyResult]:
        """
        프록시 목록 전체를 병렬로 검증하고 결과를 반환한다.
        결과는 score 내림차순으로 정렬된다.
        """
        logger.info("프록시 검증 시작: %d개 (workers=%d)", len(proxy_urls), self.workers)
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.workers) as ex:
            futures = {ex.submit(self._validate_one, url): url for url in proxy_urls}
            results = []
            for f in concurrent.futures.as_completed(futures):
                results.append(f.result())

        results.sort(key=lambda r: r.score, reverse=True)
        alive = sum(1 for r in results if r.alive)
        usable = sum(1 for r in results if r.is_usable())
        logger.info("검증 완료: 전체=%d, 살아있음=%d, 사용가능=%d", len(results), alive, usable)
        return results

    def filter_usable(self, proxy_urls: list[str]) -> list[str]:
        """사용 가능한 프록시 URL만 반환한다."""
        results = self.validate_all(proxy_urls)
        return [r.url for r in results if r.is_usable()]

    def validate_one(self, proxy_url: str) -> ProxyResult:
        return self._validate_one(proxy_url)

    # ─── 단일 프록시 검증 ────────────────────────────────

    def _validate_one(self, proxy_url: str) -> ProxyResult:
        result = ProxyResult(url=proxy_url)
        try:
            # 1. 기본 연결 + IP 확인
            ip, latency = self._check_connectivity(proxy_url)
            if not ip:
                result.error = "연결 실패"
                return result

            result.alive = True
            result.latency_ms = latency
            result.ip = ip

            # 2. 익명성 레벨 확인
            result.anonymity = self._check_anonymity(proxy_url, ip)

            # 3. 지역 정보
            geo = self._get_geo_info(ip)
            result.country = geo.get("country", "")
            result.isp = geo.get("isp", "")

            # 4. 블랙리스트 확인 (선택)
            if self.check_blacklist and self._api_key:
                result.blacklisted = self._check_blacklist(ip)

            # 5. 점수 계산
            result.score = self._calculate_score(result)

        except Exception as e:
            result.error = str(e)
            logger.debug("프록시 검증 오류 (%s): %s", proxy_url[:30], e)

        return result

    def _check_connectivity(self, proxy_url: str) -> tuple[str, float]:
        """
        프록시를 통해 ipify.org에 접속해 외부 IP와 응답 시간을 반환한다.
        실패 시 ("", 0) 반환.
        """
        try:
            import requests  # type: ignore
            proxies = {"http": proxy_url, "https": proxy_url}
            start = time.monotonic()
            resp = requests.get(
                "https://api.ipify.org?format=json",
                proxies=proxies,
                timeout=self.timeout,
            )
            latency = (time.monotonic() - start) * 1000
            ip = resp.json().get("ip", "")
            return ip, latency
        except Exception:
            return "", 0.0

    def _check_anonymity(self, proxy_url: str, proxy_ip: str) -> AnonymityLevel:
        """
        익명성 레벨을 판별한다.
        httpbin.org/headers로 서버가 받은 헤더를 확인해
        X-Forwarded-For, X-Real-IP 등의 노출 여부를 본다.
        """
        try:
            import requests  # type: ignore
            proxies = {"http": proxy_url, "https": proxy_url}
            resp = requests.get(
                "http://httpbin.org/headers",
                proxies=proxies,
                timeout=self.timeout,
            )
            headers = resp.json().get("headers", {})

            # 실제 IP가 헤더에 있으면 투명 프록시
            reveal_headers = ["X-Forwarded-For", "X-Real-Ip", "Via", "Forwarded"]
            exposed = any(h in headers for h in reveal_headers)

            if exposed:
                return AnonymityLevel.TRANSPARENT
            # 프록시 IP가 헤더에 없으면 엘리트
            if proxy_ip not in str(headers):
                return AnonymityLevel.ELITE
            return AnonymityLevel.ANONYMOUS

        except Exception:
            return AnonymityLevel.UNKNOWN

    def _get_geo_info(self, ip: str) -> dict:
        """ip-api.com으로 IP의 국가/ISP 정보를 조회한다."""
        try:
            import requests  # type: ignore
            resp = requests.get(
                f"http://ip-api.com/json/{ip}?fields=country,isp,org",
                timeout=5,
            )
            return resp.json()
        except Exception:
            return {}

    def _check_blacklist(self, ip: str) -> bool:
        """proxycheck.io로 IP가 악용 DB에 등록됐는지 확인한다."""
        try:
            import requests  # type: ignore
            url = f"https://proxycheck.io/v2/{ip}?key={self._api_key}&vpn=1&risk=1"
            resp = requests.get(url, timeout=5).json()
            return resp.get(ip, {}).get("proxy", "no") == "yes"
        except Exception:
            return False

    @staticmethod
    def _calculate_score(r: ProxyResult) -> int:
        """
        프록시 품질 점수 (0~100):
          - 익명성 레벨: 엘리트 50, 익명 30, 투명 0
          - 응답 속도: 500ms 이하 30점, 이후 감점
          - 블랙리스트: -50점
          - 국가 정보 있음: +10점
        """
        if not r.alive:
            return 0

        score = 0

        # 익명성
        if r.anonymity == AnonymityLevel.ELITE:
            score += 50
        elif r.anonymity == AnonymityLevel.ANONYMOUS:
            score += 30

        # 속도
        if r.latency_ms < 500:
            score += 30
        elif r.latency_ms < 1500:
            score += 20
        elif r.latency_ms < 3000:
            score += 10

        # 블랙리스트
        if r.blacklisted:
            score -= 50

        # 지역 정보
        if r.country:
            score += 10

        return max(0, score)


# ─── SOCKS5 파서 ─────────────────────────────────────────

def parse_proxy_line(line: str) -> Optional[str]:
    """
    다양한 형식의 프록시 문자열을 정규화된 URL로 변환한다.

    지원 형식:
      host:port
      host:port:user:pass
      socks5://host:port
      http://user:pass@host:port
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    if "://" in line:
        return line

    parts = line.split(":")
    if len(parts) == 2:
        return f"http://{parts[0]}:{parts[1]}"
    if len(parts) == 4:
        host, port, user, pwd = parts
        return f"http://{user}:{pwd}@{host}:{port}"

    return None
