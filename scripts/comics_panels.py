"""Source and prepare crisp Marvel/DC comic panels from local folders/CBZ or YouTube comic scenes."""
import json
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import yt_dlp
from PIL import Image
from youtube_transcript_api import YouTubeTranscriptApi
from yt_dlp.utils import download_range_func

ROOT = Path(__file__).resolve().parent.parent
COMICS_DIR = ROOT / "assets" / "comics"
HISTORY_PATH = ROOT / "config" / "comics_history.json"
COOKIES_PATH = ROOT / "config" / "cookies.txt"

IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _auth_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "js_runtimes": {"node": {}},
        "remote_components": ["ejs:github"],
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
    }
    if COOKIES_PATH.exists():
        try:
            txt = COOKIES_PATH.read_text(encoding="utf-8", errors="ignore")
            if ("# Netscape" in txt or "\t" in txt) and len(txt.strip()) > 30:
                opts["cookiefile"] = str(COOKIES_PATH)
        except OSError:
            pass
    return opts


def load_comics_history() -> dict[str, Any]:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    return {"used_story_ids": [], "used_video_ids": [], "jobs": []}


def save_comics_history(data: dict[str, Any]) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(HISTORY_PATH)


def mark_story_used(story_id: str, video_ids: list[str], job_info: dict[str, Any]) -> None:
    hist = load_comics_history()
    s_ids = list(hist.get("used_story_ids", []))
    if story_id and story_id not in s_ids:
        s_ids.append(story_id)
    hist["used_story_ids"] = s_ids[-2000:]

    v_ids = list(hist.get("used_video_ids", []))
    v_seen = set(v_ids)
    for v in video_ids:
        if v and v not in v_seen:
            v_ids.append(v)
            v_seen.add(v)
    hist["used_video_ids"] = v_ids[-2000:]
    jobs = list(hist.get("jobs", []))
    if not any(j.get("job_id") == job_info.get("job_id") for j in jobs):
        jobs.append(job_info)
    hist["jobs"] = jobs[-500:]
    save_comics_history(hist)


def _trim_letterbox(img: Image.Image) -> Image.Image:
    """Trim dark/black pillarbox or letterbox bars around comic panels."""
    rgb = img.convert("RGB")
    arr = np.asarray(rgb)
    # Row/col mean brightness
    row_mean = arr.mean(axis=(1, 2))
    col_mean = arr.mean(axis=(0, 2))
    ys = np.where(row_mean > 14)[0]
    xs = np.where(col_mean > 14)[0]
    if len(ys) < 40 or len(xs) < 40:
        return rgb
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    if (y1 - y0) < rgb.height * 0.35 or (x1 - x0) < rgb.width * 0.35:
        return rgb
    return rgb.crop((x0, y0, x1, y1))


