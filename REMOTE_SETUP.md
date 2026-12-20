# Remote Automation Setup Guide (Antigravity Remote Agent)

This converts **Weekly Ultimate Comics Shorts** from your local PC schedule into a cloud-hosted **Antigravity Remote Agent** scheduled automation backed by GitHub.

## Current Campaign Snapshot
- Campaign: `ultimate-comics-1week-20261214`
- Progress: **15 / 21** uploaded (`config/weekly_campaign.json`)
- Next story queued: `thanos-wins-hulk-eats-cap` (Marvel)
- End date: `2026-12-21T23:59:59+05:30`
- Schedule: 3× daily at **11:00 AM, 5:00 PM, and 10:00 PM** (`CRON_TZ=Asia/Kolkata 0 11,17,22 * * *`)

## Step 1: Create a Private GitHub Repo & Push
Create an empty **private** GitHub repository (for example, `yt-shorts-automation`), then run in PowerShell from this folder:

```powershell
git remote add origin https://github.com/<YOUR_USER>/yt-shorts-automation.git
git branch -M main
git push -u origin main
```

> Secrets (`config/client_secret.json`, `config/token.json`, `config/cookies.txt`), `output/`, `work/`, and the 1.6 GB batch MP4s are all excluded by `.gitignore`. Only ~16 MB of code, assets, story JSONs, and campaign ledgers will be pushed.

## Step 2: Export Your Secrets as Base64 (Local PowerShell)
Run these commands to copy each secret cleanly (no line breaks) when adding environment variables in your Remote Agent settings:

```powershell
# YouTube OAuth client secret
[Convert]::ToBase64String([IO.File]::ReadAllBytes("config\client_secret.json")) | Set-Clipboard

# YouTube OAuth refresh token
[Convert]::ToBase64String([IO.File]::ReadAllBytes("config\token.json")) | Set-Clipboard

# Optional: YouTube cookies.txt (strongly recommended for yt-dlp on cloud IPs)
[Convert]::ToBase64String([IO.File]::ReadAllBytes("config\cookies.txt")) | Set-Clipboard
```

Add these three environment variables to your Remote Agent project settings on `antigravity.google`:
- `YOUTUBE_CLIENT_SECRET_JSON`
- `YOUTUBE_TOKEN_JSON`
- `YOUTUBE_COOKIES_TXT` (recommended)

## Step 3: Create the Remote Scheduled Automation on `antigravity.google`
1. Open **Antigravity Web** (`https://antigravity.google`), launch a **Remote Agent** session, and attach your private `yt-shorts-automation` GitHub repo.
2. Confirm the cloud environment runs `bash env-setup.sh` (from `.agents/environment.json`).
3. Create a scheduled automation with `/automation`:
   - **Schedule**: `CRON_TZ=Asia/Kolkata 0 11,17,22 * * *`
   - **Prompt**:
     > Run ONE slot of the 1-week Ultimate Video Editor Marvel & DC Comics Shorts campaign (STRICT LIMIT: 1 Short per run, max 21 Shorts over 7 days at 11:00 AM, 5:00 PM, and 10:00 PM IST — NEVER upload before visual QA passes and NEVER upload twice in one run). First pull the latest `main` branch (`git pull --rebase origin main`) and run `bash env-setup.sh` if `config/token.json` or the Kokoro TTS cache is missing. Run: `python3 scripts/weekly_campaign.py --pick-next`. If status is `complete`, stop immediately without rendering or uploading and report that the campaign is finished. Otherwise, use the returned story (`--story-json <story_json_path>` if set, else `--story <story_id>`; or if status is `need_new_story`, create a fresh alternating Marvel/DC story JSON in `work/` following `config/comics_stories.json` schema). Render FIRST with `--style ultimate --skip-upload`: `python3 scripts/comics_pipeline.py <story_flag> --style ultimate --voice am_michael --speed 1.2 --skip-upload`. Visually inspect the generated `*_qa.png` contact sheet, `*_thumb.jpg`, and `*_cover.jpg` (and verify specs via `ffprobe`) to confirm clean comic panels, zero talking heads/watermarks, readable social karaoke captions, and 3-act color grading. If QA fails, adjust panels/source and re-render with `--skip-upload` until QA passes. ONLY AFTER QA passes, upload ONCE via: `python3 scripts/comics_pipeline.py --upload-meta <output_meta_json_path> --privacy public`, and record it via: `python3 scripts/weekly_campaign.py --record-upload <output_meta_json_path>`. Then commit and push ONLY the updated ledger files (`git add config/weekly_campaign.json config/comics_history.json && git commit -m "chore: record comic short upload" && git push origin main`). Report the YouTube Shorts URL, campaign progress (X/21), source URLs, and pinned comment.

## Step 4: Test Once, Then Disable the Local Automation
1. Run one test execution in the Remote Agent to verify `yt-dlp` download, Kokoro TTS, FFmpeg render, YouTube upload, and ledger push back to `main`.
2. **Disable the local `Weekly Ultimate Comics Shorts` automation** in your desktop Antigravity **Automations** dashboard so both machines do not upload duplicate Shorts.

## Cloud Caveats to Know
- **YouTube bot checks on cloud IPs**: `yt-dlp` downloads from datacenter IPs sometimes trigger "Sign in to confirm you're not a bot." Keeping `YOUTUBE_COOKIES_TXT` up to date helps significantly.
- **Exact Impact font look**: Linux uses Liberation Sans / DejaVu Sans Condensed as fallback. To match Windows identically, copy `impact.ttf` and `arialbd.ttf` into `assets/fonts/` (they are not included in git by default for licensing).
- **Ledger sync**: Because each remote run starts clean, pushing `config/weekly_campaign.json` and `config/comics_history.json` is what prevents duplicate uploads across runs.
