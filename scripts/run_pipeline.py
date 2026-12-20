"""End-to-end daily YouTube Shorts generator and uploader."""
import argparse
import json
import random
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_clips
import render_short
import sfx_gen
import transcribe_words
import tts_kokoro
import youtube_upload

CONFIG_PATH = ROOT / "config" / "sources.json"


def make_qa_grid(video_path: Path, out_png: Path) -> Path:
    """Capture a 3x2 contact sheet across the Short for fast visual QA."""
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video_path),
        "-vf", "fps=1/3,scale=360:640,tile=3x2",
        "-frames:v", "1",
        str(out_png),
    ]
    subprocess.run(cmd, check=True)
    return out_png


def style_caption_beats(beats: list[dict], offset_sec: float = 0.0, y_pos: int = 930) -> list[dict]:
    """Assign high-contrast RCCKsDDA_QI caption emphasis styles to transcribed beats."""
    palette = ["white", "cyan", "red", "fire", "outline"]
    styled = []
    for idx, b in enumerate(beats):
        s_t = round(offset_sec + float(b["start"]), 3)
        e_t = round(offset_sec + float(b["end"]), 3)
        if e_t - s_t < 0.28:
            e_t = round(s_t + 0.35, 3)
        toks = b["text"].split()
        words_spec = []
        if len(toks) >= 2:
            # Mix normal white/outline lead words with an emphasized punch word
            emph_style = palette[(idx % 3) + 1]  # cyan / red / fire
            for ti, tok in enumerate(toks):
                st = emph_style if ti == len(toks) - 1 else ("outline" if idx % 4 == 1 and ti == 0 else "white")
                words_spec.append({"text": tok, "style": st})
        else:
            words_spec.append({"text": b["text"], "style": palette[idx % 4]})
        styled.append({"start": s_t, "end": e_t, "words": words_spec, "y": y_pos, "font_size": 86})
    return styled