def _split_comic_page_if_tall(img: Image.Image, out_dir: Path, stem: str) -> list[Path]:
    """Split tall full comic-book pages into readable reading-order panel strips."""
    w, h = img.size
    saved: list[Path] = []
    if h > w * 1.25 and h >= 900:
        # Try detecting horizontal gutter bands (very bright white or very dark black rows)
        gray = np.asarray(img.convert("L"))
        row_std = gray.std(axis=1)
        row_mean = gray.mean(axis=1)
        gutter = (row_std < 8.0) & ((row_mean > 242) | (row_mean < 14))
        # Find 3 roughly equal bands snapped to nearest gutter when available
        cuts = [0]
        for frac in (0.33, 0.66):
            target = int(h * frac)
            lo = max(int(h * (frac - 0.08)), cuts[-1] + 150)
            hi = min(int(h * (frac + 0.08)), h - 150)
            cand = target
            if hi > lo:
                g_idx = np.where(gutter[lo:hi])[0]
                if len(g_idx) > 0:
                    cand = lo + int(g_idx[len(g_idx) // 2])
            cuts.append(cand)
        cuts.append(h)
        for i in range(len(cuts) - 1):
            crop = img.crop((0, cuts[i], w, cuts[i + 1]))
            p = out_dir / f"{stem}_p{i + 1:02d}.png"
            _trim_letterbox(crop).save(p)
            saved.append(p)
    else:
        p = out_dir / f"{stem}.png"
        _trim_letterbox(img).save(p)
        saved.append(p)
    return saved


def _load_local_panels(local_dir: Path, work_panels_dir: Path) -> list[Path]:
    """Load PNG/JPG/WEBP panels or unpack .cbz comic archives from local_dir."""
    if not local_dir.exists():
        return []

    extract_dir = work_panels_dir / "cbz_unpacked"
    for cbz in sorted(local_dir.glob("*.cbz")):
        extract_dir.mkdir(parents=True, exist_ok=True)
        base_resolved = extract_dir.resolve()
        with zipfile.ZipFile(cbz, "r") as zf:
            for member in sorted(zf.namelist()):
                if Path(member).suffix.lower() in IMG_EXTS and not member.startswith("__MACOSX"):
                    target = (extract_dir / member).resolve()
                    if base_resolved in target.parents:
                        zf.extract(member, extract_dir)

    raw_imgs: list[Path] = []
    for root_d in (local_dir, extract_dir):
        if root_d.exists():
            for p in sorted(root_d.rglob("*")):
                if p.is_file() and p.suffix.lower() in IMG_EXTS:
                    raw_imgs.append(p)

    out_panels: list[Path] = []
    work_panels_dir.mkdir(parents=True, exist_ok=True)
    for idx, img_p in enumerate(raw_imgs):
        try:
            with Image.open(img_p) as im:
                out_panels.extend(_split_comic_page_if_tall(im.convert("RGB"), work_panels_dir, f"local_{idx:03d}"))
        except Exception:
            continue
    return out_panels


def _find_transcript_windows(video_id: str, total_dur: float, hook_kw: list[str], back_kw: list[str]) -> tuple[tuple[float, float], tuple[float, float]]:
    """Locate backstory and climax time windows via YouTube transcript keywords."""
    back_win = (max(8.0, total_dur * 0.12), min(total_dur, max(8.0, total_dur * 0.12) + 28.0))
    climax_win = (max(0.0, total_dur * 0.55), min(total_dur, max(0.0, total_dur * 0.55) + 28.0))

    try:
        ytt = YouTubeTranscriptApi()
        transcript = ytt.fetch(video_id, languages=["en", "en-US", "en-GB"])
        entries = list(transcript)
    except Exception:
        return back_win, climax_win

    if not entries:
        return back_win, climax_win

    def score_window(keywords: list[str], prefer_earlier: bool) -> float | None:
        if not keywords:
            return None
        kws = [k.lower() for k in keywords]
        best_score = 0
        best_t = None
        for i, ent in enumerate(entries):
            t_start = float(getattr(ent, "start", ent.get("start", 0.0) if isinstance(ent, dict) else 0.0))
            if t_start < 4.0 or t_start > total_dur - 12.0:
                continue
            # Score a 25-second rolling transcript snippet
            chunk_txt = []
            for j in range(i, len(entries)):
                tj = float(getattr(entries[j], "start", entries[j].get("start", 0.0) if isinstance(entries[j], dict) else 0.0))
                if tj - t_start > 25.0:
                    break
                txt = getattr(entries[j], "text", entries[j].get("text", "") if isinstance(entries[j], dict) else "")
                chunk_txt.append(txt.lower())
            blob = " ".join(chunk_txt)
            sc = sum(1 for k in kws if re.search(r"\b" + re.escape(k) + r"\b", blob))
            if sc > best_score or (sc == best_score and sc > 0 and best_t is not None and ((t_start < best_t) if prefer_earlier else (t_start > best_t))):
                best_score = sc
                best_t = t_start
        return best_t

    b_t = score_window(back_kw, prefer_earlier=True)
    c_t = score_window(hook_kw, prefer_earlier=False)

    if b_t is not None:
        s = max(12.0 if total_dur > 70.0 else 5.0, b_t - 2.0)
        back_win = (round(s, 1), round(min(total_dur, s + 28.0), 1))
    if c_t is not None:
        max_end = (total_dur - 25.0) if total_dur > 70.0 else total_dur
        s = min(max(12.0 if total_dur > 70.0 else 5.0, c_t - 3.0), max(5.0, max_end - 22.0))
        climax_win = (round(s, 1), round(min(max_end, s + 28.0), 1))

    # Avoid exact overlap if possible
    if abs(back_win[0] - climax_win[0]) < 12.0 and total_dur > 60.0:
        s2 = min(total_dur - 25.0, back_win[1] + 6.0)
        climax_win = (round(s2, 1), round(min(total_dur, s2 + 28.0), 1))

    return back_win, climax_win


def _split_wide_gutter(img: Image.Image) -> list[Image.Image]:
    """If a wide frame has a dark/white center vertical gutter splitting 2 comic panels, split it cleanly."""
    if img.width < img.height * 1.35 or img.width < 800:
        return [img]
    arr = np.asarray(img.convert("L"), dtype=np.float32)
    col_mean = arr.mean(axis=0)
    col_std = arr.std(axis=0)
    mid_lo, mid_hi = int(img.width * 0.35), int(img.width * 0.65)
    gutter_cols = np.where((col_std[mid_lo:mid_hi] < 10.0) & ((col_mean[mid_lo:mid_hi] < 16.0) | (col_mean[mid_lo:mid_hi] > 242.0)))[0]
    if len(gutter_cols) < 18:
        return [img]
    g_start = mid_lo + int(gutter_cols[0])
    g_end = mid_lo + int(gutter_cols[-1])
    left = _trim_letterbox(img.crop((0, 0, g_start, img.height)))
    right = _trim_letterbox(img.crop((g_end + 1, 0, img.width, img.height)))
    out = [p for p in (left, right) if p.width >= 260 and p.height >= 220]
    return out if out else [img]


def _extract_distinct_frames(video_path: Path, out_dir: Path, prefix: str, target_count: int = 8) -> list[Path]:
    """Sample frames from video_path, trim letterboxing, split dual panels, filter blank/duplicate frames."""
    raw_dir = out_dir / f"_raw_{prefix}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    # Sample ~1.25 fps across the downloaded window
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(video_path),
            "-vf", "fps=1.25",
            "-q:v", "2",
            str(raw_dir / "f_%04d.jpg"),
        ],
        check=True,
    )

    kept: list[Path] = []
    prev_sig: np.ndarray | None = None
    out_dir.mkdir(parents=True, exist_ok=True)

    for fp in sorted(raw_dir.glob("f_*.jpg")):
        try:
            with Image.open(fp) as im:
                trimmed = _trim_letterbox(im)
                for candidate in _split_wide_gutter(trimmed):
                    if candidate.width < 280 or candidate.height < 220:
                        continue
                    arr = np.asarray(candidate, dtype=np.float32)
                    if float(arr.std()) < 22.0:
                        continue
                    sig = np.asarray(candidate.convert("L").resize((24, 24)), dtype=np.float32)
                    if prev_sig is not None:
                        diff = float(np.mean(np.abs(sig - prev_sig)))
                        if diff < 12.5:
                            continue
                    prev_sig = sig
                    out_p = out_dir / f"{prefix}_{len(kept):02d}.png"
                    candidate.save(out_p)
                    kept.append(out_p)
                    if len(kept) >= target_count:
                        return kept
        except Exception:
            continue
    return kept


