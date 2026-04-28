"""
honeypot_detector.py  —  24번: Honeypot 자동 감지
────────────────────────────────────────────────────
Honeypot은 봇을 함정에 빠뜨리기 위해 사이트에 숨겨진 요소다.

Honeypot 유형:
  1. CSS 숨김 필드: display:none / visibility:hidden / opacity:0 인 입력 필드
     → 사람은 보이지 않아 입력 안 하지만 봇은 모든 필드를 채움
  2. 투명 링크: 색이 배경과 같거나 폭/높이가 0인 링크
     → 사람은 클릭 안 하지만 봇은 모든 링크를 크롤링
  3. 위장 링크: /admin, /trap, /honeypot 등의 경로
     → robots.txt에 Disallow되어 있지만 봇은 무시함
  4. 무한 루프 페이지: 크롤러를 무한히 돌게 만드는 링크 구조
  5. 타이밍 트랩: 즉시 제출하면 봇으로 판정하는 폼

이 모듈은 위 모든 패턴을 감지하고 크롤러를 보호한다.
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class HoneypotReport:
    url: str
    hidden_fields: list[str] = field(default_factory=list)      # 숨겨진 입력 필드 name
    trap_links: list[str]    = field(default_factory=list)      # 함정 링크 URL
    suspicious_links: list[str] = field(default_factory=list)  # 의심 링크
    timing_trap: bool = False                                    # 타이밍 트랩 감지
    is_safe: bool = True

    def summary(self) -> str:
        issues = []
        if self.hidden_fields:
            issues.append(f"숨김 필드 {len(self.hidden_fields)}개")
        if self.trap_links:
            issues.append(f"함정 링크 {len(self.trap_links)}개")
        if self.suspicious_links:
            issues.append(f"의심 링크 {len(self.suspicious_links)}개")
        if self.timing_trap:
            issues.append("타이밍 트랩")
        return " | ".join(issues) if issues else "안전"


# 함정 경로 패턴 (robots.txt Disallow 항목과 겹치는 경우가 많음)
_TRAP_PATH_PATTERNS = [
    r"/trap", r"/honeypot", r"/bot-trap", r"/crawler-trap",
    r"/admin/?$", r"/wp-admin", r"/.git", r"/.env",
    r"/hidden", r"/secret", r"/private",
    r"/infinite", r"/loop",
]

# 숨겨진 필드 탐지: CSS 스타일 기반
_HIDDEN_STYLE_PATTERNS = [
    re.compile(r"display\s*:\s*none", re.I),
    re.compile(r"visibility\s*:\s*hidden", re.I),
    re.compile(r"opacity\s*:\s*0[^.]", re.I),
    re.compile(r"position\s*:\s*absolute.*left\s*:\s*-\d{4,}", re.I),
    re.compile(r"width\s*:\s*0", re.I),
    re.compile(r"height\s*:\s*0", re.I),
]


class HoneypotDetector:
    """
    HTML 분석 기반 Honeypot 감지기.

    사용법:
        detector = HoneypotDetector()
        report = detector.analyze(html, url="https://example.com")
        safe_links = detector.filter_links(all_links, base_url)

        if not report.is_safe:
            logger.warning("Honeypot 감지: %s", report.summary())
    """

    def __init__(
        self,
        check_robots_txt: bool = True,
        max_link_depth: int = 3,
    ) -> None:
        self._check_robots = check_robots_txt
        self._max_depth = max_link_depth
        self._robots_cache: dict[str, set] = {}  # domain → disallowed paths

    # ─── 메인 분석 ──────────────────────────────────────

    def analyze(self, html: str, url: str) -> HoneypotReport:
        """
        HTML 전체를 분석해 Honeypot 요소를 감지한다.
        """
        report = HoneypotReport(url=url)
        soup = BeautifulSoup(html, "lxml")

        report.hidden_fields   = self._find_hidden_fields(soup)
        report.trap_links      = self._find_trap_links(soup, url)
        report.suspicious_links = self._find_suspicious_links(soup, url)
        report.timing_trap     = self._detect_timing_trap(soup)
        report.is_safe = (
            len(report.hidden_fields) == 0
            and len(report.trap_links) == 0
            and not report.timing_trap
        )

        if not report.is_safe:
            logger.warning("[Honeypot] %s | %s", url[:60], report.summary())
        else:
            logger.debug("[Honeypot] 안전: %s", url[:60])

        return report

    def filter_links(self, links: list[str], base_url: str) -> list[str]:
        """
        링크 목록에서 Honeypot 링크를 제거하고 안전한 링크만 반환한다.
        BFS 크롤러의 link_tracker와 연동해 사용한다.
        """
        domain = urlparse(base_url).netloc
        safe = []
        for link in links:
            if self._is_trap_url(link, domain):
                logger.debug("[Honeypot] 함정 링크 제거: %s", link)
                continue
            safe.append(link)
        return safe

    def get_safe_form_fields(
        self,
        html: str,
        form_selector: str = "form",
    ) -> dict[str, str]:
        """
        폼에서 사람에게 보이는 필드만 반환한다.
        숨겨진 Honeypot 필드는 제외한다.
        일반 type=hidden 필드(CSRF 토큰 등)는 유지한다.
        """
        soup = BeautifulSoup(html, "lxml")
        form = soup.select_one(form_selector)
        if not form:
            return {}

        fields = {}
        for inp in form.find_all(["input", "textarea", "select"]):
            name = inp.get("name", "")
            if not name:
                continue
            inp_type = inp.get("type", "text").lower()

            # CSRF 토큰 등 정상적인 hidden 필드는 포함
            if inp_type == "hidden":
                fields[name] = inp.get("value", "")
                continue

            # 봇 함정 필드: CSS로 숨겨진 것은 제외
            if self._is_visually_hidden(inp):
                logger.debug("[Honeypot] 숨김 필드 제외: %s", name)
                continue

            fields[name] = inp.get("value", "")

        return fields

    # ─── 감지 로직 ──────────────────────────────────────

    def _find_hidden_fields(self, soup: BeautifulSoup) -> list[str]:
        """CSS로 숨겨진 입력 필드를 찾는다."""
        hidden = []
        for inp in soup.find_all("input"):
            inp_type = inp.get("type", "text").lower()
            if inp_type == "hidden":
                continue  # 정상 hidden 필드는 패스
            name = inp.get("name", "")
            if not name:
                continue
            if self._is_visually_hidden(inp):
                hidden.append(name)
        return hidden

    def _find_trap_links(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """알려진 함정 경로 패턴과 일치하는 링크를 찾는다."""
        traps = []
        domain = urlparse(base_url).netloc
        for a in soup.find_all("a", href=True):
            href = urljoin(base_url, a["href"])
            if self._is_trap_url(href, domain):
                traps.append(href)
        return traps

    def _find_suspicious_links(self, soup: BeautifulSoup, base_url: str) -> list[str]:
        """보이지 않는 링크(투명, 크기 0)를 찾는다."""
        suspicious = []
        for a in soup.find_all("a", href=True):
            if self._is_visually_hidden(a):
                href = urljoin(base_url, a["href"])
                suspicious.append(href)
        return suspicious

    def _detect_timing_trap(self, soup: BeautifulSoup) -> bool:
        """
        타이밍 트랩 패턴을 감지한다.
        예: 폼에 data-min-time 속성이 있거나 JS 타이머 함수가 있음.
        """
        # 폼에 최소 제출 시간 속성
        for form in soup.find_all("form"):
            if form.get("data-min-time") or form.get("data-honeypot"):
                return True

        # JS에서 타이밍 체크 패턴
        for script in soup.find_all("script"):
            text = script.get_text()
            timing_patterns = [
                r"Date\.now\(\)",
                r"new Date\(\)",
                r"performance\.now\(\)",
                r"startTime",
                r"formLoadTime",
            ]
            if any(re.search(p, text) for p in timing_patterns):
                if "submit" in text.lower() or "form" in text.lower():
                    return True

        return False

    # ─── 유틸 ────────────────────────────────────────────

    @staticmethod
    def _is_visually_hidden(tag) -> bool:
        """태그가 시각적으로 숨겨져 있는지 판단한다."""
        # style 속성 직접 확인
        style = tag.get("style", "")
        if any(pat.search(style) for pat in _HIDDEN_STYLE_PATTERNS):
            return True

        # aria-hidden
        if tag.get("aria-hidden") == "true":
            return True

        # class 이름 기반 (common hidden class names)
        classes = " ".join(tag.get("class", []))
        hidden_classes = re.compile(
            r"\b(hidden|invisible|sr-only|d-none|hide|off-screen|visually-hidden)\b",
            re.I
        )
        if hidden_classes.search(classes):
            return True

        return False

    @staticmethod
    def _is_trap_url(url: str, current_domain: str) -> bool:
        """URL이 함정 경로 패턴과 일치하는지 확인한다."""
        parsed = urlparse(url)
        # 다른 도메인은 제외
        if parsed.netloc and parsed.netloc != current_domain:
            return False
        path = parsed.path
        for pattern in _TRAP_PATH_PATTERNS:
            if re.search(pattern, path, re.I):
                return True
        return False


# ─── 전역 싱글톤 ─────────────────────────────────────────
honeypot_detector = HoneypotDetector()
