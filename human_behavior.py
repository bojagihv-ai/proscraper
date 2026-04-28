"""
human_behavior.py  —  11번: 인간형 마우스/스크롤/타이핑 시뮬레이션
──────────────────────────────────────────────────────────────────────
DataDome, PerimeterX, Akamai는 다음 패턴으로 봇을 탐지한다:
  - 마우스가 직선으로 이동하거나 순간이동
  - 클릭 전 마우스 이동 없음
  - 스크롤이 균일한 속도로 진행
  - 타이핑 속도가 일정하거나 너무 빠름
  - 페이지 로드 직후 즉시 클릭

이 모듈은 Playwright 페이지에서 위 모든 행동을 인간처럼 흉내낸다.
Bezier 곡선으로 자연스러운 마우스 궤적을 생성하고,
Gaussian 분포로 타이핑 속도에 개인별 편차를 준다.
"""

import asyncio
import math
import random
import time
from dataclasses import dataclass
from typing import Optional, Tuple


# ─── 수학 유틸 ──────────────────────────────────────────

def _bezier(t: float, p0, p1, p2, p3) -> Tuple[float, float]:
    """
    3차 Bezier 곡선의 t(0~1) 시점 좌표를 반환한다.
    마우스가 직선 대신 자연스러운 곡선을 그리도록 한다.
    """
    u = 1 - t
    x = u**3*p0[0] + 3*u**2*t*p1[0] + 3*u*t**2*p2[0] + t**3*p3[0]
    y = u**3*p0[1] + 3*u**2*t*p1[1] + 3*u*t**2*p2[1] + t**3*p3[1]
    return x, y


def _gaussian_delay(mean: float, std: float, lo: float, hi: float) -> float:
    """정규분포 기반 지연 시간 생성. 인간 반응 속도의 개인차를 모방한다."""
    return max(lo, min(hi, random.gauss(mean, std)))


def _generate_mouse_path(
    start: Tuple[float, float],
    end: Tuple[float, float],
    steps: int = 25,
    wobble: float = 0.3,
) -> list[Tuple[float, float]]:
    """
    시작점 → 끝점 사이의 자연스러운 마우스 경로를 생성한다.
    두 개의 제어점을 랜덤하게 배치해 Bezier 곡선을 만든다.
    wobble: 경로의 불규칙성 강도 (0=직선, 1=매우 불규칙)
    """
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)

    # 제어점: 시작-끝 사이 어딘가에 랜덤하게 배치
    cp1 = (
        start[0] + dx * random.uniform(0.2, 0.4) + random.gauss(0, dist * wobble * 0.1),
        start[1] + dy * random.uniform(0.2, 0.4) + random.gauss(0, dist * wobble * 0.1),
    )
    cp2 = (
        start[0] + dx * random.uniform(0.6, 0.8) + random.gauss(0, dist * wobble * 0.1),
        start[1] + dy * random.uniform(0.6, 0.8) + random.gauss(0, dist * wobble * 0.1),
    )

    path = []
    for i in range(steps + 1):
        t = i / steps
        # 속도 변화: 처음과 끝은 느리고 중간은 빠름 (ease-in-out)
        t_eased = t * t * (3 - 2 * t)
        x, y = _bezier(t_eased, start, cp1, cp2, end)
        # 미세한 손 떨림 추가
        x += random.gauss(0, 0.5)
        y += random.gauss(0, 0.5)
        path.append((x, y))

    return path


# ─── Playwright 행동 클래스 ─────────────────────────────

