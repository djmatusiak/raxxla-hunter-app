@echo off
REM Start Raxxla Hunter. `run.bat --standby` lands on the launch page instead
REM of booting straight into the app -- the same page Stop drops you on, with
REM a Start button.
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo python not found. Install Python 3.11+ from https://www.python.org/downloads/ and re-run.
    exit /b 1
)

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

"%PY%" check_deps.py
if errorlevel 1 exit /b 1

if "%~1"=="--standby" (
    "%PY%" standby.py
) else (
    "%PY%" app.py
)
