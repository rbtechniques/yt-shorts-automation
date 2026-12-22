#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

mkdir -p "$REPO_ROOT/config" "$REPO_ROOT/output" "$REPO_ROOT/work"

retry() {
  local max_attempts="$1"
  local delay="$2"
  shift 2
  local attempt=1
  until "$@"; do
    if [ "$attempt" -ge "$max_attempts" ]; then
      echo "ERROR: Command failed after ${attempt} attempts: $*" >&2
      return 1
    fi
    echo "WARN: Attempt ${attempt}/${max_attempts} failed ($*). Retrying in ${delay}s..." >&2
    sleep "$delay"
    attempt=$((attempt + 1))
    delay=$((delay * 2))
  done
}

# 1. Materialize gitignored YouTube credentials FIRST (purely local, no network needed)
PY="${PYTHON_BIN:-python3}"
$PY - <<'PY'
import base64
import json
import os
from pathlib import Path

root = Path("config")
mapping = {
    "YOUTUBE_CLIENT_SECRET_JSON": (root / "client_secret.json", "json"),
    "YOUTUBE_TOKEN_JSON": (root / "token.json", "token_json"),
    "YOUTUBE_COOKIES_TXT": (root / "cookies.txt", "cookies"),
}

for env_name, (dest, kind) in mapping.items():
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        if dest.exists() and dest.stat().st_size > 0:
            print(f"Using existing {dest} ({env_name} not set)")
        else:
            print(f"WARN: {env_name} is not set and {dest} is missing")
        continue

    if raw.startswith("{") or "# Netscape" in raw or "\t" in raw:
        data = raw.encode("utf-8")
    else:
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception:
            if kind in ("json", "token_json"):
                print(f"ERROR: {env_name} is neither valid JSON nor valid base64", flush=True)
                raise SystemExit(1)
            data = raw.encode("utf-8")

    if kind in ("json", "token_json"):
        try:
            parsed = json.loads(data.decode("utf-8"))
        except Exception as exc:
            print(f"ERROR: {env_name} decoded to invalid JSON: {exc}", flush=True)
            raise SystemExit(1)
        if kind == "token_json" and not (parsed.get("refresh_token") or parsed.get("token")):
            print(f"WARN: {env_name} JSON has no refresh_token or token field")
        data = json.dumps(parsed, indent=2).encode("utf-8")

    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o600)
    tmp.replace(dest)
    print(f"Configured {dest} from {env_name}")
PY

wait_for_dns() {
  local host="${1:-pypi.org}"
  local max_wait=30
  local interval=3
  local start=$SECONDS
  local warned=0
  while true; do
    if command -v getent >/dev/null 2>&1 && getent hosts "$host" >/dev/null 2>&1; then
      return 0
    fi
    if command -v curl >/dev/null 2>&1 && curl -fsS --connect-timeout 3 --max-time 5 -I "https://${host}" >/dev/null 2>&1; then
      return 0
    fi
    if [ $((SECONDS - start)) -ge "$max_wait" ]; then
      echo "WARN: DNS/network still unavailable for ${host} after ~$((SECONDS - start))s; continuing anyway..." >&2
      return 0
    fi
    if [ "$warned" -eq 0 ]; then
      echo "Waiting for DNS/network readiness (${host})..." >&2
      warned=1
    fi
    sleep "$interval"
  done
}

MISSING_PKGS=()
if command -v apt-get >/dev/null 2>&1; then
  command -v ffmpeg >/dev/null 2>&1 || MISSING_PKGS+=(ffmpeg)
  command -v ffprobe >/dev/null 2>&1 || MISSING_PKGS+=(ffmpeg)
  command -v curl >/dev/null 2>&1 || MISSING_PKGS+=(curl)
  command -v espeak-ng >/dev/null 2>&1 || MISSING_PKGS+=(espeak-ng)
  command -v node >/dev/null 2>&1 || MISSING_PKGS+=(nodejs)
  if [ ! -f /usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf ]; then
    MISSING_PKGS+=(fonts-liberation fonts-dejavu-core fonts-freefont-ttf fontconfig)
  fi
fi

KOKORO_DIR="${KOKORO_CACHE_DIR:-$HOME/.cache/hyperframes/tts}"
MODEL_FILE="$KOKORO_DIR/models/kokoro-v1.0.onnx"
VOICES_FILE="$KOKORO_DIR/voices/voices-v1.0.bin"

NEEDS_NETWORK=0
if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
  NEEDS_NETWORK=1
elif [ ! -f "$MODEL_FILE" ] || [ "$(wc -c < "$MODEL_FILE" | tr -d ' ')" -lt 50000000 ]; then
  NEEDS_NETWORK=1
elif [ ! -f "$VOICES_FILE" ] || [ "$(wc -c < "$VOICES_FILE" | tr -d ' ')" -lt 1000000 ]; then
  NEEDS_NETWORK=1
