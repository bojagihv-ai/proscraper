"""
audio_captcha.py  —  23번: 오디오 CAPTCHA 자동 해결
──────────────────────────────────────────────────────
시각적 reCAPTCHA가 너무 어려울 때 오디오 버전으로 전환해 해결한다.

해결 흐름:
  1. reCAPTCHA 프레임에서 "오디오" 버튼 클릭
  2. 오디오 파일 URL 추출 후 다운로드
  3. STT(Speech-to-Text)로 텍스트 변환:
     - 1순위: OpenAI Whisper (정확도 최고, 오프라인 가능)
     - 2순위: Google SpeechRecognition (무료, 인터넷 필요)
     - 3순위: 2Captcha 오디오 CAPTCHA API
  4. 변환된 텍스트를 입력창에 입력 후 제출

pip install openai-whisper SpeechRecognition pydub requests
ffmpeg 설치 필요 (오디오 변환): https://ffmpeg.org/
"""

import asyncio
import io
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class AudioCaptchaSolver:
    """
    reCAPTCHA v2 오디오 챌린지를 자동으로 해결한다.
    Playwright 페이지 전용.
    """

    def __init__(
        self,
        stt_engine: str = "whisper",      # "whisper" | "google" | "2captcha"
        whisper_model: str = "base",       # tiny / base / small / medium / large
        api_key_2captcha: str = "",
        lang: str = "en",
    ) -> None:
        self._engine = stt_engine
        self._whisper_model = whisper_model
        self._api_key = api_key_2captcha
        self._lang = lang
        self._whisper = None  # Lazy 로드

    # ─── 메인 API ────────────────────────────────────────

    async def solve_recaptcha_audio(self, page) -> bool:
        """
        현재 페이지의 reCAPTCHA를 오디오 방식으로 해결한다.
        반환값: 성공 여부
        """
        try:
            # 1단계: reCAPTCHA iframe 진입
            rc_frame = await self._get_recaptcha_frame(page)
            if not rc_frame:
                logger.warning("reCAPTCHA 프레임을 찾을 수 없음")
                return False

            # 2단계: 오디오 버튼 클릭
            audio_btn = await rc_frame.query_selector("#recaptcha-audio-button")
            if not audio_btn:
                # 체크박스 먼저 클릭
                cb = await rc_frame.query_selector("#recaptcha-anchor")
                if cb:
                    await cb.click()
                    await asyncio.sleep(1.5)
                    audio_btn = await rc_frame.query_selector("#recaptcha-audio-button")

            if not audio_btn:
                logger.warning("오디오 버튼 없음")
                return False

            await audio_btn.click()
            await asyncio.sleep(2.0)

            # 3단계: 오디오 챌린지 iframe 진입
            audio_frame = await self._get_audio_challenge_frame(page)
            if not audio_frame:
                return False

            # 4단계: 오디오 파일 URL 추출
            audio_url = await self._extract_audio_url(audio_frame)
            if not audio_url:
                logger.warning("오디오 URL 추출 실패")
                return False

            logger.info("오디오 파일 URL 획득: %s…", audio_url[:60])

            # 5단계: 오디오 다운로드 + STT 변환
            text = await self._transcribe_audio(audio_url)
            if not text:
                logger.warning("STT 변환 실패")
                return False

            logger.info("STT 변환 결과: '%s'", text)

            # 6단계: 변환된 텍스트 입력
            response_field = await audio_frame.query_selector("#audio-response")
            if response_field:
                await response_field.fill(text.lower().strip())
                await asyncio.sleep(0.5)

            # 7단계: 확인 버튼 클릭
            verify_btn = await audio_frame.query_selector("#recaptcha-verify-button")
            if verify_btn:
                await verify_btn.click()
                await asyncio.sleep(2.0)
                logger.info("오디오 CAPTCHA 제출 완료")
                return True

        except Exception as e:
            logger.error("오디오 CAPTCHA 해결 실패: %s", e)
        return False

    # ─── STT 변환 ────────────────────────────────────────

    async def _transcribe_audio(self, audio_url: str) -> Optional[str]:
        """오디오 URL에서 텍스트를 추출한다."""
        # 오디오 파일 다운로드
        audio_bytes = await self._download_audio(audio_url)
        if not audio_bytes:
            return None

        if self._engine == "whisper":
            return await asyncio.get_event_loop().run_in_executor(
                None, self._whisper_transcribe, audio_bytes
            )
        elif self._engine == "google":
            return await asyncio.get_event_loop().run_in_executor(
                None, self._google_transcribe, audio_bytes
            )
        elif self._engine == "2captcha" and self._api_key:
            return await self._2captcha_transcribe(audio_bytes)

        return None

    def _whisper_transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """
        OpenAI Whisper로 오디오를 텍스트로 변환한다.
        오프라인 동작, 높은 정확도, reCAPTCHA 특화 오디오에도 효과적.
        """
        try:
            import whisper  # type: ignore

            if self._whisper is None:
                logger.info("Whisper 모델 로드 중: %s", self._whisper_model)
                self._whisper = whisper.load_model(self._whisper_model)

            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                f.write(audio_bytes)
                tmp_path = f.name

            try:
                result = self._whisper.transcribe(
                    tmp_path,
                    language=self._lang,
                    # reCAPTCHA 오디오는 숫자/단어를 읽어주므로 이에 맞게 설정
                    initial_prompt="The following is a series of words or numbers:",
                )
                return result.get("text", "").strip()
            finally:
                os.unlink(tmp_path)

        except ImportError:
            logger.warning("whisper 미설치: pip install openai-whisper")
            return None
        except Exception as e:
            logger.error("Whisper 변환 실패: %s", e)
            return None

    def _google_transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """Google SpeechRecognition으로 오디오를 변환한다."""
        try:
            import speech_recognition as sr  # type: ignore
            import pydub  # type: ignore

            # MP3 → WAV 변환 (SpeechRecognition은 WAV 사용)
            audio_seg = pydub.AudioSegment.from_mp3(io.BytesIO(audio_bytes))
            wav_io = io.BytesIO()
            audio_seg.export(wav_io, format="wav")
            wav_io.seek(0)

            recognizer = sr.Recognizer()
            with sr.AudioFile(wav_io) as source:
                audio_data = recognizer.record(source)

            text = recognizer.recognize_google(audio_data, language=self._lang)
            return text

        except ImportError:
            logger.warning("SpeechRecognition/pydub 미설치")
            return None
        except Exception as e:
            logger.error("Google STT 실패: %s", e)
            return None

    async def _2captcha_transcribe(self, audio_bytes: bytes) -> Optional[str]:
        """2Captcha 오디오 CAPTCHA API로 변환한다."""
        try:
            import base64, aiohttp  # type: ignore
            b64 = base64.b64encode(audio_bytes).decode()

            async with aiohttp.ClientSession() as session:
                # 제출
                data = {
                    "key": self._api_key,
                    "method": "audio",
                    "body": b64,
                    "lang": self._lang,
                    "json": 1,
                }
                async with session.post("https://2captcha.com/in.php", data=data) as resp:
                    result = await resp.json()
                    task_id = result.get("request")
                    if not task_id:
                        return None

                # 폴링
                for _ in range(20):
                    await asyncio.sleep(5)
                    async with session.get(
                        f"https://2captcha.com/res.php?key={self._api_key}"
                        f"&action=get&id={task_id}&json=1"
                    ) as resp:
                        data = await resp.json()
                        if data.get("status") == 1:
                            return data["request"]

        except Exception as e:
            logger.error("2Captcha 오디오 실패: %s", e)
        return None

    # ─── 헬퍼 ────────────────────────────────────────────

    async def _get_recaptcha_frame(self, page):
        for frame in page.frames:
            if "recaptcha" in frame.url and "anchor" in frame.url:
                return frame
        return None

    async def _get_audio_challenge_frame(self, page):
        for frame in page.frames:
            if "recaptcha" in frame.url and "bframe" in frame.url:
                return frame
        return None

    async def _extract_audio_url(self, frame) -> Optional[str]:
        try:
            el = await frame.query_selector("a.rc-audiochallenge-tdownload-link")
            if el:
                return await el.get_attribute("href")
            # 대안: audio 태그에서 src 추출
            audio_el = await frame.query_selector("audio source")
            if audio_el:
                return await audio_el.get_attribute("src")
        except Exception:
            pass
        return None

    async def _download_audio(self, url: str) -> Optional[bytes]:
        try:
            import httpx  # type: ignore
            async with httpx.AsyncClient(follow_redirects=True) as client:
                resp = await client.get(url, timeout=15)
                return resp.content
        except Exception as e:
            logger.error("오디오 다운로드 실패: %s", e)
            return None
