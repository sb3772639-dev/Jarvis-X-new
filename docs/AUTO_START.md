# Jarvis X — Auto Start (Laptop kholo, sab pehle se ON)

> Aap laptop kholo aur **Ollama + Backend + Frontend + awaz ki greeting +
> "Hey Jarvis" voice listener + dashboard browser** — sab khud chalu ho jaye.
> Yeh wahi system hai jo Iron Man ka J.A.R.V.I.S. karta hai: aap aao, woh
> pehle se haazir.

## Ek dafa setup (2 minute)

```powershell
powershell -ExecutionPolicy Bypass -File infra\install_startup.ps1
```

Yeh do cheezein banata hai:

| Kya banta hai | Kahan | Kya karta hai |
|---|---|---|
| **Jarvis X** (Startup shortcut) | Windows Startup folder | Har login par khud start |
| **Jarvis X** (Desktop shortcut) | Desktop | Double-click se manually start |

## Agli baar se (aapko kuch nahi karna)

1. Laptop on karo → Windows login karo.
2. **20-40 second** mein sab start ho jayga:
   - 🔊 Awaz: *"Assalam o Alaikum Sir! Jarvis online hai. Aapke clients,
     tasks aur approvals ka briefing dashboard par tayyar hai…"*
   - 🌐 Browser mein dashboard khul jayega — **Jarvis Briefing** card par
     aaj ke tasks/leads/approvals dikhte hain.
   - 🎙️ **"Hey Jarvis"** listener chalu — bolo aur kaam karwao.
3. Bas. Aapka system pehle se haazir hai.

## Kya-kya start hota hai

```
start_jarvis.ps1
├── Ollama        (:11434)  — local AI model qwen2.5:3b
├── Backend       (:8000)   — FastAPI (sab APIs, AI, video pipeline)
├── Frontend      (:3000)   — Next.js dashboard
├── Health wait              — jab tak sab ready na ho (max 3 min)
├── Greeting (awaz)          — infra/greeting.wav (offline chalta hai)
├── Voice listener           — "Hey Jarvis" wake word (desktop/voice.py)
└── Browser                  — localhost:3000/dashboard
```

**Idempotent** hai: dobara chalao toh jo chal raha hai skip ho jata hai,
band cheezein start hoti hain. Koi duplicate nahi banta.

## Manual commands

```powershell
# Poora system start (browser + awaz ke saath)
powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1

# Sirf start, awaz nahi (meeting mein ho toh)
powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1 -NoVoice

# Start bhi nahi, sirf browser kholna ho
powershell -ExecutionPolicy Bypass -File infra\start_jarvis.ps1 -NoVoice -NoBrowser

# Auto-start remove karna ho
powershell -ExecutionPolicy Bypass -File infra\uninstall_startup.ps1
```

## Problem? → Boot log check karein

```
%LOCALAPPDATA%\JarvisX\boot.log          # boot ka poora record
%LOCALAPPDATA%\JarvisX\backend.err.log   # backend errors
%LOCALAPPDATA%\JarvisX\frontend.err.log  # frontend errors
%LOCALAPPDATA%\JarvisX\voice.err.log     # voice listener errors
```

| Symptom | Wajah / Fix |
|---|---|
| Backend start nahi hua | `backend\.venv` missing? → `backend` folder mein `.venv\Scripts\python.exe` check karein |
| Frontend timeout | Pehli baar `next dev` slow hota hai (compile) — 2-3 min mein theek |
| Greeting nahi baji | `infra\greeting.wav` missing ho toh Windows ki SAPI awaz use hoti hai |
| Ollama mila nahi | Ollama install karein (`https://ollama.com`), phir `ollama pull qwen2.5:3b` |
| Voice listener nahi bolta | Mic permission check karein; backend ON hona zaroori hai |

## Notes

- **Internet sirf zaroorat par:** model, greeting aur video render ke liye.
  Baqi sab local chalta hai.
- Startup shortcut **hidden window** mein chalta hai — koi black screen nahi.
- Greeting `en-US-AriaNeural` (Microsoft neural voice) se bani hai — offline
  chalti hai (`infra/greeting.wav`, ~550 KB).
- Frontend dev mode (`next dev`) chalta hai; production ke liye
  `npm run build` + `next start` apni taraf se kar sakte hain.
