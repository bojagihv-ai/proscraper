"""
tor_manager.py  —  14번: Tor 네트워크 + 자동 회로 갱신
──────────────────────────────────────────────────────────
Tor Exit Node는 매번 바뀌고 전 세계 자원봉사자 서버를 사용한다.
일반 프록시와 달리 블랙리스트에 올리기 어렵다.

차단 감지 시 NEWNYM 신호로 새 회로(새 IP)를 즉시 발급받는다.

사전 준비:
  Windows: https://www.torproject.org/download/ 에서 Tor Expert Bundle 설치
  pip install stem requests[socks] PySocks

Tor 설정 (torrc 파일에 추가):
  ControlPort 9051
  HashedControlPassword (tor --hash-password "your_password" 로 생성)
  SocksPort 9050
"""

import logging
import socket
import time
from typing import Optional

logger = logging.getLogger(__name__)

TOR_SOCKS_HOST = "127.0.0.1"
TOR_SOCKS_PORT = 9050
TOR_CONTROL_PORT = 9051


class TorManager:
    """
    Tor 연결 및 회로 관리.

    사용법:
        tor = TorManager(control_password="your_password")
        if tor.is_running():
            proxies = tor.get_proxies()
            # requests.get(url, proxies=proxies) 로 사용
            tor.new_circuit()  # 새 IP 발급
    """

    def __init__(
        self,
        control_password: str = "",
        socks_host: str = TOR_SOCKS_HOST,
        socks_port: int = TOR_SOCKS_PORT,
        control_port: int = TOR_CONTROL_PORT,
        min_circuit_interval: float = 10.0,  # 최소 회로 갱신 간격 (초)
    ) -> None:
        self._password = control_password
        self._socks_host = socks_host
        self._socks_port = socks_port
        self._control_port = control_port
        self._min_interval = min_circuit_interval
        self._last_new_circuit = 0.0
        self._controller = None
        self._consecutive_blocks = 0

    # ─── 연결 관리 ──────────────────────────────────────

    def connect(self) -> bool:
        """Tor 컨트롤러에 연결한다."""
        try:
            from stem import Signal  # type: ignore
            from stem.control import Controller  # type: ignore

            self._controller = Controller.from_port(port=self._control_port)
            self._controller.authenticate(password=self._password)
            logger.info("Tor 컨트롤러 연결 성공 (포트 %d)", self._control_port)
            return True
        except ImportError:
            logger.warning("stem 미설치: pip install stem")
            return False
        except Exception as e:
            logger.warning("Tor 컨트롤러 연결 실패: %s", e)
            return False

    def disconnect(self) -> None:
        if self._controller:
            try:
                self._controller.close()
            except Exception:
                pass
            self._controller = None

    def is_running(self) -> bool:
        """Tor SOCKS 포트가 열려 있는지 확인한다."""
        try:
            with socket.create_connection(
                (self._socks_host, self._socks_port), timeout=2
            ):
                return True
        except OSError:
            return False

    # ─── 회로 갱신 ──────────────────────────────────────

    def new_circuit(self, force: bool = False) -> bool:
        """
        NEWNYM 신호로 새 Tor 회로를 요청한다 (= 새 Exit Node IP).
        Tor는 10초에 한 번만 새 회로를 발급하므로 간격을 제한한다.
        force=True면 간격 제한 무시.
        """
        now = time.monotonic()
        if not force and now - self._last_new_circuit < self._min_interval:
            remaining = self._min_interval - (now - self._last_new_circuit)
            logger.debug("회로 갱신 대기: %.1f초 후 가능", remaining)
            time.sleep(remaining)

        try:
            if not self._controller:
                self.connect()

            from stem import Signal  # type: ignore
            self._controller.signal(Signal.NEWNYM)
            self._last_new_circuit = time.monotonic()
            self._consecutive_blocks = 0

            # 새 회로가 구축될 때까지 잠깐 대기 (보통 2~5초)
            time.sleep(3)
            new_ip = self.current_ip()
            logger.info("Tor 새 회로 발급 완료. 현재 IP: %s", new_ip or "확인 불가")
            return True

        except Exception as e:
            logger.error("회로 갱신 실패: %s", e)
            return False

    def on_blocked(self) -> None:
        """차단 감지 시 호출. 연속 차단이 많아지면 더 빠르게 회로를 갱신한다."""
        self._consecutive_blocks += 1
        logger.info("차단 감지 #%d → 새 회로 요청", self._consecutive_blocks)
        self.new_circuit(force=(self._consecutive_blocks > 2))

    # ─── 프록시 설정 ────────────────────────────────────

    def get_proxies(self) -> dict:
        """requests / cloudscraper에 전달할 프록시 딕셔너리."""
        proxy = f"socks5h://{self._socks_host}:{self._socks_port}"
        # socks5h: DNS도 Tor를 통해 해석 (DNS 누출 방지)
        return {"http": proxy, "https": proxy}

    def get_playwright_proxy(self) -> dict:
        """Playwright 컨텍스트에 전달할 프록시 딕셔너리."""
        return {
            "server": f"socks5://{self._socks_host}:{self._socks_port}"
        }

    # ─── 상태 확인 ──────────────────────────────────────

    def current_ip(self) -> Optional[str]:
        """현재 Tor Exit Node의 IP 주소를 조회한다."""
        try:
            import requests as _req  # type: ignore
            resp = _req.get(
                "https://api.ipify.org",
                proxies=self.get_proxies(),
                timeout=10,
            )
            return resp.text.strip()
        except Exception:
            return None

    def circuit_info(self) -> dict:
        """현재 Tor 회로 정보를 반환한다."""
        if not self._controller:
            return {"connected": False}
        try:
            circuits = list(self._controller.get_circuits())
            established = [c for c in circuits if c.status == "BUILT"]
            return {
                "connected": True,
                "total_circuits": len(circuits),
                "established": len(established),
                "consecutive_blocks": self._consecutive_blocks,
                "last_new_circuit": self._last_new_circuit,
            }
        except Exception as e:
            return {"connected": False, "error": str(e)}


