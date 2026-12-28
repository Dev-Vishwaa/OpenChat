@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "TEMP=%CD%"
set "TMP=%CD%"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B android\connect.py
) else (
    python -B android\connect.py
)
if errorlevel 1 (
    pause
    exit /b 1
)
endlocal
