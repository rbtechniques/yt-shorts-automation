"""Local zero-cost Kokoro TTS generator using HyperFrames cached ONNX models."""
import argparse
import inspect
import os
import shutil
import sys
import tempfile
from pathlib import Path

import kokoro_onnx
import numpy as np
import soundfile as sf

CACHE_ROOT = Path(os.environ.get("KOKORO_CACHE_DIR") or (Path.home() / ".cache" / "hyperframes" / "tts"))
MODEL_PATH = str(CACHE_ROOT / "models" / "kokoro-v1.0.onnx")
VOICES_PATH = str(CACHE_ROOT / "voices" / "voices-v1.0.bin")

DEFAULT_VOICE = "af_heart"
VOICE_ALIASES = {
    "am_heart": "af_heart",
}


def _espeak_config():
    if os.name != "nt" or "espeak_config" not in inspect.signature(kokoro_onnx.Kokoro.__init__).parameters:
        return {}
    import espeakng_loader
    from kokoro_onnx.config import EspeakConfig

    source = espeakng_loader.get_data_path()
    if len(source) < 200:
        return {}
    target = os.path.join(tempfile.gettempdir(), "hyperframes-espeak-ng-data")
    if not os.path.isdir(target):
        staging = f"{target}.{os.getpid()}"
        shutil.copytree(source, staging)
        try:
            os.rename(staging, target)
        except OSError:
            shutil.rmtree(staging, ignore_errors=True)
    return {"espeak_config": EspeakConfig(data_path=target)}


_KOKORO = None


def _ensure_models() -> None:
    model_p = Path(MODEL_PATH)
    voices_p = Path(VOICES_PATH)
    if not model_p.exists() or model_p.stat().st_size < 50_000_000:
        raise FileNotFoundError(
            f"Kokoro model missing or truncated at {model_p}. "
            "Run 'bash env-setup.sh' (or set KOKORO_CACHE_DIR) to download kokoro-v1.0.onnx."
        )
    if not voices_p.exists() or voices_p.stat().st_size < 1_000_000:
        raise FileNotFoundError(
            f"Kokoro voices missing or truncated at {voices_p}. "
            "Run 'bash env-setup.sh' (or set KOKORO_CACHE_DIR) to download voices-v1.0.bin."
        )


def _resolve_voice(kokoro: kokoro_onnx.Kokoro, requested: str) -> str:
    voice = (requested or DEFAULT_VOICE).strip()
    if voice in VOICE_ALIASES:
        mapped = VOICE_ALIASES[voice]
        print(f"WARN: Kokoro voice '{voice}' is invalid; using '{mapped}' instead.", file=sys.stderr, flush=True)
        voice = mapped
    try:
        available = set(kokoro.get_voices())
    except Exception:
        return voice
    if voice not in available:
        fallback = DEFAULT_VOICE if DEFAULT_VOICE in available else sorted(available)[0]
        print(f"WARN: Kokoro voice '{voice}' not found; falling back to '{fallback}'.", file=sys.stderr, flush=True)
        return fallback
    return voice


def synthesize(text: str, out_wav: str | Path, voice: str = DEFAULT_VOICE, speed: float = 1.2) -> float:
    global _KOKORO
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty TTS text.")
    if _KOKORO is None:
        _ensure_models()
        _KOKORO = kokoro_onnx.Kokoro(MODEL_PATH, VOICES_PATH, **_espeak_config())
    use_voice = _resolve_voice(_KOKORO, voice)
    samples, sr = _KOKORO.create(clean_text, voice=use_voice, speed=speed, lang="en-us")
    arr = np.asarray(samples, dtype=np.float32)
    if arr.size == 0 or not np.isfinite(arr).all():
        raise RuntimeError(f"Kokoro TTS returned empty or invalid audio for voice '{use_voice}'.")
    out_path = Path(out_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), arr, sr)
    return round(len(arr) / sr, 3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("text")
    parser.add_argument("--out", required=True)
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--speed", type=float, default=1.2)
    args = parser.parse_args()
    dur = synthesize(args.text, args.out, args.voice, args.speed)
    print(f"Generated {args.out} ({dur}s)")
