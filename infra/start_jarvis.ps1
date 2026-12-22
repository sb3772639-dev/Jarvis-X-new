# =====================================================================
# Jarvis X - Boot Script (laptop kholo aur sab pehle se ON)
# Kya karta hai (idempotent - dobara chalane par sab safe hai):
#   1. Ollama start (agar band hai)
#   2. Backend (FastAPI :8000) start
#   3. Frontend (Next.js :3000) start
#   4. Health ka wait - jab tak sab ready na ho
#   5. Awaz mein greeting ("Assalam o Alaikum Sir! Jarvis online...")
#   6. "Hey Jarvis" voice listener start (bola kar kaam karwao)
#   7. Browser mein dashboard khol do
#   8. Watchdog start (backend/listener mar jaye toh khud dobara chalu)
# Chalao:  powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1
# =====================================================================
param(
    [switch]$NoVoice,     # sirf start, greeting/listener nahi
    [switch]$NoBrowser    # browser mat kholo
)

$ErrorActionPreference = "SilentlyContinue"
$Root   = Split-Path -Parent $PSScriptRoot          # repo root
$LogDir = Join-Path $env:LOCALAPPDATA "JarvisX"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$BootLog = Join-Path $LogDir "boot.log"

function Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Add-Content -Path $BootLog -Value $line
    Write-Host $line
}

function Test-Port([int]$port) {
    try {
        $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop
        return $null -ne $c
    } catch { return $false }
}

function Wait-Http([string]$url, [int]$timeoutSec) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $url -TimeoutSec 3 -UseBasicParsing
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { return $true }
        } catch { Start-Sleep -Seconds 2 }
    }
    return $false
}

Log "==== Jarvis boot shuru ===="

# ---------- 1. Ollama ----------
if (Test-Port 11434) {
    Log "Ollama: pehle se chal raha hai (:11434)"
} else {
    $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
    if (-not $ollama) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
    if (Test-Path $ollama) {
        Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden
        Log "Ollama: start kiya (serve)"
    } else {
        Log "Ollama: MILA NAHI - AI script/chat offline mode mein chalega"
    }
}

# ---------- 2. Backend ----------
if (Test-Port 8000) {
    Log "Backend: pehle se chal raha hai (:8000)"
} else {
    $py = Join-Path $Root "backend\.venv\Scripts\python.exe"
    if (Test-Path $py) {
        Start-Process -FilePath $py `
            -ArgumentList "-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000" `
            -WorkingDirectory (Join-Path $Root "backend") `
            -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $LogDir "backend.out.log") `
            -RedirectStandardError  (Join-Path $LogDir "backend.err.log")
        Log "Backend: start kiya (uvicorn :8000)"
    } else {
        Log "Backend: venv python NAHI MILA ($py)"
    }
}

# ---------- 3. Frontend ----------
if (Test-Port 3000) {
    Log "Frontend: pehle se chal raha hai (:3000)"
} else {
    $node = (Get-Command node -ErrorAction SilentlyContinue).Source
    if (-not $node) { $node = "C:\Users\ADMIN\AppData\Local\nodejs\node.exe" }
    $nextBin = Join-Path $Root "frontend\node_modules\next\dist\bin\next"
    if ((Test-Path $node) -and (Test-Path $nextBin)) {
        Start-Process -FilePath $node `
            -ArgumentList ('"' + $nextBin + '"'),"dev","-p","3000" `
            -WorkingDirectory (Join-Path $Root "frontend") `
            -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $LogDir "frontend.out.log") `
            -RedirectStandardError  (Join-Path $LogDir "frontend.err.log")
        Log "Frontend: start kiya (next dev :3000)"
    } else {
        Log "Frontend: node/next NAHI MILA"
    }
}

# ---------- 4. Health wait ----------
$apiOk = Wait-Http "http://127.0.0.1:8000/api/v1/health" 90
Log ("Backend health: " + $(if ($apiOk) { "OK" } else { "TIMEOUT (90s)" }))
$webOk = Wait-Http "http://localhost:3000" 120
Log ("Frontend: " + $(if ($webOk) { "OK" } else { "TIMEOUT (120s)" }))

# ---------- 5. Greeting (awaz) ----------
if (-not $NoVoice) {
    $greet = Join-Path $PSScriptRoot "greeting.wav"
    if (Test-Path $greet) {
        try {
            $player = New-Object System.Media.SoundPlayer $greet
            $player.Play()          # async - browser ke saath saath chalega
            Log "Greeting: awaz chal rahi hai"
        } catch { Log "Greeting: play fail - $($_.Exception.Message)" }
    } else {
        # fallback: Windows ki apni awaz
        try {
            Add-Type -AssemblyName System.Speech
            $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
            $s.Speak("Assalam o Alaikum Sir. Jarvis online hai. Aapke clients aur tasks ka briefing dashboard par tayyar hai.")
            Log "Greeting: SAPI fallback"
        } catch { Log "Greeting: skip" }
    }

    # ---------- 6. "Hey Jarvis" voice listener ----------
    $voice = Join-Path $Root "desktop\voice.py"
    if ((Test-Path $voice) -and $apiOk) {
        $vpy = Join-Path $Root "backend\.venv\Scripts\python.exe"
        if (-not (Test-Path $vpy)) { $vpy = "python" }
        Start-Process -FilePath $vpy `
            -ArgumentList ('"' + $voice + '"'),"--server","http://127.0.0.1:8000" `
            -WorkingDirectory $Root `
            -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $LogDir "voice.out.log") `
            -RedirectStandardError  (Join-Path $LogDir "voice.err.log")
        Log "Voice listener: start kiya ('Hey Jarvis' bolo)"
    }
}

# ---------- 7. Browser ----------
if (-not $NoBrowser -and $webOk) {
    Start-Process "http://localhost:3000/dashboard"
    Log "Browser: dashboard khul gaya"
}

# ---------- 8. Watchdog (backend + listener self-heal, §15) ----------
# Health 3 baar fail = backend restart; voice.log 120s purana = listener
# restart. Restart-storm se cooldown (300s) bachata hai.
$wd = Join-Path $Root "infra\jarvis_watchdog.py"
$wdRunning = Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*jarvis_watchdog.py*' }
if ((Test-Path $wd) -and -not $wdRunning) {
    $wpy = Join-Path $Root "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path $wpy)) { $wpy = "python" }
    $wdArgs = @(('"' + $wd + '"'))
    if ($NoVoice) { $wdArgs += "--no-listener" }
    Start-Process -FilePath $wpy `
        -ArgumentList $wdArgs `
        -WorkingDirectory $Root `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $LogDir "watchdog.out.log") `
        -RedirectStandardError  (Join-Path $LogDir "watchdog.err.log")
    Log "Watchdog: start kiya (backend + listener self-heal)"
} elseif ($wdRunning) {
    Log "Watchdog: pehle se chal raha hai"
} else {
    Log "Watchdog: MILA NAHI ($wd)"
}

Log "==== Jarvis boot mukammal ===="
