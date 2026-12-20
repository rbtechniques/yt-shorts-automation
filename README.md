# YouTube Shorts Automation (`RCCKsDDA_QI` Edit Style)

Automated pipeline that sources YouTube clips, generates word-synced viral captions and 50/50 split-screen comedy edits at `1080×1920` (30fps), mixes hybrid clip dialogue + Kokoro TTS + SFX + beat, and uploads directly to YouTube via the **YouTube Data API v3**.

## Project Layout
- `config/sources.json` — Niche presets, queries, hashtags, and default privacy (`public`).
- `config/history.json` — Ledger of previously used YouTube video IDs so daily runs don't repeat clips.
- `scripts/fetch_clips.py` — Searches YouTube and downloads exact clip windows via `yt_dlp`.
- `scripts/transcribe_words.py` — Word-level speech alignment via `faster-whisper`.
- `scripts/tts_kokoro.py` — Local zero-cost Kokoro TTS punchline generator.
- `scripts/sfx_gen.py` — Local foley SFX (`whoosh`, `pop`, `boom`, `riser`) and `outro_beat` generator.
- `scripts/render_short.py` — Renders 9:16 video with punch-in zoom, 50/50 horizontal split-screen + glowing divider, multi-color viral captions, and neon action tags (`*THE NEXT SECOND*`, `*BLOWS UP*`).
- `scripts/youtube_upload.py` — YouTube Data API v3 OAuth2 authenticator and resumable Short uploader.
- `scripts/run_pipeline.py` — Full end-to-end orchestrator + 6-frame QA contact sheet generator.

## One-Time YouTube OAuth Setup (Required for Unattended Uploads)
1. Open [Google Cloud Console](https://console.cloud.google.com/), create/select a project, and enable **YouTube Data API v3**.
2. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID** (Application type: **Desktop app**).
3. Download the JSON file and save it as:
   `C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\config\client_secret.json`
4. Run the one-time browser login from PowerShell to generate a refreshable token:
   ```powershell
   & "C:\Users\Babal\AppData\Local\Python\pythoncore-3.14-64\python.exe" "C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\scripts\youtube_upload.py" --auth-only
   ```
   This saves `config\token.json` so daily scheduled runs upload unattended. To switch to another YouTube channel later, run `--switch-channel` (or `--auth-only`) again and pick the new account/channel in the browser prompt.

## Manual Run Examples
Render locally without uploading:
```powershell
& "C:\Users\Babal\AppData\Local\Python\pythoncore-3.14-64\python.exe" "C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\scripts\run_pipeline.py" --preset mrbeast-spacex-chaos --skip-upload
```
Render and upload as Public:
```powershell
& "C:\Users\Babal\AppData\Local\Python\pythoncore-3.14-64\python.exe" "C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\scripts\run_pipeline.py"
```

## Marvel & DC Comics Narration Shorts (`comics_pipeline.py`)
- `config/comics_stories.json` — Marvel & DC shock-panel story presets (cold-open shock hook → backstory context → climax uncensor reveal → comment-bait seamless loop).
- `scripts/comics_panels.py` — Sources comic panels from local `assets/comics/<story_id>/` (images or `.cbz` archives) or YouTube comic-panel / comic-dub videos via transcript keyword matching + dual-panel gutter splitting.
- `scripts/comics_sfx.py` — Generates dramatic comic SFX (`impact_hit`, `page_turn`, `glitch_sting`, `tension_bed`).
- `scripts/comics_render.py` — Renders 1080×1920 30fps vertical dual-layer comic panels with Ken Burns pan/zoom, shock redaction + arrow hooks, impact flashes/shakes, phase pills, active-word yellow/red karaoke captions, and 1280×720 + 1080×1920 shock thumbnails.

Render a comic Short locally without uploading:
```powershell
& "C:\Users\Babal\AppData\Local\Python\pythoncore-3.14-64\python.exe" "C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\scripts\comics_pipeline.py" --story spiderman-mark-of-kaine-face --skip-upload
```
Render and upload an unused Marvel/DC story as Public:
```powershell
& "C:\Users\Babal\AppData\Local\Python\pythoncore-3.14-64\python.exe" "C:\Users\Babal\.gemini\antigravity\scratch\yt-shorts-automation\scripts\comics_pipeline.py" --universe any --privacy public
```
