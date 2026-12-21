"""Extract word-level timestamps using faster-whisper with FFmpeg 16kHz audio decoding."""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

_MODEL = None


def get_model(size: str = "tiny.en") -> WhisperModel:
    global _MODEL
    if _MODEL is None:
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                _MODEL = WhisperModel(size, device="cpu", compute_type="int8")
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 3:
                    time.sleep(2 * attempt)
        if _MODEL is None and last_exc is not None:
            raise last_exc
    return _MODEL


def _decode_16k_mono(media_path: str | Path) -> np.ndarray:
    """Decode any audio/video file to 16kHz mono float32 numpy array using ffmpeg."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_wav = Path(tmp.name)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(media_path), "-vn", "-ac", "1", "-ar", "16000", str(tmp_wav)],
            check=True,
        )
        audio, _ = sf.read(str(tmp_wav), dtype="float32")
        if audio.ndim > 1:
            audio = np.mean(audio, axis=1)
        return np.ascontiguousarray(audio, dtype=np.float32)
    finally:
        tmp_wav.unlink(missing_ok=True)


def transcribe_words(media_path: str | Path, model_size: str = "tiny.en") -> dict:
    model = get_model(model_size)
    audio = _decode_16k_mono(media_path)
    if len(audio) < 1600:
        return {"language": "en", "duration": 0.0, "text": "", "words": []}

    def _run_pass(use_vad: bool) -> tuple[list[dict], list[str], object]:
        segments, info = model.transcribe(audio, word_timestamps=True, vad_filter=use_vad)
        words_out: list[dict] = []
        full_text_out: list[str] = []
        for seg in segments:
            full_text_out.append(seg.text.strip())
            for w in seg.words or []:
                tok = w.word.strip()
                if tok:
                    words_out.append({
                        "word": tok,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                    })
        return words_out, full_text_out, info

    words, full_text, info = _run_pass(use_vad=True)
    if not words and len(audio) >= 4800:
        # VAD can aggressively strip fast/short synthetic speech; retry without VAD
        words, full_text, info = _run_pass(use_vad=False)

    return {
        "language": info.language,
        "duration": round(float(info.duration), 3),
        "text": " ".join(full_text).strip(),
        "words": words,
    }


def group_caption_beats(words: list[dict], max_words: int = 3, max_gap: float = 0.45) -> list[dict]:
    """Group word timestamps into punchy 1-3 word viral caption beats."""
    if not words:
        return []
    beats = []
    cur = []
    for w in words:
        if cur and (
            len(cur) >= max_words
            or (w["start"] - cur[-1]["end"]) > max_gap
            or cur[-1]["word"].endswith((".", "!", "?"))
        ):
            beats.append({
                "text": " ".join(x["word"] for x in cur).upper(),
                "start": cur[0]["start"],
                "end": cur[-1]["end"],
                "words": cur,
            })
            cur = []
        cur.append(w)
    if cur:
        beats.append({
            "text": " ".join(x["word"] for x in cur).upper(),
            "start": cur[0]["start"],
            "end": cur[-1]["end"],
            "words": cur,
        })
    return beats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("media", help="Audio or video file path")
    parser.add_argument("--out", help="Optional output JSON path")
    parser.add_argument("--model", default="tiny.en")
    args = parser.parse_args()

    res = transcribe_words(args.media, args.model)
    res["beats"] = group_caption_beats(res["words"])
    txt = json.dumps(res, indent=2)
    if args.out:
        Path(args.out).write_text(txt, encoding="utf-8")
    else:
        print(txt)