class TorRotatingSession:
    """
    TorManager를 사용해 차단 시 자동으로 새 IP를 발급받는 세션 래퍼.

    사용법:
        session = TorRotatingSession(control_password="pass")
        response = session.get("https://example.com")
    """

    def __init__(
        self,
        control_password: str = "",
        max_blocks_before_circuit: int = 1,
        max_retries: int = 5,
    ) -> None:
        self._tor = TorManager(control_password=control_password)
        self._max_blocks = max_blocks_before_circuit
        self._max_retries = max_retries
        self._session = self._build_session()
        self._tor.connect()

    def get(self, url: str, **kwargs):
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self._request("POST", url, **kwargs)

    def _request(self, method: str, url: str, **kwargs):
        for attempt in range(self._max_retries):
            try:
                kwargs.setdefault("proxies", self._tor.get_proxies())
                kwargs.setdefault("timeout", 30)
                resp = self._session.request(method, url, **kwargs)

                if resp.status_code in (403, 429, 503):
                    logger.warning("[%d] 차단 → 회로 갱신 (시도 %d/%d)",
                                   resp.status_code, attempt + 1, self._max_retries)
                    self._tor.on_blocked()
                    continue

                return resp

            except Exception as e:
                logger.debug("요청 오류 (시도 %d): %s", attempt + 1, e)
                if attempt < self._max_retries - 1:
                    self._tor.new_circuit()

        raise RuntimeError(f"Tor 요청 최대 재시도 초과: {url}")

    def _build_session(self):
        try:
            import cloudscraper  # type: ignore
            s = cloudscraper.create_scraper()
        except ImportError:
            import requests  # type: ignore
            s = requests.Session()
        return s
