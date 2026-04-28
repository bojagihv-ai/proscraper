"""
captcha_solver.py
─────────────────
CAPTCHA를 감지하고 외부 해결 서비스에 위임한다.

전략 우선순위:
  1. 인간처럼 보이는 동작(느린 요청, IP 분산, 헤더 회전)으로 CAPTCHA가
     애초에 나타나지 않도록 한다.
  2. 그래도 나타나면 2Captcha 등 유료 서비스로 자동 해결한다.

지원하는 CAPTCHA 유형:
  - reCAPTCHA v2 (sitekey 기반)
  - reCAPTCHA v3
  - hCaptcha
  - 이미지 CAPTCHA (base64 인코딩)

CAPTCHA_PROVIDER=none 으로 설정하면 이 모듈은 아무것도 하지 않는다.
"""

import base64
import logging
import time
from typing import Optional

from config import CAPTCHA_API_KEY, CAPTCHA_PROVIDER

logger = logging.getLogger(__name__)


class CaptchaSolver:
    """
    CAPTCHA 해결 추상화 클래스.
    실제 API 호출은 제공자별 서브클래스가 담당한다.
    """

    def solve_recaptcha_v2(self, site_key: str, page_url: str) -> Optional[str]:
        raise NotImplementedError

    def solve_recaptcha_v3(
        self, site_key: str, page_url: str, action: str = "verify"
    ) -> Optional[str]:
        raise NotImplementedError

    def solve_hcaptcha(self, site_key: str, page_url: str) -> Optional[str]:
        raise NotImplementedError

    def solve_image(self, image_bytes: bytes) -> Optional[str]:
        raise NotImplementedError


class TwoCaptchaSolver(CaptchaSolver):
    """
    2Captcha API를 사용해 CAPTCHA를 해결한다.
    https://2captcha.com/api-docs

    동작 원리:
      1. CAPTCHA 정보(sitekey, URL 또는 이미지)를 2Captcha 서버에 전송한다.
      2. 태스크 ID를 받아 일정 간격으로 결과를 폴링한다.
      3. 해결된 토큰을 원본 페이지 폼에 삽입한 뒤 제출한다.
    """

    def __init__(self, api_key: str) -> None:
        if not api_key:
            raise ValueError("CAPTCHA_API_KEY가 설정되지 않았습니다.")
        # twocaptcha 패키지가 없으면 ImportError — 선택 의존성
        from twocaptcha import TwoCaptcha  # type: ignore
        self._solver = TwoCaptcha(api_key)
        logger.info("2Captcha 솔버 초기화 완료")

    def solve_recaptcha_v2(self, site_key: str, page_url: str) -> Optional[str]:
        """
        reCAPTCHA v2 해결.
        반환값: g-recaptcha-response 토큰 문자열.
        이 토큰을 폼의 hidden 필드에 넣고 POST 요청을 보내면 된다.
        """
        try:
            logger.info("reCAPTCHA v2 해결 요청 중...")
            result = self._solver.recaptcha(sitekey=site_key, url=page_url)
            token = result["code"]
            logger.info("reCAPTCHA v2 해결 성공 (토큰 앞 20자): %s…", token[:20])
            return token
        except Exception as e:
            logger.error("reCAPTCHA v2 해결 실패: %s", e)
            return None

    def solve_recaptcha_v3(
        self, site_key: str, page_url: str, action: str = "verify"
    ) -> Optional[str]:
        """reCAPTCHA v3 해결 — action 파라미터를 페이지에 맞게 지정한다."""
        try:
            logger.info("reCAPTCHA v3 해결 요청 중 (action=%s)...", action)
            result = self._solver.recaptcha(
                sitekey=site_key, url=page_url, version="v3", action=action, score=0.9
            )
            return result["code"]
        except Exception as e:
            logger.error("reCAPTCHA v3 해결 실패: %s", e)
            return None

    def solve_hcaptcha(self, site_key: str, page_url: str) -> Optional[str]:
        """hCaptcha 해결 — 반환 토큰을 h-captcha-response 필드에 삽입한다."""
        try:
            logger.info("hCaptcha 해결 요청 중...")
            result = self._solver.hcaptcha(sitekey=site_key, url=page_url)
            return result["code"]
        except Exception as e:
            logger.error("hCaptcha 해결 실패: %s", e)
            return None

    def solve_image(self, image_bytes: bytes) -> Optional[str]:
        """이미지 CAPTCHA 해결 — 바이트를 base64로 인코딩해 서비스에 보낸다."""
        try:
            b64 = base64.b64encode(image_bytes).decode()
            result = self._solver.normal(b64)
            return result["code"]
        except Exception as e:
            logger.error("이미지 CAPTCHA 해결 실패: %s", e)
            return None


class NullSolver(CaptchaSolver):
    """CAPTCHA 서비스 미설정 시 사용하는 더미 솔버."""

    def solve_recaptcha_v2(self, site_key: str, page_url: str) -> Optional[str]:
        logger.warning("CAPTCHA 서비스가 설정되지 않아 reCAPTCHA v2를 건너뜁니다.")
        return None

    def solve_recaptcha_v3(self, site_key: str, page_url: str, action: str = "verify") -> Optional[str]:
        logger.warning("CAPTCHA 서비스가 설정되지 않아 reCAPTCHA v3를 건너뜁니다.")
        return None

    def solve_hcaptcha(self, site_key: str, page_url: str) -> Optional[str]:
        logger.warning("CAPTCHA 서비스가 설정되지 않아 hCaptcha를 건너뜁니다.")
        return None

    def solve_image(self, image_bytes: bytes) -> Optional[str]:
        logger.warning("CAPTCHA 서비스가 설정되지 않아 이미지 CAPTCHA를 건너뜁니다.")
        return None


def get_solver() -> CaptchaSolver:
    """설정에 따라 적절한 솔버 인스턴스를 반환하는 팩토리 함수."""
    if CAPTCHA_PROVIDER == "2captcha" and CAPTCHA_API_KEY:
        return TwoCaptchaSolver(CAPTCHA_API_KEY)
    return NullSolver()


# ─── CAPTCHA 감지 유틸 ──────────────────────────────────

def detect_captcha(html: str) -> Optional[str]:
    """
    HTML에서 CAPTCHA 유형을 감지한다.
    반환값: "recaptcha_v2" | "recaptcha_v3" | "hcaptcha" | None
    """
    html_lower = html.lower()

    if "hcaptcha.com/captcha" in html_lower or 'data-sitekey' in html_lower and 'hcaptcha' in html_lower:
        return "hcaptcha"
    if "www.google.com/recaptcha" in html_lower or "recaptcha/api.js" in html_lower:
        # v3는 grecaptcha.execute()를 사용하는 경우가 많다
        if "grecaptcha.execute" in html_lower:
            return "recaptcha_v3"
        return "recaptcha_v2"
    if "cf-challenge" in html_lower or "ray id" in html_lower:
        # Cloudflare 챌린지 — cloudscraper가 처리해야 함
        return "cloudflare"

    return None


def extract_sitekey(html: str) -> Optional[str]:
    """HTML에서 reCAPTCHA / hCaptcha sitekey를 추출한다."""
    import re
    patterns = [
        r'data-sitekey=["\']([^"\']+)["\']',
        r'"sitekey":\s*["\']([^"\']+)["\']',
        r'k=([A-Za-z0-9_-]{40})',  # URL 파라미터 형식
    ]
    for pat in patterns:
        m = re.search(pat, html)
        if m:
            return m.group(1)
    return None
