"""Render a 1080x1920 30fps viral YouTube Short matching the RCCKsDDA_QI edit style."""
import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS, SR = 1080, 1920, 30, 44100

def _pick_font_path(candidates: list[str]) -> str:
    for p in candidates:
        if Path(p).exists():
            return p
    return candidates[0]


_FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONT_IMPACT = _pick_font_path([
    str(_FONTS_DIR / "impact.ttf"),
    str(_FONTS_DIR / "Anton-Regular.ttf"),
    r"C:\Windows\Fonts\impact.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Impact.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/impact.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
])
FONT_ARIAL_BOLD = _pick_font_path([
    str(_FONTS_DIR / "arialbd.ttf"),
    r"C:\Windows\Fonts\arialbd.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
])
FONT_ARIAL_BOLD_ITALIC = _pick_font_path([
    str(_FONTS_DIR / "arialbi.ttf"),
    r"C:\Windows\Fonts\arialbi.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold_Italic.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBoldOblique.ttf",
])


def run_ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error", *args]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\n{' '.join(cmd)}\n{res.stderr}")


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    for cand in (path, FONT_ARIAL_BOLD):
        try:
            return ImageFont.truetype(cand, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def make_split_divider_png(out_path: Path) -> Path:
    """Create a 1080x1920 transparent overlay with a glowing bright-white center divider at y=960."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([0, H // 2 - 8, W, H // 2 + 8], fill=(255, 255, 255, 210))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=10))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    d.rectangle([0, H // 2 - 3, W, H // 2 + 3], fill=(255, 255, 255, 255))
    img.save(out_path)
    return out_path


def _apply_vertical_gradient(mask: Image.Image, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    w, h = mask.size
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    t = np.linspace(0.0, 1.0, h)[:, None]
    for c in range(3):
        arr[:, :, c] = (top_rgb[c] * (1.0 - t) + bot_rgb[c] * t).astype(np.uint8)
    arr[:, :, 3] = np.array(mask, dtype=np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def render_caption_png(
    words_spec: list[dict[str, str]],
    out_path: Path,
    y_center: int = 930,
    font_size: int = 86,
    scale: float = 1.0,
    is_action: bool = False,
) -> Path:
    """Render a multi-styled viral caption line with glow, stroke, and drop shadow onto 1080x1920 RGBA."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    scaled_size = max(24, int(font_size * scale))

    # Measure all tokens on 1 or 2 lines (wrap if wider than 860px safe width)
    max_line_w = 860
    space_w = int(scaled_size * 0.28)
    tmp_draw = ImageDraw.Draw(canvas)

    def get_tok_font(style: str):
        if is_action or style in ("outline", "action_green", "action_red"):
            return _font(FONT_ARIAL_BOLD_ITALIC, scaled_size)
        return _font(FONT_IMPACT, scaled_size)

    measured = []
    for item in words_spec:
        txt = item["text"].upper()
        style = item.get("style", "white")
        fnt = get_tok_font(style)
        bbox = tmp_draw.textbbox((0, 0), txt, font=fnt, stroke_width=5)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        measured.append({"text": txt, "style": style, "font": fnt, "w": tw, "h": th})

    lines: list[list[dict]] = []
    cur_line: list[dict] = []
    cur_w = 0
    for m in measured:
        add_w = m["w"] + (space_w if cur_line else 0)
        if cur_line and cur_w + add_w > max_line_w:
            lines.append(cur_line)
            cur_line = [m]
            cur_w = m["w"]
        else:
            cur_line.append(m)
            cur_w += add_w
    if cur_line:
        lines.append(cur_line)

    line_h = int(scaled_size * 1.15)
    total_h = line_h * len(lines)
    start_y = y_center - total_h // 2

    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fg_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    gd = ImageDraw.Draw(glow_layer)
    sd = ImageDraw.Draw(shadow_layer)
    fd = ImageDraw.Draw(fg_layer)

    for li, line in enumerate(lines):
        lw = sum(x["w"] for x in line) + space_w * max(0, len(line) - 1)
        x = (W - lw) // 2
        y = start_y + li * line_h

        for tok in line:
            txt, style, fnt = tok["text"], tok["style"], tok["font"]
            # Drop shadow
            sd.text((x + 5, y + 7), txt, font=fnt, fill=(0, 0, 0, 215), stroke_width=6, stroke_fill=(0, 0, 0, 215))

            if style == "outline":
                fd.text((x, y), txt, font=fnt, fill=(0, 0, 0, 0), stroke_width=4, stroke_fill=(255, 255, 255, 255))
            elif style == "red":
                gd.text((x, y), txt, font=fnt, fill=(255, 30, 30, 230), stroke_width=8, stroke_fill=(255, 30, 30, 230))
                fd.text((x, y), txt, font=fnt, fill=(255, 34, 34, 255), stroke_width=4, stroke_fill=(255, 255, 255, 255))
            elif style == "cyan":
                gd.text((x, y), txt, font=fnt, fill=(0, 240, 255, 220), stroke_width=8, stroke_fill=(0, 240, 255, 220))
                fd.text((x, y), txt, font=fnt, fill=(0, 240, 255, 255), stroke_width=4, stroke_fill=(10, 20, 30, 255))
            elif style == "action_green":
                gd.text((x, y), txt, font=fnt, fill=(57, 255, 20, 245), stroke_width=10, stroke_fill=(57, 255, 20, 245))
                fd.text((x, y), txt, font=fnt, fill=(235, 255, 235, 255), stroke_width=3, stroke_fill=(20, 140, 10, 255))
            elif style == "action_red":
                gd.text((x, y), txt, font=fnt, fill=(255, 45, 0, 245), stroke_width=10, stroke_fill=(255, 45, 0, 245))
                fd.text((x, y), txt, font=fnt, fill=(255, 220, 190, 255), stroke_width=3, stroke_fill=(190, 20, 0, 255))
            elif style == "fire":
                gd.text((x, y), txt, font=fnt, fill=(255, 110, 0, 220), stroke_width=8, stroke_fill=(255, 80, 0, 220))
                # Render gradient fill over stroke
                fd.text((x, y), txt, font=fnt, fill=(255, 255, 255, 255), stroke_width=5, stroke_fill=(20, 10, 0, 255))
                bbox = fd.textbbox((x, y), txt, font=fnt)
                bw = max(1, bbox[2] - bbox[0] + 8)
                bh = max(1, bbox[3] - bbox[1] + 8)
                mask = Image.new("L", (bw, bh), 0)
                md = ImageDraw.Draw(mask)
                md.text((4, 4), txt, font=fnt, fill=255)
                grad_tok = _apply_vertical_gradient(mask, (255, 195, 25), (255, 28, 0))
                fg_layer.alpha_composite(grad_tok, (bbox[0] - 4, bbox[1] - 4))
            else:
                fd.text((x, y), txt, font=fnt, fill=(255, 255, 255, 255), stroke_width=5, stroke_fill=(12, 12, 12, 255))

            x += tok["w"] + space_w

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=6))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=14))

    canvas = Image.alpha_composite(canvas, shadow_layer)
    canvas = Image.alpha_composite(canvas, glow_layer)
    canvas = Image.alpha_composite(canvas, fg_layer)
    canvas.save(out_path)
    return out_path


