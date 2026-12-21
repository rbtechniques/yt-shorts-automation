"""Extract word-level timestamps using faster-whisper with FFmpeg 16kHz audio decoding."""
import argparse
import difflib
import json
import os
import re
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


def _normalize_word(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def _tokenize_script(script_text: str) -> list[str]:
    cleaned = re.sub(r"[—–]|--+", " ", script_text)
    return [tok for tok in cleaned.split() if _normalize_word(tok)]


def _span_tokens(tokens: list[str], t_start: float, t_end: float) -> list[tuple[float, float]]:
    if not tokens:
        return []
    span = max(0.0, t_end - t_start)
    weights = [max(len(_normalize_word(t)), 1) for t in tokens]
    total_w = float(sum(weights))
    out: list[tuple[float, float]] = []
    cur = t_start
    for i, w in enumerate(weights):
        nxt = t_end if i == len(weights) - 1 else cur + span * (w / total_w)
        out.append((cur, nxt))
        cur = nxt
    return out


def _finalize_aligned_words(
    script_tokens: list[str],
    assigned: list[tuple[float, float] | None],
    audio_dur: float | None = None,
    min_dur: float = 0.04,
) -> list[dict]:
    max_t = float(audio_dur) if audio_dur is not None and audio_dur > 0 else None
    max_t_r = round(max_t, 3) if max_t is not None else None
    out: list[dict] = []
    prev_start = 0.0
    for tok, span in zip(script_tokens, assigned):
        s, e = span if span is not None else (prev_start, prev_start + min_dur)
        s = max(0.0, float(s), prev_start)
        if max_t is not None:
            s = min(s, max_t)
        e = max(float(e), s + min_dur)
        if max_t is not None:
            e = min(e, max_t)
            if e < s:
                e = s
        s_r = max(round(s, 3), prev_start)
        if max_t_r is not None:
            s_r = min(s_r, max_t_r)
            min_e_r = round(min(s_r + min_dur, max_t_r), 3)
            e_r = min(max(round(e, 3), min_e_r), max_t_r)
        else:
            e_r = max(round(e, 3), round(s_r + min_dur, 3))
        out.append({"word": tok, "start": s_r, "end": e_r})
        prev_start = s_r
    return out


def align_script_words(
    script_text: str,
    whisper_words: list[dict],
    audio_dur: float | None = None,
) -> list[dict]:
    """Align ground-truth script tokens onto Whisper word timestamps to fix ASR misspellings."""
    script_tokens = _tokenize_script(script_text)
    if not script_tokens:
        return []

    valid_whisper: list[tuple[str, float, float]] = []
    for w in whisper_words or []:
        tok = str(w.get("word", "")).strip()
        norm = _normalize_word(tok)
        if not norm:
            continue
        ws = float(w.get("start", 0.0))
        we = float(w.get("end", ws))
        if we < ws:
            we = ws
        valid_whisper.append((norm, ws, we))

    if not valid_whisper:
        if audio_dur is not None and audio_dur > 0:
            dur = float(audio_dur)
            n = len(script_tokens)
            step = dur / n
            assigned = [(i * step, (i + 1) * step) for i in range(n)]
            return _finalize_aligned_words(script_tokens, assigned, audio_dur=dur)
        return []

    norm_script = [_normalize_word(t) for t in script_tokens]
    norm_whisper = [w[0] for w in valid_whisper]
    matcher = difflib.SequenceMatcher(None, norm_script, norm_whisper, autojunk=False)
    assigned: list[tuple[float, float] | None] = [None] * len(script_tokens)

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                _, ws, we = valid_whisper[j1 + offset]
                assigned[i1 + offset] = (ws, we)
        elif tag == "replace":
            t_start = valid_whisper[j1][1]
            t_end = max(valid_whisper[j2 - 1][2], t_start)
            spans = _span_tokens(script_tokens[i1:i2], t_start, t_end)
            for offset, span in enumerate(spans):
                assigned[i1 + offset] = span
        # "insert" tokens stay None for interpolation below; "delete" (hallucinations) are ignored.

    n = len(script_tokens)
    max_t = float(audio_dur) if audio_dur is not None and audio_dur > 0 else None
    i = 0
    while i < n:
        if assigned[i] is not None:
            i += 1
            continue
        run_start = i
        while i < n and assigned[i] is None:
            i += 1
        run_end = i

        left_end = assigned[run_start - 1][1] if run_start > 0 and assigned[run_start - 1] is not None else 0.0
        if run_end < n and assigned[run_end] is not None:
            right_start = assigned[run_end][0]
        elif max_t is not None:
            right_start = max(left_end, max_t)
        else:
            right_start = left_end + 0.25 * (run_end - run_start)

        if max_t is not None:
            left_end = min(max(0.0, left_end), max_t)
            right_start = min(max(left_end, right_start), max_t)
        else:
            left_end = max(0.0, left_end)
            right_start = max(left_end, right_start)

        spans = _span_tokens(script_tokens[run_start:run_end], left_end, right_start)
        for offset, span in enumerate(spans):
            assigned[run_start + offset] = span

    return _finalize_aligned_words(script_tokens, assigned, audio_dur=audio_dur)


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
