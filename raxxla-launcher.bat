@echo off
setlocal enabledelayedexpansion
REM Desktop-shortcut entry point: start the server if it isn't already up,
REM then open a browser tab to it. run.bat does the actual start; this just
REM adds the "is it already running / open the browser" logic a desktop
REM shortcut needs, without duplicating server startup itself.
REM
REM Requires curl.exe, which ships built-in on Windows 10 (1803+) and 11.
cd /d "%~dp0"

set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

for /f "tokens=1,2" %%A in ('"%PY%" -c "from config import CFG; print(CFG.host, CFG.port)"') do (
    set "HOST=%%A"
    set "PORT=%%B"
)
set "URL=http://!HOST!:!PORT!/"

curl -s -o NUL --max-time 1 "!URL!"
if errorlevel 1 (
    if not exist "cache" mkdir "cache"
    start "" /min cmd /c ""%~dp0run.bat" >> "%~dp0cache\raxxla-hunter.log" 2>&1"
    set "TRIES=0"
    :waitloop
    timeout /t 1 /nobreak >NUL
    curl -s -o NUL --max-time 1 "!URL!"
    if errorlevel 1 (
        set /a TRIES+=1
        if !TRIES! LSS 30 goto waitloop
    )
)

start "" "!URL!"
