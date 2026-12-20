#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

# 1. System packages (Debian/Ubuntu cloud container)
if command -v apt-get >/dev/null 2>&1; then
  MISSING_PKGS=()
  command -v ffmpeg >/dev/null 2>&1 || MISSING_PKGS+=(ffmpeg)
  command -v curl >/dev/null 2>&1 || MISSING_PKGS+=(curl)
  command -v espeak-ng >/dev/null 2>&1 || MISSING_PKGS+=(espeak-ng)
  command -v node >/dev/null 2>&1 || MISSING_PKGS+=(nodejs)
  if [ ! -f /usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf ]; then
    MISSING_PKGS+=(fonts-liberation fonts-dejavu-core fonts-freefont-ttf)
  fi
  if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
    if [ "$(id -u)" -eq 0 ]; then
      apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${MISSING_PKGS[@]}"
    elif command -v sudo >/dev/null 2>&1; then
      sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${MISSING_PKGS[@]}"
    else
      echo "WARN: Missing system packages (${MISSING_PKGS[*]}) and no root/sudo available." >&2
    fi
  fi
fi

# 2. Python dependencies
PY="${PYTHON_BIN:-python3}"
$PY -m pip install --quiet --upgrade pip
$PY -m pip install --quiet -r "$REPO_ROOT/requirements.txt"

# 3. Cache Kokoro ONNX TTS models (skipped if already present)
KOKORO_DIR="${KOKORO_CACHE_DIR:-$HOME/.cache/hyperframes/tts}"
MODEL_FILE="$KOKORO_DIR/models/kokoro-v1.0.onnx"
VOICES_FILE="$KOKORO_DIR/voices/voices-v1.0.bin"
mkdir -p "$KOKORO_DIR/models" "$KOKORO_DIR/voices"

if [ ! -f "$MODEL_FILE" ]; then
  echo "Downloading kokoro-v1.0.onnx..."
  curl -fsSL -o "$MODEL_FILE" \
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
fi
if [ ! -f "$VOICES_FILE" ]; then
  echo "Downloading voices-v1.0.bin..."
  curl -fsSL -o "$VOICES_FILE" \
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
fi

# 4. Materialize gitignored YouTube credentials from environment variables (raw or base64)
mkdir -p "$REPO_ROOT/config" "$REPO_ROOT/output" "$REPO_ROOT/work"
$PY - <<'PY'
import base64
import os
from pathlib import Path

root = Path("config")
mapping = {
    "YOUTUBE_CLIENT_SECRET_JSON": root / "client_secret.json",
    "YOUTUBE_TOKEN_JSON": root / "token.json",
    "YOUTUBE_COOKIES_TXT": root / "cookies.txt",
}

for env_name, dest in mapping.items():
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        continue
    if raw.startswith("{") or "# Netscape" in raw or "\t" in raw:
        data = raw.encode("utf-8")
    else:
        try:
            data = base64.b64decode(raw)
        except Exception:
            data = raw.encode("utf-8")
    dest.write_bytes(data)
    os.chmod(dest, 0o600)
    print(f"Configured {dest} from {env_name}")
PY

echo "Remote environment ready."
