"""
doh_resolver.py  —  16번: DNS over HTTPS (DoH)
────────────────────────────────────────────────
일반 DNS는 UDP 평문으로 전송되어:
  - ISP가 도메인 이름을 감지하고 차단 가능
  - DNS 응답을 위조(DNS Spoofing) 가능
  - CDN 기반 차단 시스템이 개입 가능

DoH는 DNS 쿼리를 HTTPS로 암호화해 위의 모든 문제를 해결한다.
Cloudflare(1.1.1.1), Google(8.8.8.8), Quad9(9.9.9.9) 중 선택.

pip install dnspython httpx
"""

import ipaddress
import logging
import socket
import threading
from typing import Optional

logger = logging.getLogger(__name__)

# DoH 제공자 목록 — 실패 시 다음 제공자로 폴백
_DOH_PROVIDERS = [
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/dns-query",
    "https://dns.quad9.net/dns-query",
]


class DoHResolver:
    """
    DNS over HTTPS 리졸버.
    DNS 쿼리를 HTTPS로 암호화해 ISP 기반 DNS 차단을 우회한다.

    사용법:
        resolver = DoHResolver()
        ip = resolver.resolve("blocked-domain.com")
        # → "1.2.3.4" 또는 None

    requests 세션과 통합:
        resolver.patch_socket()  # socket.getaddrinfo를 DoH로 교체
        # 이후 모든 requests.get()이 DoH를 사용
    """

    def __init__(
        self,
        providers: list[str] = None,
        cache_ttl: int = 300,      # 캐시 유효 시간 (초)
        timeout: int = 5,
    ) -> None:
        self._providers = providers or _DOH_PROVIDERS
        self._current_provider_idx = 0
        self._cache: dict[str, tuple[list[str], float]] = {}  # domain → (ips, expire_time)
        self._lock = threading.Lock()
        self._cache_ttl = cache_ttl
        self._timeout = timeout

    # ─── 퍼블릭 API ─────────────────────────────────────

    def resolve(self, domain: str, record_type: str = "A") -> Optional[str]:
        """
        도메인 → IP 주소.
        캐시 → DoH → 일반 DNS 순으로 시도한다.
        """
        # IP 주소면 그대로 반환
        try:
            ipaddress.ip_address(domain)
            return domain
        except ValueError:
            pass

        # 캐시 확인
        cached = self._get_cached(domain)
        if cached:
            return cached[0]

        # DoH 쿼리
        ips = self._query_doh(domain, record_type)
        if ips:
            self._set_cached(domain, ips)
            return ips[0]

        # 폴백: 일반 DNS
        logger.debug("DoH 실패, 일반 DNS 사용: %s", domain)
        try:
            return socket.gethostbyname(domain)
        except socket.gaierror:
            return None

    def resolve_all(self, domain: str) -> list[str]:
        """도메인의 모든 A 레코드를 반환한다 (로드밸런서 대응)."""
        ips = self._query_doh(domain, "A")
        return ips or []

    def patch_socket(self) -> None:
        """
        socket.getaddrinfo를 DoH 기반으로 교체한다.
        이후 requests, httpx 등 모든 HTTP 라이브러리가 DoH를 사용한다.
        주의: 프로세스 전역에 영향을 미친다.
        """
        original_getaddrinfo = socket.getaddrinfo
        resolver = self

        def doh_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
            # localhost나 IP 주소는 바이패스
            if host in ("localhost", "127.0.0.1", "::1"):
                return original_getaddrinfo(host, port, family, type, proto, flags)
            try:
                ipaddress.ip_address(host)
                return original_getaddrinfo(host, port, family, type, proto, flags)
            except ValueError:
                pass

            ip = resolver.resolve(host)
            if ip:
                return original_getaddrinfo(ip, port, family, type, proto, flags)
            return original_getaddrinfo(host, port, family, type, proto, flags)

        socket.getaddrinfo = doh_getaddrinfo
        logger.info("DoH socket 패치 적용 완료")

    def unpatch_socket(self) -> None:
        """socket.getaddrinfo를 원래대로 복원한다."""
        import importlib
        importlib.reload(socket)
        logger.info("DoH socket 패치 해제 완료")

    # ─── DoH 쿼리 ────────────────────────────────────────

    def _query_doh(self, domain: str, record_type: str) -> list[str]:
        """
        DoH JSON API로 DNS 쿼리를 보낸다.
        실패 시 다음 제공자로 자동 전환한다.
        """
        for _ in range(len(self._providers)):
            provider = self._providers[self._current_provider_idx]
            try:
                ips = self._query_provider(provider, domain, record_type)
                if ips:
                    return ips
            except Exception as e:
                logger.debug("DoH 제공자 실패 (%s): %s", provider, e)
                # 다음 제공자로 전환
                self._current_provider_idx = (
                    self._current_provider_idx + 1
                ) % len(self._providers)

        return []

    def _query_provider(self, provider: str, domain: str, record_type: str) -> list[str]:
        """단일 DoH 제공자에 쿼리를 전송한다."""
        import requests  # type: ignore

        resp = requests.get(
            provider,
            params={"name": domain, "type": record_type},
            headers={
                "Accept": "application/dns-json",
                "User-Agent": "Mozilla/5.0",
            },
            timeout=self._timeout,
            verify=True,
        )
        resp.raise_for_status()
        data = resp.json()

        ips = []
        for answer in data.get("Answer", []):
            if answer.get("type") == 1:   # A 레코드
                ips.append(answer["data"])
            elif answer.get("type") == 28: # AAAA 레코드
                ips.append(answer["data"])

        return ips

    # ─── 캐시 ────────────────────────────────────────────

    def _get_cached(self, domain: str) -> Optional[list[str]]:
        import time
        with self._lock:
            entry = self._cache.get(domain)
            if entry and time.monotonic() < entry[1]:
                return entry[0]
        return None

    def _set_cached(self, domain: str, ips: list[str]) -> None:
        import time
        with self._lock:
            self._cache[domain] = (ips, time.monotonic() + self._cache_ttl)

    def cache_stats(self) -> dict:
        with self._lock:
            return {"cached_domains": len(self._cache)}


# 전역 DoH 리졸버 인스턴스
doh = DoHResolver()
