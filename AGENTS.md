# yt-shorts-automation — Remote Agent Guide

This repository runs the **Weekly Ultimate Comics Shorts** YouTube Shorts automation (`scripts/weekly_campaign.py` + `scripts/comics_pipeline.py`).

## Environment
- On Linux cloud runners, `bash env-setup.sh` installs `ffmpeg`, fonts, `espeak-ng`, `nodejs`, Python deps (`requirements.txt`), caches Kokoro ONNX TTS models under `~/.cache/hyperframes/tts/`, and writes gitignored credentials into `config/` from:
  - `YOUTUBE_CLIENT_SECRET_JSON` -> `config/client_secret.json`
  - `YOUTUBE_TOKEN_JSON` -> `config/token.json`
  - `YOUTUBE_COOKIES_TXT` (optional, recommended for `yt-dlp`) -> `config/cookies.txt`
- Never commit `config/client_secret.json`, `config/token.json`, `config/cookies.txt`, `output/`, or `work/`.
- After a successful upload in a remote/cloud run, commit and push ONLY the updated ledger files (`config/weekly_campaign.json` and `config/comics_history.json`) via `bash scripts/sync_ledger.sh` so subsequent scheduled runs do not repeat stories.
- **Unattended cloud runs require outbound network access** (Turbo mode or `allowed_hosts` covering Ubuntu apt mirrors, `pypi.org`/`files.pythonhosted.org`, `github.com`/`objects.githubusercontent.com`, `huggingface.co`, `www.googleapis.com`/`oauth2.googleapis.com`, and comic/YouTube panel sources).
- Always use Kokoro voice `af_heart` (there is no `am_heart` voice; `scripts/tts_kokoro.py` automatically maps typos like `am_heart` → `af_heart`).
- **Unattended Prompt Overrides (Auto-Applied):** `AGENTS.md` loads automatically in every remote conversation, so even if a scheduled automation prompt still contains legacy wording (e.g., `--voice am_heart` or raw `git add/commit/push`), agents MUST always:
  - Use `--voice af_heart` (also auto-mapped by `scripts/tts_kokoro.py`).
  - Sync ledgers via `bash scripts/sync_ledger.sh`.
  - Run `bash env-setup.sh` only if `config/token.json`, `ffmpeg`, or the Kokoro cache is missing (`.agents/environment.json` now uses the documented `"install"` key so fresh cloud VMs auto-run it).
  - Never copy secrets out of env vars or commit `config/token.json`, `config/client_secret.json`, `config/cookies.txt`, `output/`, or `work/`.

## Key Commands
- Check campaign progress / pick next story:
  ```bash
  python3 scripts/weekly_campaign.py --pick-next
  ```
- Render FIRST with `--skip-upload` (strict QA gate; does NOT mark story used):
  ```bash
  python3 scripts/comics_pipeline.py --story <story_id> --style ultimate --voice af_heart --speed 1.2 --skip-upload
  # or for standalone story files:
  python3 scripts/comics_pipeline.py --story-json <story_json_path> --style ultimate --voice af_heart --speed 1.2 --skip-upload
  ```
- Upload ONLY after QA passes (max 1 Short per run; marks story used on success & guards against duplicates):
  ```bash
  python3 scripts/comics_pipeline.py --upload-meta <output_meta_json_path> --privacy public
  python3 scripts/weekly_campaign.py --record-upload <output_meta_json_path>
  bash scripts/sync_ledger.sh
  ```
