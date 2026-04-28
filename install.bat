@echo off
echo ================================================
echo  ProScraper - 전체 패키지 설치
echo ================================================

echo [1/4] 핵심 패키지 설치 중...
pip install requests "httpx[http2]" beautifulsoup4 fake_useragent ^
            cloudscraper python-dotenv lxml customtkinter

echo [2/4] 고급 기능 패키지 설치 중...
pip install tls-client twocaptcha-python bloom-filter2 ^
            playwright anthropic aiohttp

echo [3/4] 분산/DB 패키지 설치 중...
pip install celery redis psycopg2-binary pymongo

echo [4/4] 우회 엔진 패키지 설치 중 (11~24번)...
pip install stem
pip install SpeechRecognition pydub
pip install openai-whisper
pip install playwright-stealth

echo.
echo Playwright 브라우저 설치 중...
python -m playwright install chromium

echo.
echo ================================================
echo  설치 완료!
echo  실행: 바탕화면 ProScraper 바로가기 더블클릭
echo  또는: python gui.py
echo.
echo  선택적 설치 (Whisper GPU 가속):
echo    pip install torch torchvision torchaudio
echo ================================================
pause
