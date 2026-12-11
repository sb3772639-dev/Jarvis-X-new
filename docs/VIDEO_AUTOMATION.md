# Video Automation — topic se YouTube video tak (one click)

Jarvis X **Video Automation** ek free, fully-local pipeline hai: aap sirf topic
likhte hain — Jarvis AI script, voiceover, slides aur captions khud banata hai
aur ek MP4 + SRT + YouTube metadata tayyar karta hai. Phir ek click mein video
YouTube pe upload ho jati hai (auto title, description, hashtags ke saath).

Koi paid video API nahi. Sirf:

| Step | Tool | Cost |
|---|---|---|
| Script + title/description/hashtags | Local LLM (Ollama) | Free |
| Voiceover | Microsoft Edge neural TTS (`edge-tts`) | Free |
| Slides (1920×1080) | Pillow | Free |
| Video render + captions burn | imageio-ffmpeg | Free |
| YouTube upload | Google YouTube Data API v3 | Free quota |

## Kaise use karein

1. Dashboard → **Video Automation** (sidebar, AI group) kholein.
2. Topic likhein (English ya Roman Urdu/Urdu — narration ke liye).
3. Language select karein: `English` / `Roman Urdu` / `اردو`.
4. **🎬 Video Banao** dabayein.
5. Progress bar live update hota hai: `scripting → tts → rendering → ready`.
6. Ready hone par: **▶ Preview**, **Download MP4**, **SRT**, **Title/Desc**.
7. **↑ YouTube** se seedha upload (pehli baar **Connect YouTube** zaroori hai).

Pipeline typically **2–4 minute** leta hai (5 scenes, ~60–90 second video).

### Files jo har job ke sath banti hain

```
backend/data/videos/<job_id>/
├── video.mp4     # 1080p, captions burned in
├── captions.srt  # same captions — YouTube pe upload kar sakte hain
├── metadata.txt  # title + description + hashtags (copy-paste ready)
└── work/         # intermediate slides + per-scene audio
```

### Permissions

- `video.create` — employee+ (video banane ke liye)
- `video.upload` — manager+ (YouTube upload ke liye)

---

## Google OAuth setup — step-by-step guide

YouTube upload ke liye ek baar **Google Cloud OAuth client** banana parta hai.
Yeh sirf ek baar hota hai; uske baad "Connect YouTube" → consent screen → done.

### Step 1 — Google Cloud Console kholein

1. Browser mein jayein: **https://console.cloud.google.com/**
2. Apne Google account se sign in (jis account se YouTube channel chalata hai).

### Step 2 — Naya project banayein

1. Upar project dropdown (default: "Select a project") → **NEW PROJECT**.
2. Name: `Jarvis X YouTube` (kuch bhi) → **CREATE** → project select karein.

### Step 3 — YouTube Data API v3 enable karein

1. Left menu → **APIs & Services → Library**.
2. Search: `YouTube Data API v3`.
3. Open karein → **ENABLE**.

### Step 4 — OAuth consent screen setup

1. **APIs & Services → OAuth consent screen**.
2. User Type: **External** → **CREATE**.
3. App name: `Jarvis X` → support email: apna email → **SAVE AND CONTINUE**.
4. **Scopes** → **ADD OR REMOVE SCOPES** → search `youtube.upload` →
   select `https://www.googleapis.com/auth/youtube.upload` → **UPDATE** → **SAVE AND CONTINUE**.
5. **Test users** → apna Google email add karein (warna 403 aayega) →
   **SAVE AND CONTINUE** → **BACK TO DASHBOARD**.

> Note: app "Testing" mode mein rahega jab tak aap "Publish app" na karein —
> test users ke saath chalta hai, publish zaroori nahi.

### Step 5 — OAuth Client ID banayein

1. **APIs & Services → Credentials**.
2. **+ CREATE CREDENTIALS → OAuth client ID**.
3. Application type: **Web application**.
4. Name: `Jarvis X Web`.
5. **Authorized redirect URIs** → **ADD URI** — bilkul yeh paste karein:

   ```
   http://localhost:8000/api/v1/video/youtube/callback
   ```

6. **CREATE** → **Client ID** aur **Client Secret** copy karein.

### Step 6 — `.env` mein daalein

`backend/.env` mein yeh add karein (existing `.env` mein append karein):

```env
GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-xxxxxxxxxxxx
```

Backend restart karein:

```powershell
# backend folder mein
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Step 7 — Connect karein

1. Dashboard → Video Automation.
2. **YouTube Upload** card mein **Connect YouTube** button dikhega.
3. Click → Google consent screen → apna **YouTube channel wala account** select
   karein → **Allow**.
4. Redirect hone ke baad status **Connected** ho jayega — ab **↑ YouTube**
   se koi bhi ready video upload ho sakti hai.

### Common problems

| Problem | Fix |
|---|---|
| `redirect_uri_mismatch` | Redirect URI bilkul same honi chahiye (http/https, port, path). Yahan: `http://localhost:8000/api/v1/video/youtube/callback` |
| `access_denied` / 403 | Consent screen mein apna email **Test users** mein add karein |
| `invalid_client` | `.env` mein Client ID/Secret sahi hain? Backend restart kiya? |
| Upload quota error | YouTube Data API ka daily quota (10,000 units ≈ ~3–6 videos) — agla din reset hota hai |
| Connect button nahi dikh raha | `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` set nahi — status card "Not configured" dikhata hai |

### Security notes

- Refresh token har organization ka alag hota hai aur **Fernet-encrypted**
  DB mein store hota hai (`integration_connections`, provider `youtube`).
- Sirf `youtube.upload` scope maanga jata hai — channel delete/edit nahi.
- `.env` ko commit na karein (`.env.example` mein sirf keys ka naam ho).

---

## Architecture (code map)

```
backend/app/modules/video/
├── script.py    # LLM → {title, description, hashtags, scenes[5]}
├── tts.py       # edge-tts (WordBoundary timings) → mp3/wav; SAPI fallback
├── slides.py    # Pillow 1920×1080 title + scene slides
├── render.py    # per-chunk caption frames + ffmpeg concat → MP4, SRT builder
├── pipeline.py  # run_job: script → tts → slides → render, progress updates
└── youtube.py   # OAuth flow (encrypted tokens) + resumable upload

backend/app/api/v1/video.py   # /video/jobs CRUD, file download, YouTube auth/upload
backend/app/models/video.py   # VideoJob (status, stage, progress, paths, youtube_id)
frontend/src/app/dashboard/video/page.tsx   # create form + live progress + preview/upload
```

**Caption burning trick:** har word-chunk ke liye slide ka caption bar
re-render kiya jata hai aur frames ffmpeg mein jodte hain — is liye
`libass`/subtitle filter ki zaroorat nahi (imageio-ffmpeg ka minimal build
hamesha chalta hai).

**Roman Urdu voice:** narration `en-US-AriaNeural` (Microsoft) se hoti hai —
Roman Urdu (English letters) perfectly pronounce hoti hai. Urdu script ke liye
`ur-PK-UrduNeural`.
