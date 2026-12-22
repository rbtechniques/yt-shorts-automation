"""End-to-end Marvel & DC Comic Panel Narration YouTube Shorts pipeline."""
import argparse
import json
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import comics_panels
import comics_render
import comics_sfx
import packaging
import qa_check
import sfx_gen
import transcribe_words
import tts_kokoro
import ultimate_comics_render
import youtube_upload

STORIES_CONFIG = ROOT / "config" / "comics_stories.json"
PRESET_CYCLE = ("doom_obsidian", "cosmic_void", "crimson_clash", "golden_legacy")
FOCAL_CYCLE = ("full", "upper", "close_center", "left", "right")


def make_qa_grid(video_path: Path, out_png: Path, duration: float) -> Path:
    """Capture a 3x2 contact sheet across the full Short for fast visual QA."""
    step = max(1.0, duration / 6.2)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video_path),
        "-vf", f"fps=1/{step:.2f},scale=360:640,tile=3x2",
        "-frames:v", "1",
        str(out_png),
    ]
    subprocess.run(cmd, check=True)
    return out_png


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _story_already_in_campaign(story_id: str) -> dict[str, Any] | None:
    campaign_p = ROOT / "config" / "weekly_campaign.json"
    if not campaign_p.exists():
        return None
    try:
        cfg = json.loads(campaign_p.read_text(encoding="utf-8"))
    except Exception:
        return None
    for r in cfg.get("runs", []):
        if r.get("story_id") == story_id:
            return r
    return None


def _pick_story(story_id: str | None, universe: str, custom_json: str | None) -> dict[str, Any]:
    if custom_json:
        p = Path(custom_json)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        if custom_json.strip().startswith("{"):
            return json.loads(custom_json)
        raise FileNotFoundError(f"Custom story JSON file not found: {custom_json}")

    cfg = json.loads(STORIES_CONFIG.read_text(encoding="utf-8"))
    stories = cfg["stories"]
    if universe and universe.lower() in ("marvel", "dc"):
        filtered = [s for s in stories if s["universe"].lower() == universe.lower()]
        if filtered:
            stories = filtered

    if story_id:
        match = next((s for s in stories if s["id"] == story_id), None)
        if match:
            return match
        raise ValueError(f"Story ID not found: {story_id}")

    hist = comics_panels.load_comics_history()
    used = set(hist.get("used_story_ids", []))
    unused = [s for s in stories if s["id"] not in used]
    return random.choice(unused if unused else stories)


def _split_panel_shots(
    panels: list[str],
    phase_dur: float,
    border_rgb: list[int],
    redact: bool = False,
    arrow: bool = False,
    flash_first: bool = False,
    shake_first: bool = False,
    max_beat_sec: float = 2.4,
    focal_offset: int = 0,
) -> list[dict[str, Any]]:
    """Slice a phase duration into fast 1.6-2.4s animated panel beats with varied focal crops."""
    n_beats = max(1, round(phase_dur / max_beat_sec))
    beat_dur = round(phase_dur / n_beats, 3)
    shots = []
    pans = ["left", "right", "center", "up"]
    panel_uses: dict[str, int] = {}
    for i in range(n_beats):
        dur = beat_dur if i < n_beats - 1 else round(max(0.4, phase_dur - beat_dur * (n_beats - 1)), 3)
        panel = panels[i % len(panels)]
        use_n = panel_uses.get(panel, 0)
        panel_uses[panel] = use_n + 1
        focal = FOCAL_CYCLE[(focal_offset + use_n + i) % len(FOCAL_CYCLE)] if (use_n > 0 or len(panels) <= 2) else "full"
        zoom_in = (i % 2 == 0)
        shots.append({
            "panel": panel,
            "duration": dur,
            "zoom_start": 1.00 if zoom_in else 1.07,
            "zoom_end": 1.09 if zoom_in else 1.01,
            "pan_dir": pans[(i + focal_offset) % len(pans)],
            "focal_crop": focal,
            "border_rgb": border_rgb,
            "redact": redact and i == 0,
            "arrow": arrow and i == 0,
            "flash": flash_first and i == 0,
            "shake": shake_first and i == 0,
        })
    return shots