class HumanBehavior:
    """
    Playwright 페이지에 인간다운 행동을 수행한다.
    모든 메서드는 async — Playwright async API 전용.
    """

    def __init__(
        self,
        typing_speed_wpm: int = 60,   # 분당 단어 수 (평균 성인 65 WPM)
        typo_rate: float = 0.04,       # 오타 발생 확률 4%
        scroll_speed: str = "medium",  # slow / medium / fast
    ) -> None:
        # 타이핑 속도 → 글자당 평균 ms
        self._char_delay_mean = 60000 / (typing_speed_wpm * 5)  # 5 chars/word 가정
        self._char_delay_std  = self._char_delay_mean * 0.4
        self._typo_rate = typo_rate
        self._scroll_speeds = {
            "slow":   (80,  200),
            "medium": (40,  100),
            "fast":   (15,  50),
        }
        self._scroll_range = self._scroll_speeds.get(scroll_speed, (40, 100))

    # ─── 마우스 이동 ────────────────────────────────────

    async def move_to(self, page, x: float, y: float, click: bool = False) -> None:
        """
        현재 위치에서 (x, y)까지 자연스럽게 이동한다.
        거리에 비례해 steps를 늘려 먼 거리도 자연스럽게 보인다.
        """
        # 현재 마우스 위치 추정 (Playwright는 직접 조회 불가 → 화면 중앙 가정)
        current = getattr(page, '_mouse_pos', (
            random.randint(200, 800), random.randint(200, 600)
        ))

        dist = math.hypot(x - current[0], y - current[1])
        steps = max(10, int(dist / 8))  # 픽셀당 약 8px 간격으로 이동

        path = _generate_mouse_path(current, (x, y), steps=steps)

        for px, py in path:
            await page.mouse.move(px, py)
            # 이동 중 미세 지연 (이동 속도 변화)
            await asyncio.sleep(random.uniform(0.003, 0.012))

        # 목적지 도달 후 잠깐 정지 (사람이 조준하는 시간)
        await asyncio.sleep(_gaussian_delay(0.08, 0.04, 0.02, 0.3))

        page._mouse_pos = (x, y)

        if click:
            await self.click(page, x, y)

    async def click(self, page, x: float, y: float) -> None:
        """
        클릭 전 미세한 위치 흔들림과 자연스러운 클릭 지속 시간을 추가한다.
        버튼을 누르는 시간이 항상 동일하면 봇으로 탐지된다.
        """
        # 실제 클릭 위치 ±2px 범위에서 약간 빗나감
        actual_x = x + random.gauss(0, 1.5)
        actual_y = y + random.gauss(0, 1.5)

        await page.mouse.move(actual_x, actual_y)
        await page.mouse.down()
        # 클릭 지속 시간: 80~200ms (사람마다 다름)
        await asyncio.sleep(_gaussian_delay(0.12, 0.04, 0.08, 0.25))
        await page.mouse.up()

    async def click_element(self, page, selector: str) -> bool:
        """
        셀렉터로 요소를 찾아 마우스를 이동한 후 클릭한다.
        요소가 없으면 False 반환.
        """
        el = await page.query_selector(selector)
        if not el:
            return False
        box = await el.bounding_box()
        if not box:
            return False
        # 요소 중앙 ± 약간의 오차
        x = box['x'] + box['width']  * random.uniform(0.3, 0.7)
        y = box['y'] + box['height'] * random.uniform(0.3, 0.7)
        await self.move_to(page, x, y, click=True)
        return True

    # ─── 스크롤 ─────────────────────────────────────────

    async def scroll(
        self,
        page,
        direction: str = "down",
        amount: Optional[int] = None,
        natural: bool = True,
    ) -> None:
        """
        자연스러운 스크롤을 시뮬레이션한다.
        실제 사람은 균일하게 스크롤하지 않고 속도가 변한다.

        natural=True: 작은 스크롤 여러 번 (관성 스크롤 모방)
        natural=False: 한 번에 큰 스크롤
        """
        if amount is None:
            amount = random.randint(300, 800)

        sign = 1 if direction == "down" else -1

        if natural:
            # 관성 스크롤: 처음에 빠르고 점점 느려짐
            chunks = random.randint(4, 10)
            base = amount / chunks
            for i in range(chunks):
                # 관성 감속 곡선
                factor = 1.0 - (i / chunks) * 0.6
                chunk_px = int(base * factor * random.uniform(0.7, 1.3))
                await page.mouse.wheel(0, sign * chunk_px)
                delay = self._scroll_range[0] + (self._scroll_range[1] - self._scroll_range[0]) * (i / chunks)
                await asyncio.sleep(delay / 1000)
        else:
            await page.mouse.wheel(0, sign * amount)
            await asyncio.sleep(random.uniform(0.1, 0.3))

    async def scroll_to_element(self, page, selector: str) -> None:
        """요소가 보일 때까지 자연스럽게 스크롤한다."""
        for _ in range(10):
            el = await page.query_selector(selector)
            if not el:
                break
            box = await el.bounding_box()
            if box:
                viewport = page.viewport_size or {'height': 900}
                if 0 < box['y'] < viewport['height'] * 0.8:
                    break
            await self.scroll(page, "down", random.randint(200, 500))

    async def random_scroll_session(
        self,
        page,
        duration: float = 3.0,
        read_pauses: bool = True,
    ) -> None:
        """
        사람이 페이지를 읽는 것처럼 자연스럽게 스크롤한다.
        read_pauses=True: 중간에 읽는 척 멈춤 추가.
        """
        end_time = asyncio.get_event_loop().time() + duration
        total_scrolled = 0
        max_scroll = 3000

        while asyncio.get_event_loop().time() < end_time and total_scrolled < max_scroll:
            # 읽기 정지: 15% 확률로 1~3초 멈춤
            if read_pauses and random.random() < 0.15:
                await asyncio.sleep(random.uniform(1.0, 3.0))

            # 간헐적 위로 스크롤 (뭔가 다시 읽는 행동)
            if random.random() < 0.1 and total_scrolled > 200:
                scroll_up = random.randint(50, 200)
                await self.scroll(page, "up", scroll_up)
                total_scrolled -= scroll_up
            else:
                scroll_down = random.randint(100, 400)
                await self.scroll(page, "down", scroll_down)
                total_scrolled += scroll_down

            await asyncio.sleep(random.uniform(0.1, 0.5))

    # ─── 타이핑 ─────────────────────────────────────────

    async def type_text(
        self,
        page,
        selector: str,
        text: str,
        clear_first: bool = True,
    ) -> None:
        """
        인간처럼 텍스트를 타이핑한다:
        - 글자마다 랜덤한 지연
        - 확률적으로 오타 발생 후 Backspace로 수정
        - 단어 사이에 약간 긴 지연 (공백 후 다음 단어 생각하는 시간)
        """
        el = await page.query_selector(selector)
        if not el:
            return

        box = await el.bounding_box()
        if box:
            x = box['x'] + box['width'] / 2
            y = box['y'] + box['height'] / 2
            await self.move_to(page, x, y, click=True)

        if clear_first:
            await page.keyboard.press("Control+a")
            await asyncio.sleep(0.05)
            await page.keyboard.press("Delete")
            await asyncio.sleep(random.uniform(0.05, 0.15))

        for char in text:
            # 오타 시뮬레이션: 인근 키를 잘못 누름
            if random.random() < self._typo_rate:
                wrong = _nearby_key(char)
                if wrong:
                    await page.keyboard.type(wrong)
                    await asyncio.sleep(_gaussian_delay(
                        self._char_delay_mean * 1.5,
                        self._char_delay_std, 50, 400
                    ) / 1000)
                    await page.keyboard.press("Backspace")
                    await asyncio.sleep(_gaussian_delay(80, 30, 40, 200) / 1000)

            await page.keyboard.type(char)

            # 글자별 지연
            delay = _gaussian_delay(
                self._char_delay_mean,
                self._char_delay_std,
                30,   # 최소 30ms
                500,  # 최대 500ms
            )
            # 공백 다음엔 약간 더 대기 (다음 단어 생각하는 시간)
            if char == " ":
                delay *= random.uniform(1.2, 2.0)
            await asyncio.sleep(delay / 1000)

    # ─── 페이지 진입 행동 ────────────────────────────────

    async def natural_page_entry(self, page) -> None:
        """
        페이지 로드 직후 인간다운 초기 행동 시퀀스.
        봇은 로드 즉시 액션을 취하지만 사람은 먼저 화면을 본다.
        """
        # 1. 페이지 로드 후 읽기 시간 (1.5~4초)
        await asyncio.sleep(_gaussian_delay(2.5, 0.8, 1.5, 4.0))

        # 2. 마우스를 화면 중간으로 이동 (페이지를 보는 척)
        vp = page.viewport_size or {'width': 1920, 'height': 1080}
        await self.move_to(
            page,
            vp['width']  * random.uniform(0.3, 0.7),
            vp['height'] * random.uniform(0.2, 0.5),
        )

        # 3. 약간 스크롤해서 페이지 내용 확인
        await self.scroll(page, "down", random.randint(100, 300))
        await asyncio.sleep(random.uniform(0.5, 1.5))

        # 4. 위로 돌아오기 (상단 확인)
        if random.random() < 0.4:
            await self.scroll(page, "up", random.randint(50, 150))
            await asyncio.sleep(random.uniform(0.3, 0.8))