def _wait_for_dns(host: str, max_wait: float = 30.0) -> None:
    import socket
    import time

    deadline = time.monotonic() + max_wait
    warned = False
    while True:
        try:
            socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            return
        except OSError:
            if time.monotonic() >= deadline:
                return
            if not warned:
                print(f"Waiting for DNS resolution ({host})...", flush=True)
                warned = True
            time.sleep(2.0)


def _search_comic_video(query: str, used_video_ids: set[str]) -> list[dict[str, Any]]:
    import time

    _wait_for_dns("www.youtube.com")
    ydl_opts = {
        **_auth_opts(),
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
    }
    info = None
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch10:{query}", download=False)
            break
        except Exception as exc:
            last_exc = exc
            if attempt < 3:
                print(f"WARN: YouTube search attempt {attempt}/3 failed ({exc}); retrying...", flush=True)
                time.sleep(3 * attempt)
                _wait_for_dns("www.youtube.com", max_wait=15.0)
    if info is None and last_exc is not None:
        raise last_exc
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        cands = []
        for e in info.get("entries", []) or []:
            vid = e.get("id")
            dur = e.get("duration") or 0
            if not vid or vid in used_video_ids:
                continue
            if dur and (dur < 20 or dur > 1800):
                continue
            title_l = (e.get("title") or "").lower()
            # Strongly prefer actual comic panels / comic dubs / panel-to-panel videos
            score = 0
            # Boost direct query keyword matches in title so character/arc accuracy wins
            q_words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) >= 4 and w not in ("comic", "comics", "panels", "panel", "story", "full", "complete", "comicstorian")]
            for qw in q_words:
                if qw in title_l:
                    score += 5
            for good, w in (
                ("panel to panel", 9),
                ("full story", 9),
                ("complete story", 9),
                ("comicstorian", 9),
                ("comic dub", 8),
                ("comic voice over", 8),
                ("motion comic", 8),
                ("comics explained", 4),
                ("comic panels", 7),
                ("comic", 4),
                ("panel", 4),
                ("issue", 3),
                ("year 1", 3),
                ("#", 2),
            ):
                if good in title_l:
                    score += w
            for bad, w in (
                ("ending scene", -10),
                ("fight scene", -8),
                ("movie", -10),
                ("animated", -7),
                ("cutscene", -10),
                ("gameplay", -10),
                ("trailer", -10),
                ("reaction", -8),
                ("review", -6),
                ("tier list", -8),
                ("ranking", -8),
                ("should not be", -6),
                ("homelander", -10),
                ("ps5", -10),
                ("ps4", -10),
                ("xbox", -10),
                ("walkthrough", -10),
                ("hindi", -12),
                ("urdu", -12),
                ("spanish", -12),
                ("explained", -6),
                ("breakdown", -6),
                ("interview", -10),
                ("documentary", -10),
                ("podcast", -10),
                ("discussion", -10),
                ("rant", -10),
                ("thoughts on", -8),
                ("opinion", -8),
                ("theory", -6),
                ("(2021)", -8),
                ("(2022)", -8),
                ("(2023)", -8),
            ):
                if bad in title_l:
                    score += w
            cands.append({
                "id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": e.get("title", ""),
                "duration": dur,
                "score": score,
                "views": e.get("view_count") or 0,
            })
        if not cands:
            # Allow reuse if query exhausted history
            for e in info.get("entries", []) or []:
                vid = e.get("id")
                dur = e.get("duration") or 0
                if vid and (not dur or 20 <= dur <= 1800):
                    cands.append({
                        "id": vid,
                        "url": f"https://www.youtube.com/watch?v={vid}",
                        "title": e.get("title", ""),
                        "duration": dur,
                        "score": 0,
                        "views": e.get("view_count") or 0,
                    })
        if not cands:
            raise RuntimeError(f"No suitable YouTube comic videos found for: {query}")
        cands.sort(key=lambda c: (-c["score"], -(c["views"])))
        return cands


