"""Search and download targeted YouTube clip segments via yt_dlp Python API."""
import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import download_range_func

ROOT = Path(__file__).resolve().parent.parent
HISTORY_PATH = ROOT / "config" / "history.json"
COOKIES_PATH = ROOT / "config" / "cookies.txt"


def _auth_opts() -> dict[str, Any]:
    """Return yt_dlp authentication and Node.js EJS solver options."""
    opts: dict[str, Any] = {
        "js_runtimes": {"node": {}},
        "remote_components": ["ejs:github"],
    }
    if COOKIES_PATH.exists():
        opts["cookiefile"] = str(COOKIES_PATH)
    else:
        browser = os.environ.get("YT_COOKIES_BROWSER", "brave").strip()
        if browser:
            opts["cookiesfrombrowser"] = (browser,)
    return opts


def load_history() -> dict[str, Any]:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    return {"used_video_ids": [], "jobs": []}


def save_history(data: dict[str, Any]) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _clean_vtt(vtt_text: str) -> list[dict[str, Any]]:
    """Parse VTT cues into [{start, end, text}] with deduplicated lines."""
    cues = []
    blocks = re.split(r"\r?\n\r?\n", vtt_text)
    ts_re = re.compile(r"(\d{2}:\d{2}:\d{2}\.\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2}\.\d{3})")

    def to_sec(ts: str) -> float:
        h, m, s = ts.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    seen_last = ""
    for block in blocks:
        m = ts_re.search(block)
        if not m:
            continue
        start, end = to_sec(m.group(1)), to_sec(m.group(2))
        lines = [
            re.sub(r"<[^>]+>", "", ln).strip()
            for ln in block.splitlines()[1:]
            if "-->" not in ln and ln.strip()
        ]
        txt = " ".join(lines).strip()
        if not txt or txt == seen_last:
            continue
        seen_last = txt
        cues.append({"start": round(start, 2), "end": round(end, 2), "text": txt})
    return cues


def search_candidates(query: str, max_results: int = 8, max_duration: int = 900) -> list[dict[str, Any]]:
    """Return lightweight YouTube search results filtered by duration and unused history."""
    history = load_history()
    used = set(history.get("used_video_ids", []))

    ydl_opts = {
        **_auth_opts(),
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
    }
    candidates = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{max_results}:{query}", download=False)
        for entry in info.get("entries", []) or []:
            vid = entry.get("id")
            dur = entry.get("duration") or 0
            if not vid or vid in used:
                continue
            if dur and dur > max_duration:
                continue
            candidates.append({
                "id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": entry.get("title", ""),
                "duration": dur,
                "channel": entry.get("channel") or entry.get("uploader") or "",
                "view_count": entry.get("view_count") or 0,
            })
    return candidates


def pick_best_window(info: dict[str, Any], clip_dur: float = 5.0) -> tuple[float, float]:
    """Pick the highest-replay heatmap window, or an energetic mid-start slice."""
    total_dur = float(info.get("duration") or 15.0)
    if total_dur <= clip_dur + 0.5:
        return 0.0, round(total_dur, 2)

    heatmap = info.get("heatmap") or []
    if heatmap:
        best = max(heatmap, key=lambda h: h.get("value", 0.0))
        center = (float(best.get("start_time", 0)) + float(best.get("end_time", 0))) / 2.0
        start = max(0.0, min(total_dur - clip_dur, center - clip_dur * 0.4))
        return round(start, 2), round(start + clip_dur, 2)

    # For Shorts (<65s), start near 0.5s; for longer videos, jump past typical 3s intro
    start = 0.0 if total_dur <= 25.0 else min(4.0, max(0.0, total_dur * 0.15))
    return round(start, 2), round(min(total_dur, start + clip_dur), 2)


def download_clip(
    query_or_url: str,
    out_path: Path,
    clip_dur: float = 6.0,
    start_sec: float | None = None,
    prefer_short: bool = True,
) -> dict[str, Any]:
    """Search (if not URL) and download a targeted MP4 clip segment."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    url = query_or_url
    if not query_or_url.startswith("http"):
        cands = search_candidates(query_or_url, max_results=10, max_duration=300 if prefer_short else 1200)
        if not cands:
            cands = search_candidates(query_or_url, max_results=10, max_duration=1800)
        if not cands:
            raise RuntimeError(f"No YouTube results found for query: {query_or_url}")
        # Prefer Shorts/short punchy clips (5s-90s) with higher views
        cands.sort(key=lambda c: (0 if 8 <= (c["duration"] or 0) <= 90 else 1, -(c["view_count"] or 0)))
        url = cands[0]["url"]

    probe_opts = {
        **_auth_opts(),
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["en"],
    }
    with yt_dlp.YoutubeDL(probe_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if start_sec is None:
        s, e = pick_best_window(info, clip_dur=clip_dur)
    else:
        total_dur = float(info.get("duration") or (start_sec + clip_dur))
        s = max(0.0, start_sec)
        e = min(total_dur, s + clip_dur)

    stem = out_path.with_suffix("")
    dl_opts = {
        **_auth_opts(),
        "quiet": True,
        "no_warnings": True,
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(stem) + ".%(ext)s",
        "download_ranges": download_range_func(None, [(s, e)]),
        "force_keyframes_at_cuts": True,
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(dl_opts) as ydl:
        ydl.download([url])

    final_mp4 = stem.with_suffix(".mp4")
    if not final_mp4.exists():
        # Handle fallback extension if container differed
        matches = list(out_path.parent.glob(stem.name + ".*"))
        if matches:
            final_mp4 = matches[0]

    return {
        "video_id": info.get("id"),
        "url": url,
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "start_sec": s,
        "end_sec": e,
        "duration": round(e - s, 2),
        "path": str(final_mp4),
    }


def mark_used(video_ids: list[str], job_info: dict[str, Any] | None = None) -> None:
    history = load_history()
    existing = set(history.get("used_video_ids", []))
    for vid in video_ids:
        if vid:
            existing.add(vid)
    history["used_video_ids"] = list(existing)[-500:]
    if job_info:
        history.setdefault("jobs", []).append(job_info)
        history["jobs"] = history["jobs"][-200:]
    save_history(history)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("query_or_url", help="YouTube search query or direct video/Shorts URL")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--dur", type=float, default=6.0, help="Segment duration in seconds")
    parser.add_argument("--start", type=float, default=None, help="Optional explicit start timestamp (sec)")
    args = parser.parse_args()

    meta = download_clip(args.query_or_url, Path(args.out), clip_dur=args.dur, start_sec=args.start)
    print(json.dumps(meta, indent=2))