# ─── 키보드 근접 키 맵 ──────────────────────────────────

_KEYBOARD_NEIGHBORS: dict[str, list[str]] = {
    'q': ['w', 'a'], 'w': ['q', 'e', 's'], 'e': ['w', 'r', 'd'],
    'r': ['e', 't', 'f'], 't': ['r', 'y', 'g'], 'y': ['t', 'u', 'h'],
    'u': ['y', 'i', 'j'], 'i': ['u', 'o', 'k'], 'o': ['i', 'p', 'l'],
    'p': ['o', 'l'],
    'a': ['q', 's', 'z'], 's': ['a', 'd', 'w', 'x'], 'd': ['s', 'f', 'e', 'c'],
    'f': ['d', 'g', 'r', 'v'], 'g': ['f', 'h', 't', 'b'], 'h': ['g', 'j', 'y'],
    'j': ['h', 'k', 'u', 'n'], 'k': ['j', 'l', 'i', 'm'], 'l': ['k', 'o'],
    'z': ['a', 'x'], 'x': ['z', 's', 'c'], 'c': ['x', 'd', 'v'],
    'v': ['c', 'f', 'b'], 'b': ['v', 'g', 'n'], 'n': ['b', 'h', 'm'],
    'm': ['n', 'j', 'k'],
    ' ': [' '],
}


def _nearby_key(char: str) -> Optional[str]:
    """해당 키 근처의 키를 반환한다 (오타 시뮬레이션용)."""
    c = char.lower()
    neighbors = _KEYBOARD_NEIGHBORS.get(c, [])
    if not neighbors:
        return None
    result = random.choice(neighbors)
    return result.upper() if char.isupper() else result
