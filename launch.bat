@echo off
title ProScraper
cd /d "%~dp0"

:: customtkinter 설치 여부 확인 후 없으면 설치
python -c "import customtkinter" 2>nul || (
    echo customtkinter 설치 중...
    pip install customtkinter -q
)

:: GUI 실행
python gui.py
