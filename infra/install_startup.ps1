# =====================================================================
# Jarvis X - Auto-Start Installer
# Ek dafa chalao: Windows login par Jarvis apne aap start ho jayega
# (Ollama + backend + frontend + greeting + voice listener + browser).
# Uninstall:  powershell -ExecutionPolicy Bypass -File infra\uninstall_startup.ps1
# =====================================================================
$ErrorActionPreference = "Stop"

$Root   = Split-Path -Parent $PSScriptRoot
$Boot   = Join-Path $PSScriptRoot "start_jarvis.ps1"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$Desktop   = [Environment]::GetFolderPath("Desktop")

$ws = New-Object -ComObject WScript.Shell

# 1) Login par apne aap chalne wala shortcut (Startup folder)
$lnk = $ws.CreateShortcut((Join-Path $StartMenu "Jarvis X.lnk"))
$lnk.TargetPath = "powershell.exe"
$lnk.Arguments  = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $Boot + '"'
$lnk.WorkingDirectory = $Root
$lnk.WindowStyle = 7          # hidden
$lnk.Description = "Jarvis X - auto start on Windows login"
$lnk.Save()
Write-Host "OK: Startup shortcut bana - ab har login par Jarvis khud start hoga."

# 2) Desktop shortcut (manual one-click start)
$desk = $ws.CreateShortcut((Join-Path $Desktop "Jarvis X.lnk"))
$desk.TargetPath = "powershell.exe"
$desk.Arguments  = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $Boot + '"'
$desk.WorkingDirectory = $Root
$desk.WindowStyle = 7
$desk.Description = "Jarvis X - start the whole system"
$desk.IconLocation = "%SystemRoot%\System32\SHELL32.dll,13"
$desk.Save()
Write-Host "OK: Desktop shortcut 'Jarvis X' bana - double-click se poora system start."

Write-Host ""
Write-Host "Ab se: laptop kholo -> Jarvis khud ON -> awaz mein greeting -> dashboard khula."
Write-Host "Test karne ke liye: Desktop par 'Jarvis X' double-click karein."
