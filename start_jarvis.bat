@echo off
setlocal
rem ============================================================
rem  JARVIS X - one-click launcher
rem
rem  Starts, in order:  backend  ->  web app  ->  Hey Jarvis
rem                     listener  ->  desktop agent
rem
rem  Safe to run twice: whatever is already running is kept.
rem  Usage:   start_jarvis.bat          (shows the result)
rem           start_jarvis.bat --auto   (no pause, for Startup)
rem  No admin rights needed. ASCII only (cmd.exe requirement).
rem ============================================================

set "ROOT=%~dp0"
set "PY=%ROOT%backend\.venv\Scripts\python.exe"
set "NODE=%LOCALAPPDATA%\nodejs\node.exe"
set "DATA=%LOCALAPPDATA%\JarvisX"
set "HEALTH=http://127.0.0.1:8000/api/v1/health"
set "WEB=http://127.0.0.1:3000/"
if not exist "%DATA%" mkdir "%DATA%"

if /i "%~1"=="--auto" goto auto
echo.
echo   JARVIS X - starting everything, please wait...
echo.
:auto

rem ---------------- 1/4  backend ----------------
curl -s -o NUL -m 3 "%HEALTH%"
if not errorlevel 1 goto backend_ok
if not exist "%PY%" goto no_venv
pushd "%ROOT%backend"
start "JarvisX backend" /min "%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning
popd
set /a wait=0
:wait_backend
curl -s -o NUL -m 3 "%HEALTH%"
if not errorlevel 1 goto backend_ok
set /a wait+=1
if %wait% geq 30 goto backend_fail
ping -n 3 127.0.0.1 >nul
goto wait_backend
:backend_fail
echo   [1/4] Backend FAILED - open the "JarvisX backend" window for the error.
goto web_start
:backend_ok
echo   [1/4] Backend OK          http://localhost:8000

rem ---------------- 2/4  web app ----------------
:web_start
curl -s -o NUL -m 3 "%WEB%"
if not errorlevel 1 goto web_ok
if not exist "%NODE%" goto no_node
if not exist "%ROOT%frontend\node_modules\next\dist\bin\next" goto no_build
pushd "%ROOT%frontend"
start "JarvisX web" /min "%NODE%" "%ROOT%frontend\node_modules\next\dist\bin\next" start -p 3000
popd
set /a wait=0
:wait_web
curl -s -o NUL -m 3 "%WEB%"
if not errorlevel 1 goto web_ok
set /a wait+=1
if %wait% geq 30 goto web_fail
ping -n 3 127.0.0.1 >nul
goto wait_web
:web_fail
echo   [2/4] Web app FAILED - see the "JarvisX web" window.
goto voice_start
:web_ok
echo   [2/4] Web app OK          http://localhost:3000

rem ---------------- 3/4  Hey Jarvis listener ----------------
:voice_start
if not exist "%ROOT%desktop\voice.py" goto agent_start
start "JarvisX voice" /min "%PY%" "%ROOT%desktop\voice.py" --lang en-US
echo   [3/4] "Hey Jarvis" listener starting - say the wake word to test it.

rem ---------------- 4/4  desktop agent ----------------
:agent_start
if not exist "%ROOT%desktop\agent.py" goto done
start "JarvisX agent" /min "%PY%" "%ROOT%desktop\agent.py" --server http://localhost:8000 --poll 5
echo   [4/4] Desktop agent starting - laptop control is now online.

:done
if /i "%~1"=="--auto" exit /b 0
echo.
echo   Everything is running. Open:  http://localhost:3000
echo   To stop it all:              stop_jarvis.bat
echo.
pause
exit /b 0

:no_venv
echo   [FAIL] Python venv not found:
echo          %PY%
echo          Create it with:  python -m venv backend\.venv
goto fail
:no_node
echo   [FAIL] node.exe not found at:
echo          %NODE%
goto fail
:no_build
echo   [FAIL] The web app is not built yet. Run:  npm.cmd run build
goto fail
:fail
if /i "%~1"=="--auto" exit /b 1
pause
exit /b 1