elif ! $PY -c 'import faster_whisper, googleapiclient, google.auth, google_auth_oauthlib, kokoro_onnx, numpy, PIL, soundfile, youtube_transcript_api, yt_dlp, yt_dlp_ejs' >/dev/null 2>&1; then
  NEEDS_NETWORK=1
fi

if [ "$NEEDS_NETWORK" -eq 1 ]; then
  wait_for_dns pypi.org
fi
wait_for_dns www.googleapis.com

# 2. System packages (Debian/Ubuntu cloud container) with retries
if command -v apt-get >/dev/null 2>&1; then
  if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
    # Deduplicate package list
    mapfile -t UNIQUE_PKGS < <(printf '%s\n' "${MISSING_PKGS[@]}" | sort -u)
    APT_OPTS=(-o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 -o DPkg::Lock::Timeout=60)
    if [ "$(id -u)" -eq 0 ]; then
      retry 3 3 apt-get "${APT_OPTS[@]}" update -qq
      retry 3 3 env DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y -qq "${UNIQUE_PKGS[@]}"
    elif command -v sudo >/dev/null 2>&1; then
      retry 3 3 sudo apt-get "${APT_OPTS[@]}" update -qq
      retry 3 3 sudo env DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y -qq "${UNIQUE_PKGS[@]}"
    else
      echo "WARN: Missing system packages (${UNIQUE_PKGS[*]}) and no root/sudo available." >&2
    fi
    if command -v fc-cache >/dev/null 2>&1; then
      fc-cache -f >/dev/null 2>&1 || true
    fi
  fi
fi

# 3. Python dependencies with retries (pip self-upgrade is non-fatal)
retry 3 3 $PY -m pip install --quiet --retries 5 --timeout 60 --upgrade pip || echo "WARN: pip upgrade failed, continuing with current pip" >&2
retry 3 5 $PY -m pip install --quiet --retries 5 --timeout 60 -r "$REPO_ROOT/requirements.txt"

# 4. Cache Kokoro ONNX TTS models atomically with size validation
mkdir -p "$KOKORO_DIR/models" "$KOKORO_DIR/voices"

download_atomic() {
  local dest="$1"
  local url="$2"
  local min_bytes="$3"
  local cur_bytes=0
  if [ -f "$dest" ]; then
    cur_bytes=$(wc -c < "$dest" | tr -d ' ')
  fi
  if [ "$cur_bytes" -ge "$min_bytes" ]; then
    return 0
  fi
  if [ -f "$dest" ]; then
    echo "WARN: Cached file $dest looks truncated (${cur_bytes}B < ${min_bytes}B), re-downloading..." >&2
    rm -f "$dest"
  fi
  echo "Downloading $(basename "$dest")..."
  local tmp="${dest}.part.$$"
  rm -f "$tmp"
  if ! curl -fsSL --retry 5 --retry-delay 3 --retry-all-errors --connect-timeout 15 --max-time 300 -o "$tmp" "$url"; then
    rm -f "$tmp"
    echo "ERROR: Failed to download $url" >&2
    return 1
  fi
  local dl_bytes
  dl_bytes=$(wc -c < "$tmp" | tr -d ' ')
  if [ "$dl_bytes" -lt "$min_bytes" ]; then
    rm -f "$tmp"
    echo "ERROR: Downloaded $(basename "$dest") is too small (${dl_bytes}B < ${min_bytes}B)" >&2
    return 1
  fi
  mv -f "$tmp" "$dest"
}

download_atomic "$MODEL_FILE" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx" \
  50000000
download_atomic "$VOICES_FILE" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin" \
  1000000

# 5. Pre-cache faster-whisper tiny.en model (best-effort so first render doesn't stall)
$PY - <<'PY' || echo "WARN: faster-whisper pre-cache skipped (will retry at runtime)" >&2
import os
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
from faster_whisper import WhisperModel
WhisperModel("tiny.en", device="cpu", compute_type="int8")
print("faster-whisper tiny.en cache ready.")
PY

# 6. Final smoke checks so failures surface clearly right here
MISSING_BINS=()
command -v ffmpeg >/dev/null 2>&1 || MISSING_BINS+=(ffmpeg)
command -v ffprobe >/dev/null 2>&1 || MISSING_BINS+=(ffprobe)
if [ ${#MISSING_BINS[@]} -gt 0 ]; then
  echo "ERROR: Required binaries missing after setup: ${MISSING_BINS[*]}" >&2
  exit 1
fi

$PY - <<'PY'
import importlib
required = [
    "faster_whisper",
    "googleapiclient",
    "google.auth",
    "google_auth_oauthlib",
    "kokoro_onnx",
    "numpy",
    "PIL",
    "soundfile",
    "youtube_transcript_api",
    "yt_dlp",
    "yt_dlp_ejs",
]
missing = []
for mod in required:
    try:
        importlib.import_module(mod)
    except Exception as exc:
        missing.append(f"{mod}: {exc}")
if missing:
    raise SystemExit("ERROR: Missing/broken Python deps:\n  " + "\n  ".join(missing))
print("All Python dependencies verified.")
PY

echo "Remote environment ready."
