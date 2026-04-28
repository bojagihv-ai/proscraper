"""
config.py
─────────
환경 변수(.env 파일 또는 실제 환경 변수)에서 모든 설정을 로드한다.
민감한 값(API 키, 프록시 인증 정보)은 절대 소스코드에 하드코딩하지 않는다.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 프로젝트 루트의 .env 파일을 자동 로드 (없으면 무시)
load_dotenv(dotenv_path=Path(__file__).parent / ".env")


# ─────────────────────────────────────────────
# 프록시 설정
# ─────────────────────────────────────────────
# 쉼표로 구분된 프록시 목록.
# 형식 예시:
#   http://user:pass@1.2.3.4:8080,http://user:pass@5.6.7.8:8080
# 거주형(Residential) / 모바일 프록시를 권장 — 데이터센터 IP보다 탐지율이 낮다.
PROXY_LIST_RAW: str = os.getenv("PROXY_LIST", "")
PROXY_LIST: list[str] = [p.strip() for p in PROXY_LIST_RAW.split(",") if p.strip()]

# 프록시 없이 실행할 때 True로 설정 (개발/테스트용)
USE_PROXY: bool = os.getenv("USE_PROXY", "true").lower() == "true"


# ─────────────────────────────────────────────
# CAPTCHA 해결 서비스 설정
# ─────────────────────────────────────────────
# 2Captcha(https://2captcha.com) 또는 호환 서비스의 API 키
CAPTCHA_API_KEY: str = os.getenv("CAPTCHA_API_KEY", "")
# CAPTCHA 서비스 제공자: "2captcha" | "none"
CAPTCHA_PROVIDER: str = os.getenv("CAPTCHA_PROVIDER", "none")


# ─────────────────────────────────────────────
# 요청 동작 설정
# ─────────────────────────────────────────────
# 요청 간 최소/최대 지연(초) — 사람이 브라우저를 쓰는 것처럼 보이게 한다
DELAY_MIN: float = float(os.getenv("DELAY_MIN", "2.0"))
DELAY_MAX: float = float(os.getenv("DELAY_MAX", "8.0"))

# 실패 시 최대 재시도 횟수
MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "3"))

# HTTP 요청 타임아웃(초)
REQUEST_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT", "30"))

# 한 프록시가 이 횟수 이상 연속 실패하면 풀에서 제거
PROXY_FAIL_THRESHOLD: int = int(os.getenv("PROXY_FAIL_THRESHOLD", "3"))


# ─────────────────────────────────────────────
# 출력 설정
# ─────────────────────────────────────────────
OUTPUT_DIR: Path = Path(os.getenv("OUTPUT_DIR", "output"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# "csv" 또는 "json"
OUTPUT_FORMAT: str = os.getenv("OUTPUT_FORMAT", "json")

# 세션 쿠키를 파일로 저장할 디렉터리
SESSION_DIR: Path = Path(os.getenv("SESSION_DIR", "sessions"))
SESSION_DIR.mkdir(parents=True, exist_ok=True)


# ─────────────────────────────────────────────
# cloudscraper 설정
# ─────────────────────────────────────────────
# JavaScript 챌린지 해석기: "js2py" | "nodejs" | "native"
# js2py는 별도 Node.js 설치 없이 순수 Python으로 동작하므로 기본값으로 적합하다.
CLOUDSCRAPER_INTERPRETER: str = os.getenv("CLOUDSCRAPER_INTERPRETER", "js2py")

# Cloudflare가 요구하는 챌린지 대기 시간(초) — 너무 짧으면 실패한다
CLOUDSCRAPER_DELAY: int = int(os.getenv("CLOUDSCRAPER_DELAY", "5"))
