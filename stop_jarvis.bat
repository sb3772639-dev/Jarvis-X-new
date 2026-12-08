@echo off
setlocal
rem ============================================================
rem  JARVIS X - stop everything start_jarvis.bat started:
rem  Hey Jarvis listener, desktop agent, web app, backend.
rem  ASCII only (cmd.exe requirement).
rem ============================================================

echo Stopping JARVIS X...

rem --- voice listener + desktop agent (matched by command line) ---
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*desktop\voice.py*' -or $_.CommandLine -like '*desktop\agent.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

rem --- backend (8000) and web app (3000) by listening port ---
powershell -NoProfile -Command "foreach ($p in 8000,3000) { Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }"

rem --- clear single-instance locks so a restart is clean ---
del "%LOCALAPPDATA%\JarvisX\voice.lock" 2>nul
del "%LOCALAPPDATA%\JarvisX\agent.lock" 2>nul

echo Done. Start again with start_jarvis.bat