def _read_wav_resampled(wav_path: Path) -> np.ndarray:
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if sr != SR:
        # Linear resample fallback if SR differs
        new_len = int(len(data) * SR / sr)
        x_old = np.linspace(0, 1, len(data))
        x_new = np.linspace(0, 1, new_len)
        out = np.column_stack([np.interp(x_new, x_old, data[:, c]) for c in range(2)])
        return out.astype(np.float32)
    return data


def _extract_clip_audio(clip_path: str, start_s: float, dur_s: float, out_wav: Path) -> np.ndarray | None:
    try:
        run_ffmpeg([
            "-ss", f"{start_s:.3f}",
            "-t", f"{dur_s:.3f}",
            "-i", clip_path,
            "-vn", "-ac", "2", "-ar", str(SR),
            str(out_wav),
        ])
        if out_wav.exists() and out_wav.stat().st_size > 100:
            arr = _read_wav_resampled(out_wav)
            # Gentle peak normalize of dialogue stem
            peak = float(np.max(np.abs(arr)))
            if peak > 1e-4:
                arr = arr / max(peak, 0.25) * 0.78
            # 15ms cosine fade in/out to eliminate clicks
            fade = min(int(0.015 * SR), len(arr) // 3)
            if fade > 0:
                ramp = np.linspace(0.0, 1.0, fade)[:, None]
                arr[:fade] *= ramp
                arr[-fade:] *= ramp[::-1]
            return arr
    except Exception:
        return None
    return None


def _overlay_audio(mix: np.ndarray, stem: np.ndarray, at_sec: float, gain: float = 1.0) -> None:
    idx = max(0, int(at_sec * SR))
    if idx >= len(mix):
        return
    take = min(len(stem), len(mix) - idx)
    if take > 0:
        mix[idx:idx + take] += stem[:take] * gain


def render_storyboard(storyboard: dict[str, Any], out_mp4: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = work_dir / "segments"
    ov_dir = work_dir / "overlays"
    aud_dir = work_dir / "audio"
    seg_dir.mkdir(exist_ok=True)
    ov_dir.mkdir(exist_ok=True)
    aud_dir.mkdir(exist_ok=True)

    divider_png = make_split_divider_png(ov_dir / "split_divider.png")
    shots = storyboard["shots"]
    seg_paths: list[Path] = []
    cur_t = 0.0
    total_samples = int(sum(float(s["duration"]) for s in shots) * SR)
    voice_mix = np.zeros((total_samples, 2), dtype=np.float32)
    sfx_mix = np.zeros((total_samples, 2), dtype=np.float32)

    # 1. Render each shot segment to 1080x1920 30fps video-only MP4
    for idx, shot in enumerate(shots):
        dur = float(shot["duration"])
        seg_out = seg_dir / f"seg_{idx:02d}.mp4"
        stype = shot.get("type", "full")

        if stype == "split":
            top_clip = shot["top_clip"]
            bot_clip = shot["bottom_clip"]
            top_s = float(shot.get("top_start", 0.0))
            bot_s = float(shot.get("bottom_start", 0.0))
            fc = (
                f"[0:v]scale=1080:960:force_original_aspect_ratio=increase,"
                f"crop=1080:960,fps={FPS},setsar=1,"
                f"unsharp=5:5:0.85:5:5:0.0,eq=contrast=1.06:saturation=1.15[top];"
                f"[1:v]scale=1080:960:force_original_aspect_ratio=increase,"
                f"crop=1080:960,fps={FPS},setsar=1,"
                f"unsharp=5:5:0.85:5:5:0.0,eq=contrast=1.06:saturation=1.15[bot];"
                f"[top][bot]vstack=inputs=2[stk];"
                f"[stk][2:v]overlay=0:0:shortest=1[vout]"
            )
            run_ffmpeg([
                "-ss", f"{top_s:.3f}", "-t", f"{dur:.3f}", "-i", top_clip,
                "-ss", f"{bot_s:.3f}", "-t", f"{dur:.3f}", "-i", bot_clip,
                "-loop", "1", "-t", f"{dur:.3f}", "-i", str(divider_png),
                "-filter_complex", fc,
                "-map", "[vout]", "-an",
                "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
                str(seg_out),
            ])
            keep = shot.get("keep_audio", False)
            if keep in ("top", True):
                arr = _extract_clip_audio(top_clip, top_s, dur, aud_dir / f"clip_{idx}_top.wav")
                if arr is not None:
                    _overlay_audio(voice_mix, arr, cur_t, float(shot.get("audio_gain", 1.0)))
            elif keep == "bottom":
                arr = _extract_clip_audio(bot_clip, bot_s, dur, aud_dir / f"clip_{idx}_bot.wav")
                if arr is not None:
                    _overlay_audio(voice_mix, arr, cur_t, float(shot.get("audio_gain", 1.0)))
        else:
            clip = shot["clip"]
            c_start = float(shot.get("clip_start", 0.0))
            z0 = float(shot.get("zoom_start", 1.0))
            z1 = float(shot.get("zoom_end", 1.08))
            # Smooth zoom via frame-evaluated scale + center crop
            fc = (
                f"[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                f"crop=1080:1920,fps={FPS},setsar=1,"
                f"scale=w='trunc(iw*({z0:.3f}+({z1-z0:.3f})*t/{max(dur,0.1):.3f})/2)*2':"
                f"h='trunc(ih*({z0:.3f}+({z1-z0:.3f})*t/{max(dur,0.1):.3f})/2)*2':eval=frame,"
                f"crop=1080:1920,unsharp=5:5:0.90:5:5:0.0,eq=contrast=1.06:saturation=1.14[vout]"
            )
            run_ffmpeg([
                "-ss", f"{c_start:.3f}", "-t", f"{dur:.3f}", "-i", clip,
                "-filter_complex", fc,
                "-map", "[vout]", "-an",
                "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
                str(seg_out),
            ])
            if shot.get("keep_audio", False):
                arr = _extract_clip_audio(clip, c_start, dur, aud_dir / f"clip_{idx}.wav")
                if arr is not None:
                    _overlay_audio(voice_mix, arr, cur_t, float(shot.get("audio_gain", 1.0)))

        seg_paths.append(seg_out)
        cur_t += dur

    total_dur = cur_t

    # 2. Concatenate segments cleanly
    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in seg_paths),
        encoding="utf-8",
    )
    base_video = work_dir / "base_video.mp4"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(base_video)])

    # 3. Mix TTS tracks, SFX events, and ducked music bed
    for t_idx, tts in enumerate(storyboard.get("tts_tracks", [])):
        arr = _read_wav_resampled(Path(tts["path"]))
        _overlay_audio(voice_mix, arr, float(tts["at"]), float(tts.get("gain", 1.05)))

    for sfx in storyboard.get("sfx_events", []):
        p = Path(sfx["path"])
        if p.exists():
            arr = _read_wav_resampled(p)
            _overlay_audio(sfx_mix, arr, float(sfx["at"]), float(sfx.get("gain", 0.72)))

    music_spec = storyboard.get("music")
    music_mix = np.zeros((total_samples, 2), dtype=np.float32)
    if music_spec and Path(music_spec["path"]).exists():
        m_arr = _read_wav_resampled(Path(music_spec["path"]))
        m_start = int(float(music_spec.get("start", 0.0)) * SR)
        m_end = int(float(music_spec.get("end", total_dur)) * SR)
        m_end = min(total_samples, m_end)
        if m_end > m_start and len(m_arr) > 0:
            needed = m_end - m_start
            reps = (needed // len(m_arr)) + 1
            tiled = np.tile(m_arr, (reps, 1))[:needed]
            # Auto-duck music where voice energy is active
            v_slice = voice_mix[m_start:m_end]
            win = int(0.18 * SR)
            energy = np.convolve(np.mean(np.abs(v_slice), axis=1), np.ones(win) / win, mode="same")
            duck = np.where(energy > 0.015, float(music_spec.get("duck_gain", 0.16)), float(music_spec.get("gain", 0.58)))
            music_mix[m_start:m_end] = tiled * duck[:, None]

    final_audio = voice_mix + sfx_mix + music_mix
    # Soft-clip limiter at -0.5 dBFS
    peak = float(np.max(np.abs(final_audio)))
    if peak > 0.94:
        final_audio = np.tanh(final_audio / peak * 1.4) * 0.92
    mixed_wav = work_dir / "mixed_audio.wav"
    sf.write(str(mixed_wav), final_audio.astype(np.float32), SR)

    # 4. Generate RGBA overlay PNGs for captions & action labels, composite via filter_complex_script
    overlay_events: list[tuple[Path, float, float]] = []
    for c_idx, cap in enumerate(storyboard.get("captions", [])):
        s_t = float(cap["start"])
        e_t = float(cap["end"])
        if e_t <= s_t:
            continue
        words_spec = cap.get("words") or [{"text": cap["text"], "style": cap.get("style", "white")}]
        y_pos = int(cap.get("y", 930))
        fsize = int(cap.get("font_size", 86))
        pop_end = min(e_t, s_t + 0.07)
        p_pop = render_caption_png(words_spec, ov_dir / f"cap_{c_idx:02d}_pop.png", y_pos, fsize, scale=1.10)
        p_main = render_caption_png(words_spec, ov_dir / f"cap_{c_idx:02d}_main.png", y_pos, fsize, scale=1.00)
        overlay_events.append((p_pop, s_t, pop_end))
        if pop_end < e_t:
            overlay_events.append((p_main, pop_end, e_t))

    for l_idx, lbl in enumerate(storyboard.get("labels", [])):
        s_t = float(lbl["start"])
        e_t = float(lbl["end"])
        if e_t <= s_t:
            continue
        style = lbl.get("style", "action_green")
        y_pos = int(lbl.get("y", 955))
        fsize = int(lbl.get("font_size", 74))
        txt = lbl["text"]
        if not txt.startswith("*"):
            txt = f"*{txt}*"
        p_lbl = render_caption_png([{"text": txt, "style": style}], ov_dir / f"lbl_{l_idx:02d}.png", y_pos, fsize, scale=1.0, is_action=True)
        overlay_events.append((p_lbl, s_t, e_t))

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if not overlay_events:
        run_ffmpeg([
            "-i", str(base_video), "-i", str(mixed_wav),
            "-map", "0:v", "-map", "1:a",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ])
        return out_mp4

    inputs = ["-i", str(base_video), "-i", str(mixed_wav)]
    filter_lines = []
    prev = "[0:v]"
    for idx, (png_path, s_t, e_t) in enumerate(overlay_events):
        in_idx = idx + 2
        inputs.extend(["-i", str(png_path)])
        nxt = f"[v{idx}]" if idx < len(overlay_events) - 1 else "[vfinal]"
        filter_lines.append(f"{prev}[{in_idx}:v]overlay=0:0:enable='between(t,{s_t:.3f},{e_t:.3f})'{nxt}")
        prev = nxt

    run_ffmpeg([
        *inputs,
        "-filter_complex", ";".join(filter_lines),
        "-map", "[vfinal]", "-map", "1:a",
        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ])
    return out_mp4


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("storyboard", help="Path to storyboard JSON")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--work", required=True, help="Scratch working directory")
    args = parser.parse_args()

    sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
    res = render_storyboard(sb, Path(args.out), Path(args.work))
    print(f"Rendered: {res}")
