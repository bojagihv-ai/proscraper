"""
selector_extractor.py  —  우선순위 9: 자동 CSS 셀렉터 추출
────────────────────────────────────────────────────────────
Claude/OpenAI API에 HTML 샘플을 보내 데이터 추출용 CSS 셀렉터를 자동 생성한다.
반환된 셀렉터는 JSON 파일로 저장해 재사용한다.

ANTHROPIC_API_KEY 또는 OPENAI_API_KEY 환경변수 필요.
미설정 시 휴리스틱 기반 자동 감지로 폴백한다.
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

SELECTOR_CACHE_DIR = Path("selector_configs")
SELECTOR_CACHE_DIR.mkdir(exist_ok=True)


# ─── 휴리스틱 자동 감지 ─────────────────────────────────

_PRICE_PATTERNS = [
    r'price', r'cost', r'amount', r'won', r'krw', r'usd',
    r'₩', r'\$', r'할인', r'정가', r'판매가',
]
_TITLE_PATTERNS = [r'title', r'product.?name', r'item.?name', r'name', r'heading']
_IMAGE_PATTERNS = [r'thumbnail', r'product.?img', r'main.?img', r'gallery']


def heuristic_selectors(html: str) -> dict:
    """
    ML 없이 HTML 구조를 분석해 주요 셀렉터를 추측한다.
    h1은 보통 상품명, 가격 패턴 클래스는 가격, img[data-src]는 지연 로딩 이미지.
    """
    soup = BeautifulSoup(html, "lxml")
    result = {}

    # 제목 — h1 우선
    if soup.h1:
        result["title"] = "h1"
    else:
        tag = _find_by_patterns(soup, _TITLE_PATTERNS)
        if tag:
            result["title"] = _to_selector(tag)

    # 가격
    tag = _find_by_patterns(soup, _PRICE_PATTERNS)
    if tag:
        result["price"] = _to_selector(tag)

    # 이미지
    img = soup.find("img", src=re.compile(r"\.(jpg|jpeg|png|webp)", re.I))
    if img:
        # data-src (지연 로딩) 우선
        if img.get("data-src"):
            result["image"] = "img[data-src]"
        else:
            result["image"] = _to_selector(img)

    # 설명
    desc = soup.find(attrs={"class": re.compile(r"desc|detail|summary|content", re.I)})
    if desc:
        result["description"] = _to_selector(desc)

    return result


def _find_by_patterns(soup, patterns: list) -> Optional[object]:
    combined = re.compile("|".join(patterns), re.I)
    tag = soup.find(attrs={"class": combined})
    if not tag:
        tag = soup.find(attrs={"id": combined})
    return tag


def _to_selector(tag) -> str:
    if tag.get("id"):
        return f"#{tag['id']}"
    classes = tag.get("class", [])
    if classes:
        return f"{tag.name}.{'.'.join(classes[:2])}"
    return tag.name


# ─── AI 기반 셀렉터 생성 ─────────────────────────────────

def ai_extract_selectors(html: str, target_fields: list[str] = None) -> dict:
    """
    Claude API로 CSS 셀렉터를 자동 생성한다.
    실패 시 휴리스틱으로 폴백한다.
    """
    if target_fields is None:
        target_fields = ["title", "price", "image", "description", "rating", "stock"]

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        logger.info("ANTHROPIC_API_KEY 미설정 → 휴리스틱 셀렉터 사용")
        return heuristic_selectors(html)

    # HTML을 요약해서 토큰 절약 (처음 8000자만 전송)
    html_sample = html[:8000]
    fields_str = ", ".join(target_fields)

    prompt = f"""다음 HTML에서 아래 필드를 추출하는 CSS 셀렉터를 JSON으로 반환해줘.
필드: {fields_str}

규칙:
- 찾을 수 없으면 해당 키를 빈 문자열로
- 셀렉터는 querySelector()에 바로 사용 가능한 형식으로
- JSON만 반환 (설명 없이)

HTML:
```
{html_sample}
```

JSON 예시:
{{"title": "h1.product-title", "price": "span.price", "image": "img.main-image", "description": "div.description", "rating": "", "stock": ""}}"""

    try:
        import anthropic  # type: ignore
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()
        # JSON 블록 추출
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            selectors = json.loads(m.group())
            logger.info("AI 셀렉터 생성 성공: %s", list(selectors.keys()))
            return selectors
    except Exception as e:
        logger.warning("AI 셀렉터 생성 실패: %s → 휴리스틱 사용", e)

    return heuristic_selectors(html)


# ─── 캐시 관리 ──────────────────────────────────────────

def get_or_create_selectors(url: str, html: str) -> dict:
    """
    도메인별로 셀렉터를 캐시한다.
    같은 사이트를 다시 크롤링할 때 AI 호출을 생략한다.
    """
    domain = urlparse(url).netloc.replace(".", "_")
    cache_file = SELECTOR_CACHE_DIR / f"{domain}.json"

    if cache_file.exists():
        with open(cache_file, encoding="utf-8") as f:
            selectors = json.load(f)
        logger.debug("캐시된 셀렉터 로드: %s", domain)
        return selectors

    selectors = ai_extract_selectors(html)
    with open(cache_file, "w", encoding="utf-8") as f:
        json.dump(selectors, f, ensure_ascii=False, indent=2)
    logger.info("셀렉터 캐시 저장: %s", cache_file)
    return selectors


def apply_selectors(html: str, selectors: dict) -> dict:
    """셀렉터 딕셔너리를 HTML에 적용해 데이터를 추출한다."""
    soup = BeautifulSoup(html, "lxml")
    result = {}
    for field, selector in selectors.items():
        if not selector:
            result[field] = ""
            continue
        try:
            tag = soup.select_one(selector)
            if tag:
                result[field] = tag.get_text(strip=True) or tag.get("src") or tag.get("href") or ""
            else:
                result[field] = ""
        except Exception:
            result[field] = ""
    return result