def _download_panel_urls(panel_urls: list[str], panels_dir: Path) -> tuple[list[Path], list[str]]:
    import urllib.request
    from io import BytesIO

    raw_dir = panels_dir / "url_downloads"
    raw_dir.mkdir(parents=True, exist_ok=True)
    downloaded_urls: list[str] = []
    out_panels: list[Path] = []
    for idx, url in enumerate(panel_urls):
        try:
            req = urllib.request.Request(str(url), headers={"User-Agent": "Mozilla/5.0"})
            data = urllib.request.urlopen(req, timeout=20).read()
            with Image.open(BytesIO(data)) as im:
                rgb = im.convert("RGB")
                if rgb.width < 260 or rgb.height < 220:
                    continue
                out_panels.extend(_split_comic_page_if_tall(rgb, panels_dir, f"url_{idx:03d}"))
                downloaded_urls.append(str(url))
        except Exception as exc:
            print(f"WARN: Failed to download panel URL ({url}): {exc}", flush=True)
    return out_panels, downloaded_urls


def fetch_story_panels(story: dict[str, Any], work_dir: Path, custom_panels_dir: Path | None = None) -> dict[str, Any]:
    """Gather panels for hook, backstory, and climax from local folder/CBZ, YouTube, or fallback panel_urls."""
    panels_dir = work_dir / "panels"
    panels_dir.mkdir(parents=True, exist_ok=True)

    # 1. Local folder / CBZ priority
    local_dir = custom_panels_dir or (COMICS_DIR / story["id"])
    local_panels = _load_local_panels(local_dir, panels_dir)
    if len(local_panels) >= 4:
        # Expect local panels ordered chronologically or last panel = shock panel
        hook_panel = local_panels[-1]
        mid = max(2, len(local_panels) // 2)
        backstory_panels = local_panels[:mid]
        climax_panels = local_panels[mid:]
        return {
            "source_type": "local",
            "source_urls": [str(local_dir)],
            "video_ids": [],
            "hook_panel": str(hook_panel),
            "backstory_panels": [str(p) for p in backstory_panels],
            "climax_panels": [str(p) for p in climax_panels],
        }
    if custom_panels_dir is not None:
        raise RuntimeError(
            f"Explicit --panels-dir '{custom_panels_dir}' produced only {len(local_panels)} usable panel(s); need at least 4."
        )

    # 2. YouTube comic panel extraction (try top ranked candidates on 403/bot-check)
    hist = load_comics_history()
    used_vids = set(hist.get("used_video_ids", []))
    yt_url = story.get("youtube_url")
    last_exc: Exception | None = None
    candidates: list[dict[str, Any]] = []
    if yt_url:
        vid_match = re.search(r"(?:v=|shorts/|youtu\.be/)([A-Za-z0-9_-]{11})", yt_url)
        vid = vid_match.group(1) if vid_match else None
        candidates = [{"id": vid, "url": yt_url, "title": story["id"], "duration": 180}]
    else:
        try:
            candidates = _search_comic_video(story["youtube_query"], used_vids)[:5]
        except Exception as exc:
            last_exc = exc

    dl_video: Path | None = None
    cand: dict[str, Any] | None = None
    info: dict[str, Any] = {}
    vid = None
    back_win = (0.0, 0.0)
    climax_win = (0.0, 0.0)

    for cand_try in candidates:
        try:
            for stale in work_dir.glob("source_comic.*"):
                stale.unlink(missing_ok=True)
            probe_opts = {**_auth_opts(), "quiet": True, "no_warnings": True, "skip_download": True}
            with yt_dlp.YoutubeDL(probe_opts) as ydl:
                info_try = ydl.extract_info(cand_try["url"], download=False)
            total_dur = float(info_try.get("duration") or cand_try.get("duration") or 120.0)
            vid_try = info_try.get("id") or cand_try["id"]
            bw, cw = _find_transcript_windows(
                vid_try,
                total_dur,
                story.get("hook_keywords", []),
                story.get("backstory_keywords", []),
            )
            dl_target = work_dir / "source_comic.mp4"
            dl_opts = {
                **_auth_opts(),
                "quiet": True,
                "no_warnings": True,
                "format": "bestvideo[height<=1080][ext=mp4]/best[height<=1080][ext=mp4]/best",
                "merge_output_format": "mp4",
                "outtmpl": str(dl_target.with_suffix("")) + ".%(ext)s",
                "download_ranges": download_range_func(None, [bw, cw]),
                "force_keyframes_at_cuts": True,
                "overwrites": True,
            }
            with yt_dlp.YoutubeDL(dl_opts) as ydl:
                ydl.download([cand_try["url"]])

            picked = dl_target if dl_target.exists() else None
            if picked is None:
                matches = [
                    p for p in sorted(work_dir.glob("source_comic.*"))
                    if p.suffix.lower() not in (".part", ".ytdl", ".temp") and not p.name.endswith(".part")
                ]
                if matches:
                    picked = matches[0]
            if picked is None or picked.stat().st_size < 10_000:
                raise RuntimeError(f"Downloaded video missing or too small for {cand_try['url']}")
            cand, info, vid, back_win, climax_win, dl_video = cand_try, info_try, vid_try, bw, cw, picked
            break
        except Exception as exc:
            last_exc = exc
            print(f"WARN: YouTube candidate failed ({cand_try['url']}): {exc}", flush=True)
            continue

    if dl_video is None or cand is None:
        url_cands = [str(u) for u in story.get("panel_urls", []) if str(u).strip()]
        if url_cands:
            url_panels, used_urls = _download_panel_urls(url_cands, panels_dir)
            if len(url_panels) >= 4:
                hook_panel = url_panels[-1]
                mid = max(2, len(url_panels) // 2)
                return {
                    "source_type": "panel_urls",
                    "source_urls": used_urls,
                    "video_ids": [],
                    "hook_panel": str(hook_panel),
                    "backstory_panels": [str(p) for p in url_panels[:mid]],
                    "climax_panels": [str(p) for p in url_panels[mid:]],
                }
        raise RuntimeError(f"All YouTube candidates failed for '{story['id']}': {last_exc}")

    # Split extracted video roughly in half: first half = backstory, second half = climax
    probe_dur_res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(dl_video),
        ],
        capture_output=True, text=True, check=True,
    )
    seg_dur = float(probe_dur_res.stdout.strip() or 20.0)
    all_frames = _extract_distinct_frames(dl_video, panels_dir, "panel", target_count=14)
    if len(all_frames) < 4:
        # Relax sampling if scene had few cuts
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(dl_video), "-vf", "fps=2.0", "-q:v", "2", str(panels_dir / "fallback_%03d.png")],
            check=True,
        )
        all_frames = sorted(panels_dir.glob("fallback_*.png"))[:12]

    if not all_frames:
        raise RuntimeError(f"Could not extract usable comic panels from {cand['url']}")

    mid = max(1, len(all_frames) // 2)
    backstory_panels = all_frames[:mid]
    climax_panels = all_frames[mid:] if len(all_frames[mid:]) >= 2 else all_frames[-3:]
    # Pick the middle climax frame as the hook/thumbnail shock panel
    hook_panel = climax_panels[-1] if len(climax_panels) == 1 else climax_panels[len(climax_panels) // 2]

    return {
        "source_type": "youtube",
        "source_urls": [cand["url"]],
        "source_title": info.get("title") or cand.get("title"),
        "video_ids": [vid] if vid else [],
        "extracted_dur": round(seg_dur, 2),
        "windows": {"backstory": back_win, "climax": climax_win},
        "hook_panel": str(hook_panel),
        "backstory_panels": [str(p) for p in backstory_panels],
        "climax_panels": [str(p) for p in climax_panels],
    }
