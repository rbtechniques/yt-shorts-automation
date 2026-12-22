"""Render a 1080x1920 30fps viral Marvel/DC comic narration Short and high-CTR shock thumbnail."""
import argparse
import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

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

SHOCK_WORDS = {
    "KILL", "KILLED", "DEAD", "DEATH", "RIP", "RIPPED", "TORE", "SNAP", "SNAPPED",
    "CHEST", "HEART", "BLOOD", "GUN", "GUNS", "TRIGGER", "BURN", "BURNED",
    "NUKE", "MURDER", "MURDERED", "SHRED", "CRUSHED", "STOMACH", "SUFFOCATE",
    "EXECUTED", "GOD", "MONSTER", "NIGHTMARE", "NEVER", "WORST", "FOREVER",
}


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


def _compose_panel_canvas(
    panel_path: Path,
    border_rgb: tuple[int, int, int] = (255, 255, 255),
    redact_center: bool = False,
    arrow_target: bool = False,
    full_bleed: bool = False,
) -> Image.Image:
    """Create a 1160x2060 overscanned dual-layer comic canvas (or clean full-bleed cover)."""
    cw, ch = 1160, 2060  # ~7.4% overscan for smooth Ken Burns pan/zoom without black edges
    with Image.open(panel_path) as src:
        panel = src.convert("RGB")

    if full_bleed:
        scale = max(cw / panel.width, ch / panel.height)
        resized = panel.resize((int(panel.width * scale), int(panel.height * scale)), Image.Resampling.LANCZOS)
        bx = (resized.width - cw) // 2
        by = (resized.height - ch) // 2
        return resized.crop((bx, by, bx + cw, by + ch))

    # Background: fill canvas, heavy blur, dark moody contrast
    scale_bg = max(cw / panel.width, ch / panel.height)
    bg = panel.resize((int(panel.width * scale_bg), int(panel.height * scale_bg)), Image.Resampling.LANCZOS)
    bx = (bg.width - cw) // 2
    by = (bg.height - ch) // 2
    bg = bg.crop((bx, by, bx + cw, by + ch))
    bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
    bg_arr = np.asarray(bg, dtype=np.float32) * 0.42
    # Add dark radial vignette on BG
    yy, xx = np.mgrid[0:ch, 0:cw]
    dist = np.sqrt(((xx - cw / 2) / (cw * 0.55)) ** 2 + ((yy - ch / 2) / (ch * 0.55)) ** 2)
    vig = np.clip(1.15 - dist * 0.55, 0.30, 1.0)[:, :, None]
    canvas = Image.fromarray(np.clip(bg_arr * vig, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")

    # Foreground crisp panel: fit within 1020x860 preserving aspect ratio & speech bubbles
    max_pw, max_ph = 1020, 860
    scale_fg = min(max_pw / panel.width, max_ph / panel.height)
    # Allow upscaling small panels cleanly, clamp huge ones
    pw = max(320, int(panel.width * scale_fg))
    ph = max(240, int(panel.height * scale_fg))
    fg = panel.resize((pw, ph), Image.Resampling.LANCZOS)

    if redact_center:
        # Pixelate + censor central dramatic zone to create high-curiosity open loop
        rx0, ry0 = int(pw * 0.24), int(ph * 0.26)
        rx1, ry1 = int(pw * 0.76), int(ph * 0.72)
        roi = fg.crop((rx0, ry0, rx1, ry1))
        pix = roi.resize((max(8, (rx1 - rx0) // 16), max(8, (ry1 - ry0) // 16)), Image.Resampling.BILINEAR)
        pix = pix.resize((rx1 - rx0, ry1 - ry0), Image.Resampling.NEAREST)
        fg.paste(pix, (rx0, ry0))
        fd = ImageDraw.Draw(fg)
        fd.rectangle([rx0, ry0, rx1, ry1], outline=(255, 40, 40), width=6)
        # Diagonal warning stripe + "CENSORED" tag
        tag_f = _font(FONT_IMPACT, max(34, pw // 14))
        txt = "CENSORED"
        tb = fd.textbbox((0, 0), txt, font=tag_f)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        cx, cy = (rx0 + rx1) // 2, (ry0 + ry1) // 2
        fd.rectangle([cx - tw // 2 - 18, cy - th // 2 - 10, cx + tw // 2 + 18, cy + th // 2 + 14], fill=(220, 15, 25))
        fd.text((cx - tw // 2, cy - th // 2 - 4), txt, font=tag_f, fill=(255, 255, 255))

    # Drop shadow + glowing comic border
    px = (cw - pw) // 2
    py = int(ch * 0.455) - ph // 2  # Place panel cleanly below top banner & above captions

    shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rectangle([px - 6, py + 12, px + pw + 6, py + ph + 24], fill=(0, 0, 0, 210))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=18))
    canvas = Image.alpha_composite(canvas, shadow)

    # Subtle outer border glow
    glow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rectangle([px - 6, py - 6, px + pw + 6, py + ph + 6], outline=(*border_rgb, 200), width=10)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=8))
    canvas = Image.alpha_composite(canvas, glow)

    canvas.paste(fg, (px, py))
    cd = ImageDraw.Draw(canvas)
    cd.rectangle([px - 3, py - 3, px + pw + 3, py + ph + 3], outline=(*border_rgb, 255), width=6)

    if arrow_target:
        if redact_center:
            # Point bold red arrow directly at the top-left corner of the CENSORED box (no overlapping circle over text)
            tx, ty = px + int(pw * 0.24), py + int(ph * 0.26)
            ax0, ay0 = px + 36, py - 60
            ax1, ay1 = tx - 8, ty - 8
            cd.line([(ax0, ay0), (ax1, ay1)], fill=(255, 30, 30, 255), width=14)
            ang = math.atan2(ay1 - ay0, ax1 - ax0)
            ah = 34
            p1 = (ax1 - ah * math.cos(ang - 0.55), ay1 - ah * math.sin(ang - 0.55))
            p2 = (ax1 - ah * math.cos(ang + 0.55), ay1 - ah * math.sin(ang + 0.55))
            cd.polygon([(ax1, ay1), p1, p2], fill=(255, 30, 30, 255))
        else:
            # High-CTR glowing red circle + bold arrow pointing toward panel center
            cx, cy = px + int(pw * 0.52), py + int(ph * 0.48)
            rad = max(55, min(pw, ph) // 5)
            cd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(255, 30, 30, 255), width=10)
            ax0, ay0 = px + 40, py - 55
            ax1, ay1 = cx - int(rad * 0.78), cy - int(rad * 0.78)
            cd.line([(ax0, ay0), (ax1, ay1)], fill=(255, 30, 30, 255), width=14)
            ang = math.atan2(ay1 - ay0, ax1 - ax0)
            ah = 34
            p1 = (ax1 - ah * math.cos(ang - 0.55), ay1 - ah * math.sin(ang - 0.55))
            p2 = (ax1 - ah * math.cos(ang + 0.55), ay1 - ah * math.sin(ang + 0.55))
            cd.polygon([(ax1, ay1), p1, p2], fill=(255, 30, 30, 255))

    return canvas.convert("RGB")


def render_shock_thumbnail(
    panel_path: Path,
    hook_banner: str,
    issue_text: str,
    out_landscape_jpg: Path,
    out_vertical_jpg: Path,
    redact_center: bool = True,
    cover_style: str = "full_bleed",
    cover_art_path: Path | None = None,
) -> tuple[Path, Path]:
    """Generate high-CTR comic thumbnails (1280x720 landscape + 1080x1920 Shorts cover)."""
    art_src = cover_art_path if (cover_art_path and cover_art_path.exists()) else panel_path

    if cover_style == "full_bleed":
        from PIL import ImageEnhance

        with Image.open(art_src) as src:
            img = src.convert("RGB")
        img = ImageEnhance.Contrast(img).enhance(1.06)
        img = ImageEnhance.Color(img).enhance(1.12)

        # 1. Clean 1080x1920 full-bleed comic cover (zero text/censor clutter)
        sc_v = max(W / img.width, H / img.height)
        vert = img.resize((int(img.width * sc_v), int(img.height * sc_v)), Image.Resampling.LANCZOS)
        vx = (vert.width - W) // 2
        vy = (vert.height - H) // 2
        vert = vert.crop((vx, vy, vx + W, vy + H))
        out_vertical_jpg.parent.mkdir(parents=True, exist_ok=True)
        vert.save(out_vertical_jpg, quality=95)

        # 2. Clean 1280x720 landscape thumbnail (edge-density focal crop biased slightly upward for faces)
        tw, th = 1280, 720
        sc_l = max(tw / img.width, th / img.height)
        land = img.resize((int(img.width * sc_l), int(img.height * sc_l)), Image.Resampling.LANCZOS)
        lx = (land.width - tw) // 2
        slack_y = max(0, land.height - th)
        if slack_y > 0:
            gray = np.asarray(land.convert("L"), dtype=np.float32)
            row_energy = np.abs(np.diff(gray, axis=1)).mean(axis=1) + np.abs(np.diff(gray, axis=0, prepend=gray[:1])).mean(axis=1)
            best_ly = int(slack_y * 0.20)
            best_score = -1.0
            for frac in (0.08, 0.16, 0.24, 0.34, 0.45):
                cand_y = min(slack_y, int(slack_y * frac))
                band = row_energy[cand_y:cand_y + th]
                # Slight preference for upper third where faces/heads usually appear
                score = float(band.mean()) * (1.06 - 0.18 * frac)
                if score > best_score:
                    best_score = score
                    best_ly = cand_y
            ly = best_ly
        else:
            ly = 0
        land = land.crop((lx, ly, lx + tw, ly + th))
        out_landscape_jpg.parent.mkdir(parents=True, exist_ok=True)
        land.save(out_landscape_jpg, quality=95)
        return out_landscape_jpg, out_vertical_jpg

    # Legacy shock_banner style
    # 1. Vertical 1080x1920 cover
    vert = _compose_panel_canvas(
        panel_path,
        border_rgb=(255, 35, 35),
        redact_center=redact_center,
        arrow_target=True,
    ).resize((W, H), Image.Resampling.LANCZOS).convert("RGBA")

    vd = ImageDraw.Draw(vert)
    f_big = _font(FONT_IMPACT, 88)
    f_sub = _font(FONT_ARIAL_BOLD, 40)

    # Top shock banner
    lines = _wrap_text(vd, hook_banner.upper(), f_big, 920)
    y = 190
    for ln in lines:
        bbox = vd.textbbox((0, 0), ln, font=f_big, stroke_width=6)
        lw = bbox[2] - bbox[0]
        vd.text(((W - lw) // 2 + 4, y + 6), ln, font=f_big, fill=(0, 0, 0, 220), stroke_width=8, stroke_fill=(0, 0, 0, 220))
        vd.text(((W - lw) // 2, y), ln, font=f_big, fill=(255, 230, 0, 255), stroke_width=6, stroke_fill=(18, 18, 18, 255))
        y += 96

    # Bottom urgency badge
    badge = "WAIT FOR THE FULL PANEL..."
    bb = vd.textbbox((0, 0), badge, font=f_sub)
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    bx0 = (W - bw) // 2 - 28
    by0 = 1440
    vd.rounded_rectangle([bx0, by0, bx0 + bw + 56, by0 + bh + 28], radius=16, fill=(220, 20, 25, 245), outline=(255, 255, 255, 255), width=4)
    vd.text(((W - bw) // 2, by0 + 10), badge, font=f_sub, fill=(255, 255, 255, 255))

    out_vertical_jpg.parent.mkdir(parents=True, exist_ok=True)
    vert.convert("RGB").save(out_vertical_jpg, quality=94)

    # 2. 1280x720 Landscape thumbnail (for watch/search/channel page)
    tw, th = 1280, 720
    with Image.open(panel_path) as src:
        panel = src.convert("RGB")
    sc = max(tw / panel.width, th / panel.height)
    bg = panel.resize((int(panel.width * sc), int(panel.height * sc)), Image.Resampling.LANCZOS)
    bg = bg.crop(((bg.width - tw) // 2, (bg.height - th) // 2, (bg.width - tw) // 2 + tw, (bg.height - th) // 2 + th))
    if redact_center:
        rx0, ry0, rx1, ry1 = int(tw * 0.38), int(th * 0.24), int(tw * 0.78), int(th * 0.76)
        roi = bg.crop((rx0, ry0, rx1, ry1))
        pix = roi.resize((18, 12), Image.Resampling.BILINEAR).resize((rx1 - rx0, ry1 - ry0), Image.Resampling.NEAREST)
        bg.paste(pix, (rx0, ry0))
    land = bg.convert("RGBA")
    # Dark left gradient for readable text
    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    arr = np.zeros((th, tw, 4), dtype=np.uint8)
    alpha_x = np.linspace(215, 20, tw).astype(np.uint8)[None, :]
    arr[:, :, 3] = alpha_x
    land = Image.alpha_composite(land, Image.fromarray(arr, mode="RGBA"))

    ld = ImageDraw.Draw(land)
    f_lbig = _font(FONT_IMPACT, 86)
    f_lsub = _font(FONT_ARIAL_BOLD, 34)
    if redact_center:
        ld.ellipse([int(tw * 0.45), int(th * 0.22), int(tw * 0.75), int(th * 0.74)], outline=(255, 30, 30, 255), width=10)
    ty = 135
    for ln in _wrap_text(ld, hook_banner.upper(), f_lbig, 620):
        ld.text((54, ty), ln, font=f_lbig, fill=(255, 230, 0, 255), stroke_width=6, stroke_fill=(10, 10, 10, 255))
        ty += 96
    itxt = issue_text.upper()
    sub_sz = 34
    f_lsub_fit = _font(FONT_ARIAL_BOLD, sub_sz)
    ib = ld.textbbox((0, 0), itxt, font=f_lsub_fit)
    while (ib[2] - ib[0]) > (tw - 160) and sub_sz > 22:
        sub_sz -= 2
        f_lsub_fit = _font(FONT_ARIAL_BOLD, sub_sz)
        ib = ld.textbbox((0, 0), itxt, font=f_lsub_fit)
    iw, ih = ib[2] - ib[0], ib[3] - ib[1]
    ld.rounded_rectangle([54, ty + 20, 54 + iw + 40, ty + 20 + ih + 26], radius=12, fill=(220, 20, 25, 245))
    ld.text((74, ty + 31), itxt, font=f_lsub_fit, fill=(255, 255, 255, 255))

    out_landscape_jpg.parent.mkdir(parents=True, exist_ok=True)
    land.convert("RGB").save(out_landscape_jpg, quality=94)
    return out_landscape_jpg, out_vertical_jpg


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split()
    lines, cur = [], []
    for w in words:
        cand = " ".join(cur + [w])
        bbox = draw.textbbox((0, 0), cand, font=font, stroke_width=6)
        if cur and (bbox[2] - bbox[0]) > max_w:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def render_karaoke_caption_png(
    words_in_beat: list[str],
    active_idx: int,
    out_path: Path,
    y_center: int = 1390,
    font_size: int = 84,
) -> Path:
    """Render a 1-3 word caption phrase with viral yellow/red highlight on the currently spoken word."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    tmp = ImageDraw.Draw(canvas)
    fnt = _font(FONT_IMPACT, font_size)
    fnt_active = _font(FONT_IMPACT, int(font_size * 1.12))
    space_w = int(font_size * 0.28)
    max_line_w = 900

    measured = []
    for i, raw in enumerate(words_in_beat):
        tok = raw.upper()
        clean = tok.strip(".,!?;:\"'—-")
        is_act = i == active_idx
        tf = fnt_active if is_act else fnt
        bbox = tmp.textbbox((0, 0), tok, font=tf, stroke_width=6)
        measured.append({
            "text": tok,
            "clean": clean,
            "active": is_act,
            "font": tf,
            "w": bbox[2] - bbox[0],
            "h": bbox[3] - bbox[1],
        })

    lines: list[list[dict]] = []
    cur: list[dict] = []
    cur_w = 0
    for m in measured:
        add_w = m["w"] + (space_w if cur else 0)
        if cur and cur_w + add_w > max_line_w:
            lines.append(cur)
            cur = [m]
            cur_w = m["w"]
        else:
            cur.append(m)
            cur_w += add_w
    if cur:
        lines.append(cur)

    line_h = int(font_size * 1.18)
    start_y = y_center - (line_h * len(lines)) // 2

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd, sd, fd = ImageDraw.Draw(glow), ImageDraw.Draw(shadow), ImageDraw.Draw(fg)

    for li, line in enumerate(lines):
        lw = sum(x["w"] for x in line) + space_w * max(0, len(line) - 1)
        x = (W - lw) // 2
        y = start_y + li * line_h
        for m in line:
            txt, tf = m["text"], m["font"]
            # Vertically align active slightly larger word
            y_off = -5 if m["active"] else 0
            sd.text((x + 5, y + y_off + 7), txt, font=tf, fill=(0, 0, 0, 225), stroke_width=7, stroke_fill=(0, 0, 0, 225))
            if m["active"]:
                is_shock = m["clean"] in SHOCK_WORDS
                fill_c = (255, 42, 42, 255) if is_shock else (255, 232, 0, 255)
                glow_c = (255, 30, 30, 230) if is_shock else (255, 210, 0, 210)
                gd.text((x, y + y_off), txt, font=tf, fill=glow_c, stroke_width=10, stroke_fill=glow_c)
                fd.text((x, y + y_off), txt, font=tf, fill=fill_c, stroke_width=6, stroke_fill=(12, 12, 12, 255))
            else:
                fd.text((x, y), txt, font=tf, fill=(255, 255, 255, 255), stroke_width=6, stroke_fill=(12, 12, 12, 255))
            x += m["w"] + space_w

    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=6))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=12))
    canvas = Image.alpha_composite(canvas, shadow)
    canvas = Image.alpha_composite(canvas, glow)
    canvas = Image.alpha_composite(canvas, fg)
    canvas.save(out_path)
    return out_path


def render_phase_pill_png(issue_text: str, phase_text: str, accent_rgb: tuple[int, int, int], out_path: Path) -> Path:
    """Render top issue credit + current story phase pill inside the Shorts safe zone."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    f_issue = _font(FONT_ARIAL_BOLD, 30)
    f_phase = _font(FONT_ARIAL_BOLD_ITALIC, 38)

    # Issue header
    itxt = issue_text.upper()
    ib = d.textbbox((0, 0), itxt, font=f_issue)
    iw = ib[2] - ib[0]
    d.text(((W - iw) // 2 + 2, 162), itxt, font=f_issue, fill=(0, 0, 0, 200))
    d.text(((W - iw) // 2, 160), itxt, font=f_issue, fill=(225, 230, 240, 245))

    # Phase pill
    ptxt = phase_text.upper()
    pb = d.textbbox((0, 0), ptxt, font=f_phase)
    pw, ph = pb[2] - pb[0], pb[3] - pb[1]
    px0 = (W - pw) // 2 - 26
    py0 = 212
    d.rounded_rectangle(
        [px0, py0, px0 + pw + 52, py0 + ph + 24],
        radius=18,
        fill=(15, 18, 26, 225),
        outline=(*accent_rgb, 255),
        width=4,
    )
    d.text(((W - pw) // 2, py0 + 9), ptxt, font=f_phase, fill=(255, 255, 255, 255))
    canvas.save(out_path)
    return out_path


def render_top_banner_png(text: str, out_path: Path) -> Path:
    """Render bold yellow/red hook headline banner for opening shock hook."""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    f_big = _font(FONT_IMPACT, 70)
    lines = _wrap_text(d, text.upper(), f_big, 940)
    y = 278 if len(lines) == 1 else 268
    for ln in lines:
        bb = d.textbbox((0, 0), ln, font=f_big, stroke_width=6)
        lw = bb[2] - bb[0]
        d.text(((W - lw) // 2 + 4, y + 6), ln, font=f_big, fill=(0, 0, 0, 220), stroke_width=8, stroke_fill=(0, 0, 0, 220))
        d.text(((W - lw) // 2, y), ln, font=f_big, fill=(255, 230, 0, 255), stroke_width=6, stroke_fill=(15, 15, 15, 255))
        y += 78
    canvas.save(out_path)
    return out_path


def _read_wav_resampled(wav_path: Path) -> np.ndarray:
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if sr != SR:
        new_len = int(len(data) * SR / sr)
        x_old = np.linspace(0, 1, len(data))
        x_new = np.linspace(0, 1, new_len)
        return np.column_stack([np.interp(x_new, x_old, data[:, c]) for c in range(2)]).astype(np.float32)
    return data


def _overlay_audio(mix: np.ndarray, stem: np.ndarray, at_sec: float, gain: float = 1.0) -> None:
    idx = max(0, int(at_sec * SR))
    if idx >= len(mix):
        return
    take = min(len(stem), len(mix) - idx)
    if take > 0:
        mix[idx:idx + take] += stem[:take] * gain


def render_comic_storyboard(storyboard: dict[str, Any], out_mp4: Path, work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = work_dir / "segments"
    ov_dir = work_dir / "overlays"
    canvas_dir = work_dir / "canvases"
    seg_dir.mkdir(exist_ok=True)
    ov_dir.mkdir(exist_ok=True)
    canvas_dir.mkdir(exist_ok=True)

    shots = storyboard["shots"]
    seg_paths: list[Path] = []
    cur_t = 0.0
    total_dur = sum(float(s["duration"]) for s in shots)
    total_samples = int(total_dur * SR) + SR
    voice_mix = np.zeros((total_samples, 2), dtype=np.float32)
    sfx_mix = np.zeros((total_samples, 2), dtype=np.float32)

    # 1. Render each comic panel beat with smooth Ken Burns zoom/pan (+ optional flash/shake)
    for idx, shot in enumerate(shots):
        dur = float(shot["duration"])
        panel_p = Path(shot["panel"])
        border_rgb = tuple(shot.get("border_rgb", [255, 255, 255]))
        canvas_p = canvas_dir / f"canvas_{idx:02d}.png"
        _compose_panel_canvas(
            panel_p,
            border_rgb=border_rgb,
            redact_center=bool(shot.get("redact", False)),
            arrow_target=bool(shot.get("arrow", False)),
            full_bleed=bool(shot.get("full_bleed", False)),
        ).save(canvas_p)

        z0 = float(shot.get("zoom_start", 1.00))
        z1 = float(shot.get("zoom_end", 1.07))
        pan_dir = shot.get("pan_dir", "center")
        # Overscanned canvas is 1160x2060 -> crop out 1080x1920 with smooth pan + zoom
        if pan_dir == "left":
            x_expr = f"(iw-ow)*0.65 - (iw-ow)*0.30*t/{max(dur,0.1):.3f}"
        elif pan_dir == "right":
            x_expr = f"(iw-ow)*0.35 + (iw-ow)*0.30*t/{max(dur,0.1):.3f}"
        else:
            x_expr = "(iw-ow)/2"

        shake = ""
        if shot.get("shake"):
            shake = "+10*sin(t*55)*exp(-t*4)"

        flash_filter = ""
        if shot.get("flash"):
            # Brief 0.14s bright impact flash at start of shot
            flash_filter = ",eq=brightness='if(lt(t,0.14),0.38*(1-t/0.14),0)':eval=frame"

        fc = (
            f"[0:v]fps={FPS},setsar=1,"
            f"scale=w='trunc(iw*({z0:.3f}+({z1-z0:.3f})*t/{max(dur,0.1):.3f})/2)*2':"
            f"h='trunc(ih*({z0:.3f}+({z1-z0:.3f})*t/{max(dur,0.1):.3f})/2)*2':eval=frame,"
            f"crop=1080:1920:x='{x_expr}{shake}':y='(ih-oh)/2{shake}',"
            f"eq=contrast=1.06:saturation=1.12{flash_filter}[vout]"
        )
        seg_out = seg_dir / f"seg_{idx:02d}.mp4"
        run_ffmpeg([
            "-loop", "1", "-t", f"{dur:.3f}", "-i", str(canvas_p),
            "-filter_complex", fc,
            "-map", "[vout]", "-an",
            "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
            str(seg_out),
        ])
        seg_paths.append(seg_out)
        cur_t += dur

    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_paths), encoding="utf-8")
    base_video = work_dir / "base_video.mp4"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(base_video)])

    # 2. Mix voiceover, SFX, and auto-ducked tension music bed
    exact_samples = int(cur_t * SR)
    voice_mix = voice_mix[:exact_samples]
    sfx_mix = sfx_mix[:exact_samples]

    for tts in storyboard.get("tts_tracks", []):
        arr = _read_wav_resampled(Path(tts["path"]))
        _overlay_audio(voice_mix, arr, float(tts["at"]), float(tts.get("gain", 1.15)))

    for sfx in storyboard.get("sfx_events", []):
        p = Path(sfx["path"])
        if p.exists():
            arr = _read_wav_resampled(p)
            _overlay_audio(sfx_mix, arr, float(sfx["at"]), float(sfx.get("gain", 0.72)))

    music_mix = np.zeros((exact_samples, 2), dtype=np.float32)
    music_spec = storyboard.get("music")
    if music_spec and Path(music_spec["path"]).exists():
        m_arr = _read_wav_resampled(Path(music_spec["path"]))
        if len(m_arr) > 0:
            reps = (exact_samples // len(m_arr)) + 1
            tiled = np.tile(m_arr, (reps, 1))[:exact_samples]
            win = int(0.18 * SR)
            energy = np.convolve(np.mean(np.abs(voice_mix), axis=1), np.ones(win) / win, mode="same")
            duck = np.where(energy > 0.012, float(music_spec.get("duck_gain", 0.16)), float(music_spec.get("gain", 0.42)))
            music_mix = tiled * duck[:, None]

    final_audio = voice_mix + sfx_mix + music_mix
    peak = float(np.max(np.abs(final_audio)))
    if peak > 0.94:
        final_audio = np.tanh(final_audio / peak * 1.35) * 0.92
    mixed_wav = work_dir / "mixed_audio.wav"
    sf.write(str(mixed_wav), final_audio.astype(np.float32), SR)

    # 3. Generate RGBA overlays: phase pills, hook banner, and word-by-word karaoke captions
    overlay_events: list[tuple[Path, float, float]] = []

    for p_idx, ph in enumerate(storyboard.get("phases", [])):
        p_png = ov_dir / f"phase_{p_idx:02d}.png"
        render_phase_pill_png(storyboard["issue"], ph["label"], tuple(ph.get("rgb", [255, 50, 50])), p_png)
        overlay_events.append((p_png, float(ph["start"]), float(ph["end"])))

    if storyboard.get("hook_banner_overlay"):
        hb = storyboard["hook_banner_overlay"]
        hb_png = ov_dir / "hook_banner.png"
        render_top_banner_png(hb["text"], hb_png)
        overlay_events.append((hb_png, float(hb["start"]), float(hb["end"])))

    # Word-by-word active-word highlighted captions
    for b_idx, beat in enumerate(storyboard.get("karaoke_beats", [])):
        words = beat["words"]  # list of {word, start, end}
        toks = [w["word"] for w in words]
        for wi, w in enumerate(words):
            s_t = float(w["start"])
            # Extend slightly to next word start to avoid flicker
            if wi + 1 < len(words):
                e_t = max(float(w["end"]), float(words[wi + 1]["start"]))
            else:
                e_t = max(float(w["end"]), s_t + 0.18)
            if e_t <= s_t:
                continue
            cap_png = ov_dir / f"cap_{b_idx:03d}_{wi:02d}.png"
            render_karaoke_caption_png(toks, wi, cap_png, y_center=int(beat.get("y", 1390)), font_size=int(beat.get("font_size", 84)))
            overlay_events.append((cap_png, s_t, e_t))

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if not overlay_events:
        run_ffmpeg([
            "-i", str(base_video), "-i", str(mixed_wav),
            "-map", "0:v", "-map", "1:a",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ])
        return out_mp4

    # Fast ROI alpha-compositing via PyAV + NumPy piped straight to FFmpeg (handles 100+ overlays cleanly)
    import av

    prepared_overlays = []
    for png_path, s_t, e_t in overlay_events:
        with Image.open(png_path) as ov_im:
            rgba = np.asarray(ov_im.convert("RGBA"))
        ys, xs = np.where(rgba[:, :, 3] > 0)
        if len(ys) == 0:
            continue
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        crop = rgba[y0:y1, x0:x1]
        alpha = (crop[:, :, 3:4].astype(np.float32)) / 255.0
        fg_rgb = crop[:, :, :3].astype(np.float32) * alpha
        inv_alpha = 1.0 - alpha
        prepared_overlays.append((s_t, e_t, y0, y1, x0, x1, fg_rgb, inv_alpha))

    enc_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
        "-i", str(mixed_wav),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with av.open(str(base_video)) as container:
            for f_idx, frame in enumerate(container.decode(video=0)):
                t_sec = f_idx / float(FPS)
                arr = frame.to_ndarray(format="rgb24").copy()
                for s_t, e_t, y0, y1, x0, x1, fg_rgb, inv_alpha in prepared_overlays:
                    if s_t <= t_sec < e_t:
                        roi = arr[y0:y1, x0:x1].astype(np.float32)
                        arr[y0:y1, x0:x1] = np.clip(fg_rgb + roi * inv_alpha, 0, 255).astype(np.uint8)
                proc.stdin.write(arr.tobytes())
        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="replace")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg encode failed (code {ret}):\n{stderr_out}")
    except Exception:
        proc.kill()
        raise
    return out_mp4


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("storyboard")
    parser.add_argument("--out", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
    print(render_comic_storyboard(sb, Path(args.out), Path(args.work)))
