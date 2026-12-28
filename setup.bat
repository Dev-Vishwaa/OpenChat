@echo off
cd /d "%~dp0"
python -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt || exit /b 1
.venv\Scripts\python.exe -m playwright install chromium || exit /b 1
echo Start OpenChat with start.bat.
