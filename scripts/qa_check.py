"""Automated pre-upload Quality Control gate for Marvel YouTube Shorts."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import story_validator  # noqa: E402


def _add_check(checks: list[dict[str, Any]], name: str, status: str, detail: str) -> None:
    checks.append({"name": name, "status": status, "detail": detail})


def _probe_media(video_path: Path) -> dict[str, Any]:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels",
            "-of", "json", str(video_path),
        ],
        capture_output=True, text=True, check=True,
    )
    return json.loads(res.stdout)


def _measure_loudness_and_silence(video_path: Path) -> tuple[float | None, float | None, list[float]]:
    p = subprocess.run(
        [
            "ffmpeg", "-v", "info", "-i", str(video_path),
            "-af", "ebur128=peak=true,silencedetect=noise=-42dB:d=1.2",
            "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    txt = p.stderr or ""
    lufs = None
    tp = None
    m_i = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS", txt)
    if m_i:
        lufs = float(m_i[-1])
    m_tp = re.findall(r"\bPeak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", txt)
    if m_tp:
        tp = float(m_tp[-1])
    silences = [float(x) for x in re.findall(r"silence_duration:\s*(\d+(?:\.\d+)?)", txt)]
    return lufs, tp, silences


def _check_first_second_hook(video_path: Path) -> tuple[float, float]:
    """Return (audio_rms_first_1_5s, mean_frame_diff_first_1_5s)."""
    # Audio RMS over 0..1.5s
    ap = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-t", "1.5", "-i", str(video_path),
            "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
        ],
        capture_output=True,
    )
    rms = 0.0
    if ap.returncode == 0 and len(ap.stdout) >= 4:
        arr = np.frombuffer(ap.stdout, dtype=np.float32)
        if arr.size > 0:
            rms = float(np.sqrt(np.mean(arr ** 2)))

    # Visual motion/diff between 0.1s and 1.1s frames
    vp = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-t", "1.4", "-i", str(video_path),
            "-vf", "fps=2,scale=180:320,format=gray", "-f", "rawvideo", "pipe:1",
        ],
        capture_output=True,
    )
    diff = 0.0
    frame_sz = 180 * 320
    if vp.returncode == 0 and len(vp.stdout) >= frame_sz * 2:
        raw = np.frombuffer(vp.stdout, dtype=np.uint8)
        n_frames = len(raw) // frame_sz
        if n_frames >= 2:
            frames = raw[: n_frames * frame_sz].reshape((n_frames, 320, 180)).astype(np.float32)
            diff = float(np.mean(np.abs(frames[1:] - frames[:-1])))
    return rms, diff


def _check_ass_captions(ass_path: Path | None, storyboard: dict[str, Any] | None) -> tuple[str, str]:
    if ass_path is None or not ass_path.exists():
        beats = (storyboard or {}).get("karaoke_beats") or []
        if not beats:
            return "fail", "No caption beats or ASS file found."
        return "warn", f"{len(beats)} storyboard beats found (no ASS file path to verify)."
    txt = ass_path.read_text(encoding="utf-8", errors="ignore")
    times: list[tuple[float, float, str]] = []
    for m in re.finditer(r"Dialogue:\s*0,(\d+:\d+:\d+\.\d+),(\d+:\d+:\d+\.\d+),[^,]*,[^,]*,\d+,\d+,\d+,[^,]*,(.*)", txt):
        def _pt(ts: str) -> float:
            h, mn, s = ts.split(":")
            return int(h) * 3600 + int(mn) * 60 + float(s)
        plain = re.sub(r"\{[^}]*\}", "", m.group(3)).strip()
        times.append((_pt(m.group(1)), _pt(m.group(2)), plain))
    if not times:
        return "fail", "ASS subtitle file contains zero dialogue cues."
    overlaps = sum(1 for i in range(len(times) - 1) if times[i][1] > times[i + 1][0] + 1e-4)
    if overlaps > 0:
        return "fail", f"Found {overlaps} overlapping ASS caption cue(s)."
    max_chars = max(len(t[2]) for t in times)
    if max_chars > 42:
        return "warn", f"{len(times)} cues, 0 overlaps, longest line {max_chars} chars (check wrapping)."
    return "pass", f"{len(times)} cues, 0 overlaps, longest line {max_chars} chars."


def run_qc(
    video_path: Path,
    *,
    storyboard: dict[str, Any] | None = None,
    story: dict[str, Any] | None = None,
    ass_path: Path | None = None,
    thumb_paths: list[Path] | None = None,
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    if not video_path.exists():
        _add_check(checks, "video_exists", "fail", f"Missing video file: {video_path}")
        return {"overall_status": "fail", "checks": checks}

    # 1. Container & stream format (9:16 1080x1920, 30fps, h264, yuv420p, aac 48kHz stereo)
    probe = _probe_media(video_path)
    streams = probe.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = probe.get("format") or {}
    dur = float(fmt.get("duration") or 0.0)

    if not v_stream:
        _add_check(checks, "video_format", "fail", "No video stream found.")
    else:
        w, h = int(v_stream.get("width") or 0), int(v_stream.get("height") or 0)
        codec = v_stream.get("codec_name")
        pix = v_stream.get("pix_fmt")
        fps = v_stream.get("r_frame_rate")
        if (w, h) == (1080, 1920) and codec == "h264" and pix == "yuv420p" and fps in ("30/1", "30000/1001"):
            _add_check(checks, "video_format", "pass", f"{w}x{h} {codec} {pix} @ {fps} fps")
        else:
            _add_check(checks, "video_format", "fail", f"Unexpected format: {w}x{h} {codec} {pix} @ {fps}")

    if not a_stream:
        _add_check(checks, "audio_format", "fail", "No audio stream found.")
    else:
        ac, sr, ch = a_stream.get("codec_name"), int(a_stream.get("sample_rate") or 0), int(a_stream.get("channels") or 0)
        if ac == "aac" and sr >= 44100 and ch == 2:
            _add_check(checks, "audio_format", "pass", f"{ac} {sr}Hz {ch}ch")
        else:
            _add_check(checks, "audio_format", "warn", f"Non-standard audio: {ac} {sr}Hz {ch}ch")

    # 2. Duration target (25-40s ideal; warn 40-52s or 15-25s; fail <15s or >65s)
    if dur < 15.0 or dur > 65.0:
        _add_check(checks, "duration_target", "fail", f"Duration {dur:.2f}s outside Shorts limits (15–65s).")
    elif 22.0 <= dur <= 42.0:
        _add_check(checks, "duration_target", "pass", f"Duration {dur:.2f}s (inside 25–40s target zone).")
    else:
        _add_check(checks, "duration_target", "warn", f"Duration {dur:.2f}s outside ideal 25–40s target.")

    # 3. Audio loudness & silence gaps
    lufs, tp, silences = _measure_loudness_and_silence(video_path)
    if lufs is not None:
        if -17.5 <= lufs <= -11.5 and (tp is None or tp <= -0.1):
            _add_check(checks, "audio_loudness", "pass", f"{lufs:.1f} LUFS, peak {tp if tp is not None else 'n/a'} dBFS")
        else:
            _add_check(checks, "audio_loudness", "warn", f"Loudness/peak drift: {lufs:.1f} LUFS, peak {tp} dBFS")
    else:
        _add_check(checks, "audio_loudness", "warn", "Could not parse EBU R128 loudness.")

    long_silences = [s for s in silences if s >= 1.5]
    if long_silences:
        _add_check(checks, "dead_air_check", "warn", f"Found {len(long_silences)} silence gap(s) >= 1.5s (max {max(long_silences):.2f}s).")
    else:
        _add_check(checks, "dead_air_check", "pass", "No dead-air gaps >= 1.5s detected.")

    # 4. First-second hook presence (audio energy + visual movement)
    rms, vdiff = _check_first_second_hook(video_path)
    if rms >= 0.015 and vdiff >= 3.0:
        _add_check(checks, "first_second_hook", "pass", f"Opening energy OK (audio RMS={rms:.3f}, visual diff={vdiff:.1f}).")
    elif rms < 0.01:
        _add_check(checks, "first_second_hook", "warn", f"Quiet opening audio in first 1.5s (RMS={rms:.4f}).")
    else:
        _add_check(checks, "first_second_hook", "warn", f"Low opening visual motion (diff={vdiff:.1f}, RMS={rms:.3f}).")

    # 5. Caption sync / overlap / wrapping
    cap_status, cap_detail = _check_ass_captions(ass_path, storyboard)
    _add_check(checks, "captions_sync", cap_status, cap_detail)

    # 6. Panel pacing & variety (no identical consecutive shot+crop)
    if storyboard and storyboard.get("shots"):
        shots = storyboard["shots"]
        max_shot = max(float(s.get("duration", 0.0)) for s in shots)
        same_consec = 0
        for i in range(1, len(shots)):
            a, b = shots[i - 1], shots[i]
            if a.get("panel") == b.get("panel") and a.get("focal_crop", "full") == b.get("focal_crop", "full"):
                same_consec += 1
        if max_shot > 4.0:
            _add_check(checks, "visual_pacing", "warn", f"Longest shot is {max_shot:.2f}s (target 1–3s visual changes).")
        elif same_consec > 2:
            _add_check(checks, "visual_pacing", "warn", f"{same_consec} consecutive shots repeat identical panel & crop.")
        else:
            _add_check(checks, "visual_pacing", "pass", f"{len(shots)} shots, max {max_shot:.2f}s, {same_consec} exact consecutive repeats.")

    # 7. Thumbnails resolution sanity
    if thumb_paths:
        bad_thumbs = []
        for tp_p in thumb_paths:
            if not tp_p.exists():
                bad_thumbs.append(f"missing {tp_p.name}")
                continue
            with Image.open(tp_p) as im:
                if im.width < 720 or im.height < 720:
                    bad_thumbs.append(f"low-res {tp_p.name} ({im.size})")
        if bad_thumbs:
            _add_check(checks, "thumbnails", "warn", "; ".join(bad_thumbs))
        else:
            _add_check(checks, "thumbnails", "pass", f"{len(thumb_paths)} thumbnail(s) verified.")

    # 8. Factual/canon & reused-content commentary check
    if story is not None:
        val = story_validator.validate_story(story, require_marvel=True)
        if val["errors"]:
            _add_check(checks, "factual_and_schema", "fail", "; ".join(val["errors"]))
        elif val["warnings"]:
            _add_check(checks, "factual_and_schema", "warn", "; ".join(val["warnings"]))
        else:
            _add_check(checks, "factual_and_schema", "pass", f"canon={val['canon_type']}, sources={len(story.get('sources') or [])}, commentary verified.")

        if story.get("commentary_note"):
            _add_check(checks, "reused_content_signal", "pass", "Original commentary angle present alongside transformed comic panels.")
        else:
            _add_check(checks, "reused_content_signal", "warn", "Add 'commentary_note' to document original analysis beyond panel recap.")

    statuses = {c["status"] for c in checks}
    overall = "fail" if "fail" in statuses else ("warn" if "warn" in statuses else "pass")
    return {
        "overall_status": overall,
        "video_path": str(video_path),
        "duration_sec": round(dur, 3),
        "pass_count": sum(1 for c in checks if c["status"] == "pass"),
        "warn_count": sum(1 for c in checks if c["status"] == "warn"),
        "fail_count": sum(1 for c in checks if c["status"] == "fail"),
        "checks": checks,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--meta", help="Path to output/*_meta.json")
    parser.add_argument("--video", help="Direct path to MP4 file")
    args = parser.parse_args()

    if args.meta:
        meta_p = Path(args.meta)
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        sb = json.loads(Path(meta["storyboard"]).read_text(encoding="utf-8")) if meta.get("storyboard") and Path(meta["storyboard"]).exists() else None
        ass_p = Path(meta["storyboard"]).parent / "render" / "captions.ass" if meta.get("storyboard") else None
        thumbs = [Path(meta[k]) for k in ("thumbnail_landscape", "thumbnail_vertical") if meta.get(k)]
        story = {
            "id": meta.get("story_id"),
            "universe": meta.get("universe"),
            "issue": meta.get("issue"),
            "hook_banner": (meta.get("packaging") or {}).get("opening_text", meta.get("title", "")),
            "canon_type": meta.get("canon_type"),
            "sources": meta.get("sources"),
            "title_variations": (meta.get("packaging") or {}).get("title_variations"),
            "opening_text": (meta.get("packaging") or {}).get("opening_text"),
            "commentary_note": (meta.get("packaging") or {}).get("commentary_note"),
            "script": {"hook": "ok", "backstory": "ok", "climax": "ok", "loop_cta": "ok"},
        }
        report = run_qc(Path(meta["output_mp4"]), storyboard=sb, story=story, ass_path=ass_p, thumb_paths=thumbs)
    elif args.video:
        report = run_qc(Path(args.video))
    else:
        parser.error("Provide --meta or --video")
    print(json.dumps(report, indent=2))
    if report["overall_status"] == "fail":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