def run_job(
    preset_id: str | None = None,
    custom_hook: str | None = None,
    custom_event: str | None = None,
    custom_reaction: str | None = None,
    custom_outro: str | None = None,
    title_override: str | None = None,
    twist_line: str | None = None,
    privacy: str = "public",
    skip_upload: bool = False,
    keep_work: bool = False,
    delete_output: bool = False,
) -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    presets = cfg["presets"]
    if preset_id:
        preset = next((p for p in presets if p["id"] == preset_id), presets[0])
    else:
        preset = random.choice(presets)

    job_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + preset["id"]
    work_dir = ROOT / "work" / job_id
    clips_dir = work_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    sfx_paths = sfx_gen.ensure_all()

    hook_q = custom_hook or preset["hook_query"]
    event_q = custom_event or preset["event_query"]
    react_q = custom_reaction or preset["reaction_query"]
    outro_q = custom_outro or preset["outro_query"]

    print(f"[1/6] Fetching clips for '{preset['id']}'...", flush=True)
    hook_meta = fetch_clips.download_clip(hook_q, clips_dir / "hook.mp4", clip_dur=8.0)
    event_meta = fetch_clips.download_clip(event_q, clips_dir / "event.mp4", clip_dur=4.5)
    react_meta = fetch_clips.download_clip(react_q, clips_dir / "reaction.mp4", clip_dur=4.5)
    outro_meta = fetch_clips.download_clip(outro_q, clips_dir / "outro.mp4", clip_dur=3.0)

    print("[2/6] Transcribing hook clip speech for word-synced captions...", flush=True)
    tx = transcribe_words.transcribe_words(hook_meta["path"], model_size="tiny.en")
    beats = transcribe_words.group_caption_beats(tx.get("words", []), max_words=3)

    # Decide hybrid timing (mirrors 17s RCCKsDDA_QI structure)
    hook_dur = min(7.5, max(5.5, float(hook_meta["duration"])))
    beat1_dur = round(hook_dur * 0.45, 2)
    beat2_dur = round(hook_dur - beat1_dur, 2)
    split_dur = 4.0
    outro_dur = 2.8

    # Optional Kokoro TTS opening hook if clip has little/no speech, plus comedic twist line
    tts_tracks = []
    captions = []
    hook_beats = [b for b in beats if b["start"] < hook_dur - 0.3]
    if len(hook_beats) >= 2:
        captions.extend(style_caption_beats(hook_beats, offset_sec=0.0, y_pos=930))
    else:
        hook_line = f"{preset['theme']}."
        hook_wav = work_dir / "hook_tts.wav"
        tts_kokoro.synthesize(hook_line, hook_wav, voice="am_michael", speed=1.18)
        tts_tracks.append({"path": str(hook_wav), "at": 0.2, "gain": 1.12})
        hook_tx = transcribe_words.transcribe_words(hook_wav, model_size="tiny.en")
        hook_tts_beats = [
            b for b in transcribe_words.group_caption_beats(hook_tx.get("words", []), max_words=3)
            if (0.2 + b["start"]) < hook_dur - 0.25
        ]
        captions.extend(style_caption_beats(hook_tts_beats, offset_sec=0.2, y_pos=930))

    twist_text = twist_line or "Wait for what happens next — it goes completely wrong!"
    twist_wav = work_dir / "twist_tts.wav"
    tts_kokoro.synthesize(twist_text, twist_wav, voice="am_michael", speed=1.18)
    twist_start = round(hook_dur + 0.15, 2)
    tts_tracks.append({"path": str(twist_wav), "at": twist_start, "gain": 1.10})

    # Transcribe twist TTS for synced captions above the split-screen divider so labels never overlap
    twist_tx = transcribe_words.transcribe_words(twist_wav, model_size="tiny.en")
    twist_beats = transcribe_words.group_caption_beats(twist_tx.get("words", []), max_words=3)
    captions.extend(style_caption_beats(twist_beats, offset_sec=twist_start, y_pos=740))

    labels = [
        {"text": "*WATCH THIS*", "start": 0.3, "end": 1.5, "style": "action_green", "y": 540, "font_size": 68},
        {"text": "*THE NEXT SECOND*", "start": hook_dur, "end": hook_dur + 1.8, "style": "action_green", "y": 960, "font_size": 68},
        {"text": "*BLOWS UP*", "start": hook_dur + 1.85, "end": hook_dur + split_dur, "style": "action_red", "y": 960, "font_size": 78},
    ]

    shots = [
        {
            "type": "full",
            "clip": hook_meta["path"],
            "clip_start": 0.0,
            "duration": beat1_dur,
            "zoom_start": 1.00,
            "zoom_end": 1.08,
            "keep_audio": True,
            "audio_gain": 1.0,
        },
        {
            "type": "full",
            "clip": hook_meta["path"],
            "clip_start": beat1_dur,
            "duration": beat2_dur,
            "zoom_start": 1.12,
            "zoom_end": 1.20,
            "keep_audio": True,
            "audio_gain": 1.0,
        },
        {
            "type": "split",
            "top_clip": event_meta["path"],
            "top_start": 0.0,
            "bottom_clip": react_meta["path"],
            "bottom_start": 0.0,
            "duration": split_dur,
            "keep_audio": False,
        },
        {
            "type": "full",
            "clip": outro_meta["path"],
            "clip_start": 0.0,
            "duration": outro_dur,
            "zoom_start": 1.02,
            "zoom_end": 1.12,
            "keep_audio": False,
        },
    ]

    sfx_events = [
        {"path": sfx_paths["whoosh"], "at": max(0.0, beat1_dur - 0.12), "gain": 0.72},
        {"path": sfx_paths["riser"], "at": max(0.0, hook_dur - 0.9), "gain": 0.68},
        {"path": sfx_paths["boom"], "at": round(hook_dur + 1.85, 2), "gain": 0.88},
        {"path": sfx_paths["whoosh"], "at": round(hook_dur + split_dur - 0.12, 2), "gain": 0.75},
    ]

    total_dur = round(hook_dur + split_dur + outro_dur, 2)
    storyboard = {
        "job_id": job_id,
        "preset": preset["id"],
        "duration": total_dur,
        "shots": shots,
        "captions": captions,
        "labels": labels,
        "tts_tracks": tts_tracks,
        "sfx_events": sfx_events,
        "music": {
            "path": sfx_paths["outro_beat"],
            "start": 0.0,
            "end": total_dur,
            "gain": 0.62,
            "duck_gain": 0.15,
        },
    }

    sb_path = work_dir / "storyboard.json"
    sb_path.write_text(json.dumps(storyboard, indent=2), encoding="utf-8")

    print("[3/6] Rendering 1080x1920 30fps Short...", flush=True)
    out_mp4 = ROOT / "output" / f"{job_id}.mp4"
    render_short.render_storyboard(storyboard, out_mp4, work_dir / "render")

    print("[4/6] Generating QA contact sheet...", flush=True)
    qa_png = ROOT / "output" / f"{job_id}_qa.png"
    make_qa_grid(out_mp4, qa_png)

    used_ids = [hook_meta.get("video_id"), event_meta.get("video_id"), react_meta.get("video_id"), outro_meta.get("video_id")]
    fetch_clips.mark_used(used_ids, {"job_id": job_id, "out_mp4": str(out_mp4), "preset": preset["id"]})

    hashtags = " ".join(preset.get("hashtags", ["#shorts", "#comedy"]))
    title = title_override or f"{preset['theme'][:72]}! #shorts"
    description = f"{preset['theme']}\n\n{hashtags}"
    tags = [h.lstrip("#") for h in preset.get("hashtags", ["shorts", "comedy", "viral"])]

    upload_result = {"status": "skipped"}
    if not skip_upload:
        print("[5/6] Uploading to YouTube...", flush=True)
        try:
            upload_result = youtube_upload.upload_short(
                out_mp4,
                title=title,
                description=description,
                tags=tags,
                privacy=privacy or cfg.get("default_privacy", "public"),
            )
            upload_result["status"] = "uploaded"
        except Exception as exc:
            upload_result = {"status": "auth_required", "error": str(exc)}
    else:
        print("[5/6] Skipping upload (--skip-upload).", flush=True)

    if upload_result.get("status") == "uploaded":
        print("[6/6] Deleting used intermediate files after YouTube upload...", flush=True)
    else:
        print("[6/6] Skipping cleanup (video not uploaded).", flush=True)
    cleanup_result = youtube_upload.cleanup_used_files(
        work_dir,
        upload_result,
        keep_work=keep_work,
        output_files=[out_mp4, qa_png],
        delete_output=delete_output,
    )

    summary = {
        "job_id": job_id,
        "output_mp4": str(out_mp4),
        "qa_grid": str(qa_png),
        "storyboard": str(sb_path),
        "duration": total_dur,
        "sources": {
            "hook": hook_meta["url"],
            "event": event_meta["url"],
            "reaction": react_meta["url"],
            "outro": outro_meta["url"],
        },
        "upload": upload_result,
        "cleanup": cleanup_result,
    }
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--preset", help="Preset ID from config/sources.json")
    parser.add_argument("--hook", help="Custom hook YouTube search query or URL")
    parser.add_argument("--event", help="Custom event YouTube search query or URL")
    parser.add_argument("--reaction", help="Custom reaction YouTube search query or URL")
    parser.add_argument("--outro", help="Custom outro YouTube search query or URL")
    parser.add_argument("--title", help="Custom Short title")
    parser.add_argument("--twist", help="Custom comedic Kokoro TTS twist line")
    parser.add_argument("--privacy", choices=["public", "unlisted", "private"], default="public")
    parser.add_argument("--skip-upload", action="store_true")
    parser.add_argument("--keep-work", action="store_true", help="Keep work/<job_id>/ intermediate files after upload")
    parser.add_argument("--delete-output", action="store_true", help="Also delete rendered output MP4/QA after upload")
    args = parser.parse_args()

    run_job(
        preset_id=args.preset,
        custom_hook=args.hook,
        custom_event=args.event,
        custom_reaction=args.reaction,
        custom_outro=args.outro,
        title_override=args.title,
        twist_line=args.twist,
        privacy=args.privacy,
        skip_upload=args.skip_upload,
        keep_work=args.keep_work,
        delete_output=args.delete_output,
    )
