"""Local zero-cost Kokoro TTS generator using HyperFrames cached ONNX models."""
import argparse
import inspect
import os
import shutil
import tempfile
from pathlib import Path

import kokoro_onnx
import numpy as np
import soundfile as sf

CACHE_ROOT = Path(os.environ.get("KOKORO_CACHE_DIR") or (Path.home() / ".cache" / "hyperframes" / "tts"))
MODEL_PATH = str(CACHE_ROOT / "models" / "kokoro-v1.0.onnx")
VOICES_PATH = str(CACHE_ROOT / "voices" / "voices-v1.0.bin")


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


def synthesize(text: str, out_wav: str | Path, voice: str = "am_michael", speed: float = 1.2) -> float:
    global _KOKORO
    if _KOKORO is None:
        if not Path(MODEL_PATH).exists() or not Path(VOICES_PATH).exists():
            raise FileNotFoundError(
                f"Kokoro TTS assets missing under {CACHE_ROOT}. "
                "Run 'bash env-setup.sh' (or set KOKORO_CACHE_DIR) to download kokoro-v1.0.onnx and voices-v1.0.bin."
            )
        _KOKORO = kokoro_onnx.Kokoro(MODEL_PATH, VOICES_PATH, **_espeak_config())
    samples, sr = _KOKORO.create(text.strip(), voice=voice, speed=speed, lang="en-us")
    out_path = Path(out_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), np.asarray(samples, dtype=np.float32), sr)
    return round(len(samples) / sr, 3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("text")
    parser.add_argument("--out", required=True)
    parser.add_argument("--voice", default="am_michael")
    parser.add_argument("--speed", type=float, default=1.2)
    args = parser.parse_args()
    dur = synthesize(args.text, args.out, args.voice, args.speed)
    print(f"Generated {args.out} ({dur}s)")
