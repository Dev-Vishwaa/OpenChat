@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B android\connect.py --disconnect
) else (
    python -B android\connect.py --disconnect
)
if errorlevel 1 pause
endlocal
