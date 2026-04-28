"""
browser_profile.py  —  12번: 브라우저 프로파일 영속화
────────────────────────────────────────────────────────
매번 새 브라우저 컨텍스트를 생성하면:
  - 쿠키가 없어서 신규 방문자처럼 보임
  - localStorage / IndexedDB / 캐시 없음
  - 브라우저 방문 이력 없음
  → 봇 탐지 시스템이 "처음 본 브라우저"로 즉시 의심

실제 사용자는 수십~수백 개의 쿠키와 방문 기록을 가지고 있다.
이 모듈은 Playwright 컨텍스트를 디스크에 저장하고 재사용한다.
또한 프로파일을 미리 워밍업해 "나이 든" 브라우저처럼 보이게 한다.
"""

import asyncio
import json
import logging
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

PROFILE_DIR = Path("browser_profiles")
PROFILE_DIR.mkdir(exist_ok=True)


class BrowserProfile:
    """
    단일 브라우저 프로파일 관리.
    profile_name별로 디스크에 저장된 상태를 유지한다.
    """

    def __init__(self, profile_name: str = "default") -> None:
        self.name = profile_name
        self.path = PROFILE_DIR / profile_name
        self.path.mkdir(exist_ok=True)
        self._meta_path = self.path / "profile_meta.json"
        self._meta = self._load_meta()

    # ─── 퍼블릭 API ─────────────────────────────────────

    async def get_context(self, browser, extra_options: dict = None):
        """
        저장된 상태(쿠키, localStorage 등)가 있으면 복원된 컨텍스트를,
        없으면 새 컨텍스트를 반환한다.
        """
        storage_state = self._storage_state_path()
        options = self._base_context_options()
        if extra_options:
            options.update(extra_options)

        if storage_state.exists():
            options["storage_state"] = str(storage_state)
            logger.debug("프로파일 복원: %s (생성일: %s)", self.name, self._meta.get("created"))
        else:
            logger.debug("새 프로파일 생성: %s", self.name)

        context = await browser.new_context(**options)
        return context

    async def save(self, context) -> None:
        """현재 컨텍스트 상태(쿠키, localStorage)를 디스크에 저장한다."""
        storage_state_path = self._storage_state_path()
        await context.storage_state(path=str(storage_state_path))
        self._meta["last_saved"] = datetime.now().isoformat()
        self._meta["save_count"] = self._meta.get("save_count", 0) + 1
        self._save_meta()
        logger.debug("프로파일 저장: %s", self.name)

    async def add_cookies(self, context, cookies: list[dict]) -> None:
        """쿠키를 컨텍스트에 추가하고 즉시 저장한다."""
        await context.add_cookies(cookies)
        await self.save(context)

    def age_days(self) -> float:
        """프로파일 생성 후 경과 일수."""
        created = self._meta.get("created")
        if not created:
            return 0.0
        delta = datetime.now() - datetime.fromisoformat(created)
        return delta.total_seconds() / 86400

    def is_warmed_up(self) -> bool:
        return self._meta.get("warmed_up", False)

    def mark_warmed_up(self) -> None:
        self._meta["warmed_up"] = True
        self._save_meta()

    def delete(self) -> None:
        """프로파일 전체 삭제."""
        shutil.rmtree(self.path, ignore_errors=True)
        logger.info("프로파일 삭제: %s", self.name)

    def info(self) -> dict:
        return {
            "name": self.name,
            "age_days": round(self.age_days(), 1),
            "warmed_up": self.is_warmed_up(),
            "save_count": self._meta.get("save_count", 0),
            "last_saved": self._meta.get("last_saved", "없음"),
        }

    # ─── 내부 유틸 ──────────────────────────────────────

    def _storage_state_path(self) -> Path:
        return self.path / "storage_state.json"

    def _base_context_options(self) -> dict:
        """실제 사용자 브라우저와 동일한 컨텍스트 옵션."""
        resolutions = [
            (1920, 1080), (1366, 768), (1536, 864), (2560, 1440), (1440, 900)
        ]
        w, h = random.choice(resolutions)
        return {
            "viewport": {"width": w, "height": h},
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "locale": "ko-KR",
            "timezone_id": "Asia/Seoul",
            "permissions": ["geolocation", "notifications"],
            "geolocation": {
                "latitude":  37.5665 + random.uniform(-0.05, 0.05),
                "longitude": 126.9780 + random.uniform(-0.05, 0.05),
            },
            "color_scheme": "light",
            "device_scale_factor": random.choice([1, 1, 2]),  # 대부분 1배율
            "has_touch": False,
            "is_mobile": False,
            "java_script_enabled": True,
            "accept_downloads": False,
            "extra_http_headers": {
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        }

    def _load_meta(self) -> dict:
        if self._meta_path.exists():
            try:
                return json.loads(self._meta_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        meta = {"created": datetime.now().isoformat(), "warmed_up": False}
        self._save_meta(meta)
        return meta

    def _save_meta(self, meta: dict = None) -> None:
        m = meta or self._meta
        self._meta_path.write_text(
            json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8"
        )


class ProfilePool:
    """
    여러 브라우저 프로파일을 관리하는 풀.
    프로파일을 순환해 사용하고, 워밍업이 안 된 프로파일은 우선 제외한다.
    """

    def __init__(self, pool_size: int = 5) -> None:
        self._profiles = [
            BrowserProfile(f"profile_{i:03d}") for i in range(pool_size)
        ]
        self._index = 0

    def next_profile(self, prefer_warmed: bool = True) -> BrowserProfile:
        """다음 프로파일을 반환한다. 워밍업된 것을 우선 선택한다."""
        if prefer_warmed:
            warmed = [p for p in self._profiles if p.is_warmed_up()]
            if warmed:
                return random.choice(warmed)
        # 워밍업된 게 없으면 순차 반환
        profile = self._profiles[self._index % len(self._profiles)]
        self._index += 1
        return profile

    def all_info(self) -> list[dict]:
        return [p.info() for p in self._profiles]

    async def warmup_all(self, warmup_fn) -> None:
        """모든 프로파일에 대해 워밍업 함수를 실행한다."""
        for profile in self._profiles:
            if not profile.is_warmed_up():
                logger.info("프로파일 워밍업: %s", profile.name)
                await warmup_fn(profile)
                profile.mark_warmed_up()