def run_comic_job(
    story_id: str | None = None,
    universe: str = "any",
    custom_json: str | None = None,
    panels_dir: str | None = None,
    voice_override: str | None = None,
    speed_override: float | None = None,
    privacy: str = "public",
    publish_at: str | None = None,
    skip_upload: bool = False,
    keep_work: bool = False,
    delete_output: bool = False,
    style: str = "ultimate",
) -> dict[str, Any]:
    cfg = json.loads(STORIES_CONFIG.read_text(encoding="utf-8")) if STORIES_CONFIG.exists() else {}
    story = _pick_story(story_id, universe, custom_json)
    base_job_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + story["id"]
    job_id = base_job_id
    suffix = 1
    while (ROOT / "work" / job_id).exists() or (ROOT / "output" / f"{job_id}_meta.json").exists():
        suffix += 1
        job_id = f"{base_job_id}_{suffix}"
    work_dir = ROOT / "work" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    base_sfx = sfx_gen.ensure_all()
    comic_sfx = comics_sfx.ensure_comic_sfx()
    sfx = {**base_sfx, **comic_sfx}

    print(f"[1/8] Sourcing comic panels for '{story['id']}' ({story['universe']})...", flush=True)
    panel_data = comics_panels.fetch_story_panels(
        story,
        work_dir,
        custom_panels_dir=Path(panels_dir) if panels_dir else None,
    )

    pkg = packaging.build_packaging(story, panel_data)
    visual_preset = str(
        story.get("visual_preset")
        or PRESET_CYCLE[sum(ord(ch) for ch in story["id"]) % len(PRESET_CYCLE)]
    )
    theme = ultimate_comics_render.VISUAL_PRESETS.get(visual_preset, ultimate_comics_render.VISUAL_PRESETS["crimson_clash"])
    borders = theme["borders"]
    bgm_mood = str(story.get("bgm_mood") or "comic_bgm")
    bgm_path = sfx.get(bgm_mood) or sfx.get("comic_bgm") or sfx["tension_bed"]

    print("[2/8] Generating Kokoro narration & word timestamps...", flush=True)
    default_voice = cfg.get("default_voice", "af_heart")
    default_speed = float(cfg.get("default_voice_speed", 1.2))
    voice = voice_override or story.get("voice") or default_voice
    speed = float(speed_override if speed_override is not None else story.get("voice_speed", default_speed))
    sc = story["script"]

    seg_order = ["hook", "backstory", "climax", "loop_cta"]
    tts_tracks = []
    karaoke_beats = []
    phase_bounds: dict[str, tuple[float, float]] = {}

    # 0.00s - 0.35s is the high-impact shock flash cover; narration starts immediately at 0.25s
    cur_t = 0.25
    for seg_name in seg_order:
        text = sc[seg_name].strip()
        wav_path = work_dir / f"tts_{seg_name}.wav"
        dur = tts_kokoro.synthesize(text, wav_path, voice=voice, speed=speed)
        tx = transcribe_words.transcribe_words(wav_path, model_size="tiny.en")
        raw_words = tx.get("words", [])
        words = transcribe_words.align_script_words(text, raw_words, audio_dur=dur) if text else raw_words
        if not words:
            print(f"WARN: Whisper returned 0 caption words for segment '{seg_name}' ({dur}s).", file=sys.stderr, flush=True)
        beats = transcribe_words.group_caption_beats(words, max_words=3, max_gap=0.45)

        seg_start = round(cur_t, 3)
        tts_tracks.append({"path": str(wav_path), "at": seg_start, "gain": 1.18})

        for b in beats:
            shifted_words = [
                {
                    "word": w["word"],
                    "start": round(seg_start + float(w["start"]), 3),
                    "end": round(seg_start + float(w["end"]), 3),
                }
                for w in b["words"]
            ]
            karaoke_beats.append({"words": shifted_words, "y": 1395, "font_size": 84})

        pause = 0.20 if seg_name in ("hook", "backstory") else 0.12
        seg_end = round(seg_start + dur + pause, 3)
        phase_bounds[seg_name] = (seg_start, seg_end)
        cur_t = seg_end

    total_dur = round(cur_t + 0.15, 3)

    print(f"[3/8] Building high-retention storyboard (preset={visual_preset}, bgm={bgm_mood})...", flush=True)
    hook_s, hook_e = phase_bounds["hook"]
    back_s, back_e = phase_bounds["backstory"]
    clim_s, clim_e = phase_bounds["climax"]
    loop_s, _ = phase_bounds["loop_cta"]

    redact_hook = bool(story.get("redacted_hook", False))
    cover_style = story.get("cover_style", cfg.get("default_cover_style", "full_bleed"))
    cover_art: Path | None = None
    if story.get("cover_image"):
        cand_cov = ROOT / story["cover_image"] if not Path(story["cover_image"]).is_absolute() else Path(story["cover_image"])
        if cand_cov.exists():
            cover_art = cand_cov
    if cover_art is None:
        thumb_dir = ROOT / "assets" / "thumbnails"
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            cand_cov = thumb_dir / f"{story['id']}{ext}"
            if cand_cov.exists():
                cover_art = cand_cov
                break

    shots: list[dict[str, Any]] = []

    # 0.00 - 0.35s: Instant Scroll-Stopper Shock Cover Frame
    if cover_art is not None and cover_style == "full_bleed":
        shots.append({
            "panel": str(cover_art),
            "duration": 0.35,
            "zoom_start": 1.03,
            "zoom_end": 1.00,
            "pan_dir": "center",
            "focal_crop": "full",
            "border_rgb": borders[0],
            "redact": False,
            "arrow": False,
            "flash": True,
            "shake": False,
            "full_bleed": True,
        })
    else:
        shots.append({
            "panel": panel_data["hook_panel"],
            "duration": 0.35,
            "zoom_start": 1.08,
            "zoom_end": 1.00,
            "pan_dir": "center",
            "focal_crop": "upper",
            "border_rgb": borders[0],
            "redact": redact_hook,
            "arrow": True,
            "flash": True,
            "shake": True,
        })

    # Hook tease phase (0.35s .. hook_e)
    shots.extend(
        _split_panel_shots(
            [panel_data["hook_panel"]],
            max(0.8, hook_e - 0.35),
            border_rgb=borders[0],
            redact=redact_hook,
            arrow=False,
            max_beat_sec=2.1,
            focal_offset=1,
        )
    )

    # Backstory phase (hook_e .. back_e)
    back_shots = _split_panel_shots(
        panel_data["backstory_panels"],
        max(1.2, back_e - hook_e),
        border_rgb=borders[1],
        redact=False,
        flash_first=False,
        max_beat_sec=2.0,
        focal_offset=0,
    )
    shots.extend(back_shots)

    # Climax shock reveal phase (back_e .. clim_e) -> ends on uncensored hook_panel
    climax_seq = panel_data["climax_panels"]
    if panel_data["hook_panel"] not in climax_seq:
        climax_seq = climax_seq + [panel_data["hook_panel"]]
    clim_shots = _split_panel_shots(
        climax_seq,
        max(1.2, clim_e - back_e),
        border_rgb=borders[2],
        redact=False,
        flash_first=True,
        shake_first=True,
        max_beat_sec=1.9,
        focal_offset=2,
    )
    shots.extend(clim_shots)

    # Engagement CTA + Loop tail (clim_e .. total_dur)
    loop_dur = max(0.8, round(total_dur - clim_e, 3))
    shots.extend(
        _split_panel_shots(
            [panel_data["hook_panel"]],
            loop_dur,
            border_rgb=borders[3],
            redact=False,
            max_beat_sec=2.6,
            focal_offset=0,
        )
    )

    # Sync SFX to every phase transition and panel cut
    sfx_events = [
        {"path": sfx["impact_hit"], "at": 0.0, "gain": 0.88},
        {"path": sfx["glitch_sting"], "at": 0.08, "gain": 0.55},
        {"path": sfx["whoosh"], "at": max(0.0, hook_e - 0.12), "gain": 0.72},
        {"path": sfx["riser"], "at": max(0.0, back_e - 1.15), "gain": 0.68},
        {"path": sfx["impact_hit"], "at": back_e, "gain": 0.90},
        {"path": sfx["boom"], "at": round(back_e + 0.05, 3), "gain": 0.85},
        {"path": sfx["pop"], "at": clim_e, "gain": 0.75},
    ]
    t_acc = 0.0
    for idx, sh in enumerate(shots):
        if hook_e < t_acc < back_e - 0.5 and idx > 2:
            sfx_events.append({"path": sfx["page_turn"], "at": round(t_acc, 3), "gain": 0.45})
        t_acc += sh["duration"]

    phases = [
        {"label": str(story.get("phase_hook_label") or "THE SHOCKING MOMENT"), "start": 0.0, "end": hook_e, "rgb": borders[0]},
        {"label": str(story.get("phase_back_label") or "THE BACKSTORY"), "start": hook_e, "end": back_e, "rgb": borders[1]},
        {"label": story.get("shock_tag", "*FULL REVEAL*").strip("*"), "start": back_e, "end": clim_e, "rgb": borders[2]},
        {"label": str(story.get("phase_cta_label") or "DROP YOUR TAKE BELOW"), "start": clim_e, "end": total_dur, "rgb": borders[3]},
    ]

    storyboard = {
        "job_id": job_id,
        "story_id": story["id"],
        "universe": story["universe"],
        "issue": story["issue"],
        "visual_preset": visual_preset,
        "bgm_mood": bgm_mood,
        "canon_type": pkg["canon_type"],
        "canon_label": pkg["canon_label"],
        "duration": total_dur,
        "shots": shots,
        "phases": phases,
        "hook_banner_overlay": {
            "text": pkg["opening_text"],
            "start": 0.35 if (cover_art is not None and cover_style == "full_bleed") else 0.0,
            "end": min(hook_e, 3.0),
        },
        "cta_banner_text": str(story.get("cta_banner_text") or "DROP YOUR TAKE IN THE COMMENTS"),
        "karaoke_beats": karaoke_beats,
        "tts_tracks": tts_tracks,
        "sfx_events": sfx_events,
        "music": {
            "path": bgm_path,
            "gain": float(story.get("bgm_gain", cfg.get("default_bgm_gain", 0.40))),
            "duck_gain": float(story.get("bgm_duck_gain", cfg.get("default_bgm_duck_gain", 0.20))),
        },
    }

    sb_path = work_dir / "storyboard.json"
    _atomic_write_json(sb_path, storyboard)

    print("[4/8] Rendering shock thumbnails & 1080x1920 30fps Short...", flush=True)
    out_thumb_land = ROOT / "output" / f"{job_id}_thumb.jpg"
    out_thumb_vert = ROOT / "output" / f"{job_id}_cover.jpg"
    comics_render.render_shock_thumbnail(
        Path(panel_data["hook_panel"]),
        pkg["opening_text"],
        story["issue"],
        out_thumb_land,
        out_thumb_vert,
        redact_center=redact_hook,
        cover_style=cover_style,
        cover_art_path=cover_art,
    )

    out_mp4 = ROOT / "output" / f"{job_id}.mp4"
    if style == "ultimate":
        ultimate_comics_render.render_ultimate_storyboard(storyboard, out_mp4, work_dir / "render")
    else:
        comics_render.render_comic_storyboard(storyboard, out_mp4, work_dir / "render")

    print("[5/8] Generating 6-frame QA contact sheet...", flush=True)
    qa_png = ROOT / "output" / f"{job_id}_qa.png"
    make_qa_grid(out_mp4, qa_png, total_dur)

    print("[6/8] Running automated Quality Control checks...", flush=True)
    ass_path = work_dir / "render" / "captions.ass"
    qc_report = qa_check.run_qc(
        out_mp4,
        storyboard=storyboard,
        story=story,
        ass_path=ass_path if ass_path.exists() else None,
        thumb_paths=[out_thumb_land, out_thumb_vert],
    )
    qc_json = ROOT / "output" / f"{job_id}_qc.json"
    _atomic_write_json(qc_json, qc_report)

    title = pkg["recommended_title"]
    description = pkg["description"]
    tags = pkg["tags"]

    upload_result: dict[str, Any] = {"status": "skipped"}
    upload_exc: Exception | None = None
    if not skip_upload:
        if qc_report["overall_status"] == "fail":
            upload_result = {"status": "blocked_by_qc", "qc_json": str(qc_json)}
            upload_exc = RuntimeError(f"Upload blocked by automated QC failures (see {qc_json}).")
        else:
            print("[7/8] Uploading Comic Short to YouTube...", flush=True)
            try:
                upload_result = youtube_upload.upload_short(
                    out_mp4,
                    title=title,
                    description=description,
                    tags=tags,
                    privacy=privacy,
                    category_id="24",
                    thumbnail_path=out_thumb_land,
                    publish_at=publish_at,
                )
                upload_result["status"] = "uploaded"
                comics_panels.mark_story_used(
                    story["id"],
                    panel_data.get("video_ids", []),
                    {"job_id": job_id, "story_id": story["id"], "out_mp4": str(out_mp4)},
                )
            except Exception as exc:
                upload_exc = exc
                upload_result = {"status": "auth_required_or_error", "error": str(exc)}
    else:
        print(f"[7/8] Skipping upload (--skip-upload); QC status={qc_report['overall_status'].upper()}.", flush=True)

    if upload_result.get("status") == "uploaded":
        print("[8/8] Deleting used intermediate files after YouTube upload...", flush=True)
    else:
        print("[8/8] Skipping cleanup (video not uploaded).", flush=True)
    cleanup_result = youtube_upload.cleanup_used_files(
        work_dir,
        upload_result,
        keep_work=keep_work,
        output_files=[out_mp4, out_thumb_land, out_thumb_vert, qa_png, qc_json],
        delete_output=delete_output,
    )

    meta_out = ROOT / "output" / f"{job_id}_meta.json"
    summary = {
        "job_id": job_id,
        "story_id": story["id"],
        "universe": story["universe"],
        "pillar": story.get("pillar") or story.get("topic"),
        "canon_type": pkg["canon_type"],
        "visual_preset": visual_preset,
        "bgm_mood": bgm_mood,
        "issue": story["issue"],
        "duration": total_dur,
        "output_mp4": str(out_mp4),
        "thumbnail_landscape": str(out_thumb_land),
        "thumbnail_vertical": str(out_thumb_vert),
        "qa_grid": str(qa_png),
        "qc_report": str(qc_json),
        "qc_status": qc_report["overall_status"],
        "storyboard": str(sb_path),
        "title": title,
        "description": description,
        "tags": tags,
        "packaging": pkg,
        "pinned_comment": pkg["pinned_comment"],
        "sources": pkg["sources"],
        "video_ids": panel_data.get("video_ids", []),
        "upload": upload_result,
        "cleanup": cleanup_result,
    }
    _atomic_write_json(meta_out, summary)
    print(json.dumps(summary, indent=2))
    if upload_exc is not None:
        raise RuntimeError(f"YouTube upload failed (metadata saved to {meta_out}): {upload_exc}") from upload_exc
    return summary


