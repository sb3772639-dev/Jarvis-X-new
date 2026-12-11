# Jarvis X - Auto-Start remove karein (Startup + Desktop shortcuts)
$ErrorActionPreference = "SilentlyContinue"
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
$Desktop   = [Environment]::GetFolderPath("Desktop")

Remove-Item (Join-Path $StartMenu "Jarvis X.lnk") -Force
Remove-Item (Join-Path $Desktop "Jarvis X.lnk") -Force

Write-Host "OK: Jarvis auto-start remove ho gaya. Manual start: infra\start_jarvis.ps1"