def upload_from_meta(
    meta_path: str | Path,
    *,
    privacy: str = "public",
    publish_at: str | None = None,
    keep_work: bool = False,
    delete_output: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Upload a previously QA-verified Short from its *_meta.json and run post-upload cleanup."""
    mp = Path(meta_path)
    if not mp.is_absolute():
        mp = ROOT / mp
    meta = json.loads(mp.read_text(encoding="utf-8"))

    if meta.get("upload", {}).get("status") == "uploaded":
        raise RuntimeError(f"Short already uploaded for {mp.name}: {meta['upload'].get('shorts_url')}")

    if not force:
        dup = _story_already_in_campaign(meta["story_id"])
        if dup is not None:
            raise RuntimeError(
                f"Story '{meta['story_id']}' is already recorded in weekly_campaign.json "
                f"({dup.get('shorts_url')}). Refusing duplicate upload (pass --force to override)."
            )
        qc_status = str(meta.get("qc_status") or "").lower()
        qc_report_path = Path(meta["qc_report"]) if meta.get("qc_report") else None
        if not qc_status and qc_report_path and qc_report_path.exists():
            try:
                qc_status = str(json.loads(qc_report_path.read_text(encoding="utf-8")).get("overall_status") or "").lower()
            except Exception:
                qc_status = ""
        if qc_status == "fail":
            raise RuntimeError(
                f"Automated QC gate status is FAIL for '{meta['job_id']}' "
                f"(report: {meta.get('qc_report', 'n/a')}). Fix issues and re-render before uploading "
                "(pass --force to override)."
            )

    out_mp4 = Path(meta["output_mp4"])
    if not out_mp4.exists():
        raise FileNotFoundError(f"Rendered video missing: {out_mp4}")

    thumb_land = Path(meta["thumbnail_landscape"]) if meta.get("thumbnail_landscape") else None
    thumb_vert = Path(meta["thumbnail_vertical"]) if meta.get("thumbnail_vertical") else None
    qa_png = Path(meta["qa_grid"]) if meta.get("qa_grid") else None
    work_dir = ROOT / "work" / meta["job_id"]

    title = meta["title"]
    description = meta.get("description") or f"{meta.get('issue', '')}\n\n{meta.get('pinned_comment', '')}".strip()
    tags = meta.get("tags") or ["shorts", "comics", "marvel", "dccomics", "viral"]

    print(f"[1/2] Uploading verified Comic Short '{meta['job_id']}' to YouTube...", flush=True)
    upload_result = youtube_upload.upload_short(
        out_mp4,
        title=title,
        description=description,
        tags=tags,
        privacy=privacy,
        category_id="24",
        thumbnail_path=thumb_land,
        publish_at=publish_at,
    )
    upload_result["status"] = "uploaded"

    comics_panels.mark_story_used(
        meta["story_id"],
        meta.get("video_ids", []),
        {"job_id": meta["job_id"], "story_id": meta["story_id"], "out_mp4": str(out_mp4)},
    )

    print("[2/2] Deleting used intermediate files after YouTube upload...", flush=True)
    cleanup_result = youtube_upload.cleanup_used_files(
        work_dir,
        upload_result,
        keep_work=keep_work,
        output_files=[p for p in (out_mp4, thumb_land, thumb_vert, qa_png) if p is not None],
        delete_output=delete_output,
    )

    meta["upload"] = upload_result
    meta["cleanup"] = cleanup_result
    _atomic_write_json(mp, meta)
    print(json.dumps(meta, indent=2))
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--story", help="Story ID from config/comics_stories.json")
    parser.add_argument("--universe", choices=["any", "marvel", "dc"], default="any")
    parser.add_argument("--story-json", help="Path to custom story JSON file or inline JSON")
    parser.add_argument("--panels-dir", help="Optional local directory of comic panels or .cbz")
    parser.add_argument("--voice", default=None, help="Kokoro voice (default from config/comics_stories.json: af_heart)")
    parser.add_argument("--speed", type=float, default=None, help="Kokoro narration speed (default from config/comics_stories.json: 1.2)")
    parser.add_argument("--privacy", choices=["public", "unlisted", "private"], default="public")
    parser.add_argument("--publish-at", default=None, help="Optional ISO-8601 scheduled publish datetime (forces privacy=private)")
    parser.add_argument("--skip-upload", action="store_true")
    parser.add_argument("--upload-meta", help="Upload an already-rendered Short from its output/*_meta.json after QA")
    parser.add_argument("--keep-work", action="store_true", help="Keep work/<job_id>/ intermediate files after upload")
    parser.add_argument("--delete-output", action="store_true", help="Also delete rendered output MP4/thumbnails/QA after upload")
    parser.add_argument("--style", choices=["ultimate", "classic"], default="ultimate", help="Rendering pipeline style")
    parser.add_argument("--force", action="store_true", help="Override duplicate-story check in --upload-meta")
    args = parser.parse_args()

    if args.upload_meta:
        upload_from_meta(
            args.upload_meta,
            privacy=args.privacy,
            publish_at=args.publish_at,
            keep_work=args.keep_work,
            delete_output=args.delete_output,
            force=args.force,
        )
    else:
        run_comic_job(
            story_id=args.story,
            universe=args.universe,
            custom_json=args.story_json,
            panels_dir=args.panels_dir,
            voice_override=args.voice,
            speed_override=args.speed,
            privacy=args.privacy,
            publish_at=args.publish_at,
            skip_upload=args.skip_upload,
            keep_work=args.keep_work,
            delete_output=args.delete_output,
            style=args.style,
        )
