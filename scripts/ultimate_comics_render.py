"""Ultimate Video Editor skill renderer for 1080x1920 30fps Marvel/DC Comic Shorts."""
import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30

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

PROPER_NOUN_FIXES = {
    "deathstroke": "Deathstroke",
    "death": None,  # contextual; leave unless needed
    "spiderman": "Spider-Man",
    "batman": "Batman",
    "superman": "Superman",
    "ironman": "Iron Man",
    "darkseid": "Darkseid",
    "thanos": "Thanos",
    "galactus": "Galactus",
    "zatanna": "Zatanna",
    "joker": "Joker",
    "flash": "Flash",
    "wolverine": "Wolverine",
    "deadpool": "Deadpool",
    "nightwing": "Nightwing",
    "gotham": "Gotham",
    "metropolis": "Metropolis",
    "asgard": "Asgard",
    "mjolnir": "Mjolnir",
    "jarnbjorn": "Jarnbjorn",
    "kryptonite": "Kryptonite",
    "dionesium": "Dionesium",
    "lazarus": "Lazarus",
    "beyonders": "Beyonders",
    "beyonder": "Beyonder",
    "battleworld": "Battleworld",
    "incursion": "Incursion",
    "incursions": "Incursions",
    "doom": "Doom",
    "doomgard": "Doomgard",
    "doomsday": "Doomsday",
    "odinson": "Odinson",
    "valhalla": "Valhalla",
    "hyperion": "Hyperion",
    "namor": "Namor",
    "wakanda": "Wakanda",
    "kang": "Kang",
    "loki": "Loki",
    "xmen": "X-Men",
    "magneto": "Magneto",
    "celestials": "Celestials",
    "celestial": "Celestial",
    "tribunal": "Tribunal",
    "multiverse": "Multiverse",
    "illuminati": "Illuminati",
    "avengers": "Avengers",
    "franklin": "Franklin",
    "valeria": "Valeria",
    "rabum": "Rabum",
    "alal": "Alal",
    "sentry": "Sentry",
    "punisher": "Punisher",
    "kingpin": "Kingpin",
    "modok": "MODOK",
    "groot": "Groot",
    "starlord": "Star-Lord",
    "quill": "Quill",
    "deadlands": "Deadlands",
    "latveria": "Latveria",
}

SHOCK_WORDS = {
    "KILL", "KILLED", "DEAD", "DEATH", "RIP", "RIPPED", "TORE", "SNAP", "SNAPPED",
    "CHEST", "HEART", "BLOOD", "ERASE", "ERASED", "BURN", "BURNED", "BURNING",
    "WIPED", "CRUSHED", "SHATTERED", "DESTROYED", "EXPLODED", "MURDER", "MURDERED",
    "EXECUTED", "GOD", "GODS", "MONSTER", "OMNIPOTENT", "SECRET", "TWIST",
    "DOOM", "BEYONDERS", "THANOS", "GALACTUS", "TRIBUNAL", "NEVER", "FOREVER",
    "ALONE", "BETRAYED", "REBELLION", "WAR", "SUICIDE", "DUST", "VAPORIZED",
    "TOOTHPICK", "CHEESEBURGER", "BOMB", "DETONATED", "FORBIDDEN", "WORTHY",
}

VISUAL_PRESETS: dict[str, dict[str, Any]] = {
    "crimson_clash": {
        "borders": [[255, 42, 42], [255, 130, 30], [255, 32, 65], [255, 215, 0]],
        "bg_tint": (14, 6, 8),
        "bg_blend": 0.72,
        "transition": "smoothleft",
        "accent_ass": "&H003838FF&",
    },
    "cosmic_void": {
        "borders": [[85, 200, 255], [140, 85, 255], [255, 80, 140], [0, 235, 255]],
        "bg_tint": (6, 8, 18),
        "bg_blend": 0.74,
        "transition": "wipeleft",
        "accent_ass": "&H00FF9638&",
    },
    "doom_obsidian": {
        "borders": [[55, 215, 115], [160, 180, 195], [40, 235, 120], [240, 205, 80]],
        "bg_tint": (6, 12, 9),
        "bg_blend": 0.76,
        "transition": "fadeblack",
        "accent_ass": "&H0055FF66&",
    },
    "golden_legacy": {
        "borders": [[255, 205, 55], [255, 135, 35], [255, 225, 95], [255, 90, 45]],
        "bg_tint": (14, 10, 5),
        "bg_blend": 0.70,
        "transition": "circleopen",
        "accent_ass": "&H003088FF&",
    },
}


def _run(cmd: list[str], desc: str = "") -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"FFmpeg failed ({desc}): exit {res.returncode}\n"
            f"CMD: {' '.join(cmd)}\nSTDERR:\n{res.stderr[-2500:]}"
        )
    return res


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    for cand in (path, FONT_ARIAL_BOLD):
        try:
            return ImageFont.truetype(cand, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _largest_contiguous_run(mask: np.ndarray, max_gap: int = 12) -> tuple[int, int] | None:
    """Return (start, end) of the largest nearly-contiguous True run in a 1D boolean mask."""
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return None
    best_s, best_e = int(idx[0]), int(idx[0])
    cur_s, cur_e = int(idx[0]), int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - cur_e <= max_gap:
            cur_e = i
        else:
            if (cur_e - cur_s) > (best_e - best_s):
                best_s, best_e = cur_s, cur_e
            cur_s, cur_e = i, i
    if (cur_e - cur_s) > (best_e - best_s):
        best_s, best_e = cur_s, cur_e
    return best_s, best_e + 1


def clean_comic_panel_image(src_path: Path, out_path: Path) -> Path:
    """Crop out blurred YouTube sidebars, solid margins, and corner watermarks."""
    with Image.open(src_path) as im:
        rgb = im.convert("RGB")

    arr = np.asarray(rgb, dtype=np.float32)
    h, w, _ = arr.shape

    # Mask out bottom-right watermark corner (16% width x 22% height) when measuring sharpness
    if h < 16 or w < 16:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_path)
        return out_path
    gray = arr.mean(axis=2)
    dy_map = np.abs(np.diff(gray, axis=0))
    dx_map = np.abs(np.diff(gray, axis=1))
    wm_y = max(2, int(h * 0.78))
    wm_x = max(2, int(w * 0.84))
    dy_map[wm_y - 1:, wm_x:] = 0.0
    dx_map[wm_y:, wm_x - 1:] = 0.0

    dy = dy_map.mean(axis=0)  # edge sharpness per column
    dx = dx_map.mean(axis=1)  # edge sharpness per row
    col_std = gray[:wm_y, :].std(axis=0)
    row_std = gray[:, :wm_x].std(axis=1)

    col_thresh = max(3.5, float(np.percentile(dy, 75)) * 0.42)
    row_thresh = max(3.0, float(np.percentile(dx, 75)) * 0.34)

    col_run = _largest_contiguous_run((dy > col_thresh) & (col_std > 14.0), max_gap=18)
    row_run = _largest_contiguous_run((dx > row_thresh) & (row_std > 14.0), max_gap=18)

    x0, x1 = col_run if col_run else (0, w)
    y0, y1 = row_run if row_run else (0, h)

    # Apply crop if it keeps a substantial comic panel
    if (x1 - x0) >= w * 0.30 and (y1 - y0) >= h * 0.32:
        rgb = rgb.crop((x0, y0, x1, y1))

    # Trim tiny outer edge borders (2%) to eliminate residual frame slivers
    if rgb.width >= 600 and rgb.height >= 450:
        cw, ch = rgb.size
        rgb = rgb.crop((int(cw * 0.015), int(ch * 0.015), int(cw * 0.985), int(ch * 0.985)))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgb.save(out_path)
    return out_path


def _split_subpanels(img_path: Path, out_dir: Path, stem: str) -> list[Path]:
    """Split a comic page along strong horizontal or vertical gutters into crisp sub-panels."""
    with Image.open(img_path) as im:
        rgb = im.convert("RGB")
    w, h = rgb.size
    if w < 520 or h < 420:
        return [img_path]

    gray = np.asarray(rgb.convert("L"), dtype=np.float32)
    row_std = gray.std(axis=1)
    row_mean = gray.mean(axis=1)
    white_gutter = (row_std < 4.5) & (row_mean > 248.0)
    black_gutter = (row_std < 4.5) & (row_mean < 10.0)

    # Look for a crisp, strictly contiguous horizontal gutter near middle (28%..72% height)
    mid_lo, mid_hi = int(h * 0.28), int(h * 0.72)
    best_run: tuple[int, int] | None = None
    for mask in (white_gutter, black_gutter):
        run = _largest_contiguous_run(mask[mid_lo:mid_hi], max_gap=1)
        if run is not None and (best_run is None or (run[1] - run[0]) > (best_run[1] - best_run[0])):
            best_run = run
    if best_run is not None and (best_run[1] - best_run[0]) >= 10:
        g_start, g_end = best_run
        cut_y = mid_lo + (g_start + g_end) // 2
        top = rgb.crop((0, 0, w, max(10, cut_y - 4)))
        bot = rgb.crop((0, min(h - 10, cut_y + 4), w, h))
        res: list[Path] = []
        for idx, sub in enumerate((top, bot)):
            if sub.width >= 320 and sub.height >= 240 and float(np.asarray(sub).std()) > 20.0:
                p = out_dir / f"{stem}_sub{idx}.png"
                sub.save(p)
                res.append(p)
        if len(res) >= 2:
            return res

    return [img_path]


def prepare_story_panels(storyboard: dict[str, Any], work_dir: Path) -> dict[str, str]:
    """Clean raw panels referenced in storyboard and optionally expand into sub-panels."""
    clean_dir = work_dir / "clean_panels"
    clean_dir.mkdir(parents=True, exist_ok=True)
    cleaned_map: dict[str, str] = {}
    sub_map: dict[str, list[str]] = {}

    unique_panels = []
    for sh in storyboard.get("shots", []):
        p = sh["panel"]
        if p not in cleaned_map:
            idx = len(unique_panels)
            raw_p = Path(p)
            out_p = clean_dir / f"clean_{idx:02d}.png"
            clean_comic_panel_image(raw_p, out_p)
            cleaned_map[p] = str(out_p)
            subs = _split_subpanels(out_p, clean_dir, f"clean_{idx:02d}")
            sub_map[p] = [str(s) for s in subs]
            unique_panels.append(p)

    # Remap shots cleanly, rotating sub-panels when consecutive shots share the same raw panel
    seen_counts: dict[str, int] = {}
    for sh in storyboard.get("shots", []):
        orig = sh["panel"]
        subs = sub_map.get(orig, [cleaned_map[orig]])
        c = seen_counts.get(orig, 0)
        sh["panel"] = subs[c % len(subs)]
        seen_counts[orig] = c + 1

    return cleaned_map


def _apply_focal_crop(panel: Image.Image, focal: str) -> Image.Image:
    """Create distinct framing crops when a panel is reused across narrative acts."""
    if not focal or focal == "full":
        return panel
    w, h = panel.size
    if w < 320 or h < 260:
        return panel
    if focal == "upper":
        return panel.crop((0, 0, w, int(h * 0.68)))
    if focal == "close_center":
        return panel.crop((int(w * 0.12), int(h * 0.08), int(w * 0.88), int(h * 0.76)))
    if focal == "left":
        return panel.crop((0, int(h * 0.04), int(w * 0.74), int(h * 0.88)))
    if focal == "right":
        return panel.crop((int(w * 0.26), int(h * 0.04), w, int(h * 0.88)))
    return panel


def _apply_hook_effects(panel: Image.Image, *, redact: bool = False, arrow: bool = False) -> Image.Image:
    """Apply optional redaction censor zone and high-CTR pointer arrow on hook shots."""
    if not redact and not arrow:
        return panel
    fg = panel.copy().convert("RGB")
    pw, ph = fg.size
    fd = ImageDraw.Draw(fg)
    if redact:
        rx0, ry0 = int(pw * 0.24), int(ph * 0.28)
        rx1, ry1 = int(pw * 0.76), int(ph * 0.68)
        roi = fg.crop((rx0, ry0, rx1, ry1))
        pix = roi.resize((max(8, (rx1 - rx0) // 16), max(8, (ry1 - ry0) // 16)), Image.Resampling.BILINEAR)
        pix = pix.resize((rx1 - rx0, ry1 - ry0), Image.Resampling.NEAREST)
        fg.paste(pix, (rx0, ry0))
        fd.rectangle([rx0, ry0, rx1, ry1], outline=(255, 40, 40), width=max(4, pw // 140))
        tag_f = _font(FONT_IMPACT, max(28, pw // 14))
        txt = "SPOILER"
        tb = fd.textbbox((0, 0), txt, font=tag_f)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        cx, cy = (rx0 + rx1) // 2, (ry0 + ry1) // 2
        fd.rectangle([cx - tw // 2 - 14, cy - th // 2 - 8, cx + tw // 2 + 14, cy + th // 2 + 10], fill=(220, 18, 25))
        fd.text((cx - tw // 2, cy - th // 2 - 2), txt, font=tag_f, fill=(255, 255, 255))
    if arrow:
        tx, ty = int(pw * 0.44), int(ph * 0.34)
        ax0, ay0 = int(pw * 0.14), int(ph * 0.12)
        fd.line([(ax0, ay0), (tx, ty)], fill=(255, 35, 35), width=max(8, pw // 75))
        ang = math.atan2(ty - ay0, tx - ax0)
        ah = max(24, pw // 28)
        p1 = (tx - ah * math.cos(ang - 0.55), ty - ah * math.sin(ang - 0.55))
        p2 = (tx - ah * math.cos(ang + 0.55), ty - ah * math.sin(ang + 0.55))
        fd.polygon([(tx, ty), p1, p2], fill=(255, 35, 35))
    return fg


def _render_ui_overlays(storyboard: dict[str, Any], ui_dir: Path) -> tuple[Path | None, Path, list[tuple[Path, float, float]], Path]:
    ui_dir.mkdir(parents=True, exist_ok=True)
    font_small = _font(FONT_ARIAL_BOLD, 25)
    font_badge = _font(FONT_ARIAL_BOLD, 19)
    font_pill = _font(FONT_ARIAL_BOLD, 29)

    # 1. Hook banner
    hook_png: Path | None = None
    hb = storyboard.get("hook_banner_overlay")
    if hb and hb.get("text"):
        hook_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(hook_im)
        txt = str(hb["text"]).upper()
        fs = 48
        f = _font(FONT_IMPACT, fs)
        while d.textbbox((0, 0), txt, font=f)[2] > 940 and fs > 32:
            fs -= 2
            f = _font(FONT_IMPACT, fs)
        bbox = d.textbbox((0, 0), txt, font=f)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bx = (W - tw) // 2
        by = 282
        d.rounded_rectangle(
            [bx - 24, by - 14, bx + tw + 24, by + th + 18],
            radius=16, fill=(210, 22, 22, 235), outline=(255, 225, 90, 255), width=4
        )
        d.text((bx, by - 3), txt, font=f, fill=(255, 255, 255, 255),
               stroke_width=3, stroke_fill=(0, 0, 0, 255))
        hook_png = ui_dir / "hook_banner.png"
        hook_im.save(hook_png)

    # 2. CTA banner for loop phase
    cta_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(cta_im)
    ctxt = str(storyboard.get("cta_banner_text") or "DROP YOUR TAKE IN THE COMMENTS").upper()
    bbox = d.textbbox((0, 0), ctxt, font=font_pill)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    bx = (W - tw) // 2
    by = 286
    d.rounded_rectangle(
        [bx - 24, by - 12, bx + tw + 24, by + th + 14],
        radius=18, fill=(20, 20, 26, 220), outline=(255, 205, 45, 255), width=3
    )
    d.text((bx, by), ctxt, font=font_pill, fill=(255, 215, 55, 255))
    cta_png = ui_dir / "cta_banner.png"
    cta_im.save(cta_png)

    # 3. Phase pills + optional canon status badge
    phase_overlays: list[tuple[Path, float, float]] = []
    issue_txt = str(storyboard.get("issue", "")).upper()
    canon_label = str(storyboard.get("canon_label", "")).upper().strip()
    for idx, ph in enumerate(storyboard.get("phases", [])):
        rgb = tuple(ph.get("rgb", [255, 55, 55]))
        label = str(ph.get("label", "")).upper()
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        pd = ImageDraw.Draw(im)
        if issue_txt:
            ib = pd.textbbox((0, 0), issue_txt, font=font_small)
            iw = ib[2] - ib[0]
            pd.text(((W - iw) // 2, 134), issue_txt, font=font_small,
                    fill=(220, 225, 235, 225), stroke_width=2, stroke_fill=(0, 0, 0, 200))
        if canon_label:
            cb = pd.textbbox((0, 0), canon_label, font=font_badge)
            cw = cb[2] - cb[0]
            cx = (W - cw) // 2
            badge_bg = (145, 78, 12, 220) if "THEORY" in canon_label else (22, 72, 122, 220)
            pd.rounded_rectangle([cx - 12, 236, cx + cw + 12, 265], radius=10, fill=badge_bg)
            pd.text((cx, 240), canon_label, font=font_badge, fill=(255, 255, 255, 245))
        pb = pd.textbbox((0, 0), label, font=font_pill)
        pw, ph_h = pb[2] - pb[0], pb[3] - pb[1]
        px = (W - pw) // 2
        py = 176
        pd.rounded_rectangle(
            [px - 22, py - 8, px + pw + 22, py + ph_h + 10],
            radius=20, fill=(12, 14, 20, 210), outline=(*rgb, 255), width=3
        )
        pd.text((px, py), label, font=font_pill, fill=(255, 255, 255, 255))
        p_path = ui_dir / f"phase_{idx:02d}.png"
        im.save(p_path)
        phase_overlays.append((p_path, float(ph["start"]), float(ph["end"])))

    # 4. Progress bar strip (1800x10)
    pstrip = Image.new("RGBA", (1800, 10), (255, 255, 255, 58))
    psd = ImageDraw.Draw(pstrip)
    psd.rectangle([0, 0, 899, 9], fill=(255, 215, 0, 245))
    pstrip_png = ui_dir / "progress_strip.png"
    pstrip.save(pstrip_png)

    return hook_png, cta_png, phase_overlays, pstrip_png


def _build_frame_card(
    panel_path: Path,
    border_rgb: tuple[int, int, int],
    card_prefix: Path,
    box: tuple[int, int],
    bg_tint: tuple[int, int, int] = (8, 10, 14),
    bg_blend: float = 0.72,
) -> tuple[Path, Path, tuple[int, int, int, int]]:
    with Image.open(panel_path) as im:
        panel = im.convert("RGB")
    pw, ph = panel.size
    scale = max(W / pw, H / ph)
    bg = panel.resize((int(pw * scale), int(ph * scale)), Image.Resampling.LANCZOS)
    left = (bg.width - W) // 2
    top = (bg.height - H) // 2
    bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(radius=30))
    dark = Image.new("RGB", (W, H), bg_tint)
    bg = Image.blend(bg, dark, bg_blend)

    fw, fh = box
    fx = (W - fw) // 2
    # Center vertically inside [350..1290] so captions at y~1420+ never touch the border
    fy = 365 + max(0, (920 - fh) // 2)

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([fx - 10, fy - 10, fx + fw + 10, fy + fh + 10], radius=16, fill=(0, 0, 0, 165))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=14))
    bg_rgba = Image.alpha_composite(bg.convert("RGBA"), shadow)
    bg_out = Path(f"{card_prefix}_bg.png")
    bg_rgba.convert("RGB").save(bg_out)

    bezel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bezel)
    bd.rectangle([fx - 4, fy - 4, fx + fw + 4, fy + fh + 4], outline=(*border_rgb, 255), width=6)
    bezel_out = Path(f"{card_prefix}_bezel.png")
    bezel.save(bezel_out)
    return bg_out, bezel_out, (fx, fy, fw, fh)


def _choose_box_for_panel(panel_path: Path) -> tuple[int, int]:
    """Choose a tall, caption-safe viewport (fw<=1020, fh<=920) matching panel aspect."""
    with Image.open(panel_path) as im:
        pw, ph = im.size
    ar = pw / max(1, ph)
    if ar >= 1.55:
        return (1020, 680)
    if ar >= 1.10:
        return (1020, 820)
    if ar >= 0.85:
        return (960, 920)
    return (820, 920)


def _render_segment(
    idx: int,
    shot: dict[str, Any],
    grade: str,
    bloom: bool,
    chromatic: bool,
    seg_dir: Path,
    theme: dict[str, Any] | None = None,
) -> Path:
    dur = max(0.25, float(shot["duration"]))
    n_frames = max(1, int(round(dur * FPS)))
    raw_panel_p = Path(shot["panel"])
    full_bleed = bool(shot.get("full_bleed", False))
    focal = str(shot.get("focal_crop", "full"))
    redact = bool(shot.get("redact", False))
    arrow = bool(shot.get("arrow", False))

    # Prepare derived panel image when focal crop or hook effects are requested
    panel_p = raw_panel_p
    if (focal and focal != "full") or redact or arrow:
        with Image.open(raw_panel_p) as im:
            derived = im.convert("RGB")
        if focal and focal != "full" and not full_bleed:
            derived = _apply_focal_crop(derived, focal)
        if redact or arrow:
            derived = _apply_hook_effects(derived, redact=redact, arrow=arrow)
        panel_p = seg_dir / f"panel_fx_{idx:02d}.png"
        derived.save(panel_p)

    border_rgb = tuple(int(c) for c in shot.get("border_rgb", [255, 55, 55]))
    bg_tint = tuple(theme["bg_tint"]) if theme else (8, 10, 14)
    bg_blend = float(theme["bg_blend"]) if theme else 0.72

    if full_bleed:
        fx, fy, fw, fh = 0, 0, W, H
        bg_png = seg_dir / f"card_{idx:02d}_bg.png"
        bezel_png = seg_dir / f"card_{idx:02d}_bezel.png"
        Image.new("RGB", (W, H), bg_tint).save(bg_png)
        Image.new("RGBA", (W, H), (0, 0, 0, 0)).save(bezel_png)
    else:
        box = _choose_box_for_panel(panel_p)
        bg_png, bezel_png, (fx, fy, fw, fh) = _build_frame_card(
            panel_p, border_rgb, seg_dir / f"card_{idx:02d}", box, bg_tint=bg_tint, bg_blend=bg_blend
        )

    with Image.open(panel_p) as im:
        sw, sh = im.size
    cover_scale = max(fw / sw, fh / sh) * (1.06 if full_bleed else 1.18)
    cw = int(math.ceil(sw * cover_scale / 2) * 2)
    ch = int(math.ceil(sh * cover_scale / 2) * 2)

    z0 = float(shot.get("zoom_start", 1.02))
    z1 = float(shot.get("zoom_end", 1.10))
    pan = shot.get("pan_dir", "center")

    z_expr = f"{z0:.4f}+({z1 - z0:.4f})*on/{max(1, n_frames - 1)}"
    if pan == "left":
        x_expr = f"(iw-iw/zoom)*(1-on/{max(1, n_frames - 1)})*0.85"
        y_expr = "(ih-ih/zoom)/2"
    elif pan == "right":
        x_expr = f"(iw-iw/zoom)*(on/{max(1, n_frames - 1)})*0.85"
        y_expr = "(ih-ih/zoom)/2"
    elif pan == "up":
        x_expr = "(iw-iw/zoom)/2"
        y_expr = f"(ih-ih/zoom)*(1-on/{max(1, n_frames - 1)})*0.85"
    else:
        x_expr = "(iw-iw/zoom)/2"
        y_expr = "(ih-ih/zoom)/2"

    if grade == "blockbuster":
        grade_vf = "eq=contrast=1.18:saturation=1.18,colorbalance=rs=0.06:gs=-0.02:bs=-0.05"
    elif grade == "moody":
        grade_vf = "eq=contrast=1.15:saturation=0.90,colorbalance=rs=-0.04:gs=0.0:bs=0.07"
    elif grade == "climax":
        grade_vf = "eq=contrast=1.24:saturation=1.16,colorbalance=rs=0.08:gs=-0.02:bs=-0.04"
    else:
        grade_vf = "eq=contrast=1.12:saturation=1.12,colorbalance=rs=0.07:gs=0.03:bs=-0.04"

    fx_chain = [
        f"[1:v]scale={cw}:{ch}:flags=lanczos,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={fw}x{fh}:fps={FPS},"
        f"{grade_vf}"
    ]
    if chromatic:
        fx_chain.append("rgbashift=rh=4:bv=4:gh=-2")
    if shot.get("shake"):
        fx_chain.append(
            f"scale={fw + 24}:{fh + 24}:flags=lanczos,"
            f"crop={fw}:{fh}:'12+10*sin(n*1.9)*exp(-n*0.18)':'12+10*cos(n*2.3)*exp(-n*0.18)'"
        )

    hero_fc = ",".join(fx_chain) + "[hero_raw];"
    if bloom:
        hero_fc += (
            "[hero_raw]split[h1][h2];"
            "[h2]gblur=sigma=22:steps=4[hglow];"
            "[h1][hglow]blend=all_mode=screen:all_opacity=0.14[hero];"
        )
    else:
        hero_fc += "[hero_raw]null[hero];"

    flash_vf = ",fade=t=in:st=0:d=0.13:color=white" if shot.get("flash") else ""

    full_fc = (
        f"[0:v]loop=loop=-1:size=1:start=0,trim=duration={dur:.4f},fps={FPS}[bg];"
        f"{hero_fc}"
        f"[bg][hero]overlay={fx}:{fy}[comp];"
        f"[comp][2:v]overlay=0:0,vignette=angle=PI/5:mode=forward{flash_vf},format=yuv420p[v]"
    )

    out_mp4 = seg_dir / f"seg_{idx:02d}.mp4"
    _run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(bg_png),
        "-i", str(panel_p),
        "-i", str(bezel_png),
        "-filter_complex", full_fc,
        "-map", "[v]",
        "-t", f"{dur:.4f}",
        "-r", str(FPS),
        "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p",
        str(out_mp4),
    ], desc=f"render segment {idx:02d}")
    return out_mp4


def _build_master_audio(storyboard: dict[str, Any], total_dur: float, work_dir: Path) -> Path:
    tts_tracks = [t for t in storyboard.get("tts_tracks", []) if Path(t["path"]).exists()]
    voice_bus = work_dir / "voice_bus.wav"
    if not tts_tracks:
        _run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.4f}",
            str(voice_bus),
        ], desc="empty voice bus")
    else:
        v_inputs: list[str] = []
        v_fc: list[str] = []
        for i, t in enumerate(tts_tracks):
            v_inputs.extend(["-i", str(t["path"])])
            delay_ms = max(0, int(round(float(t["at"]) * 1000)))
            v_fc.append(
                f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.03,adelay={delay_ms}|{delay_ms}[v{i}]"
            )
        v_mix = "".join(f"[v{i}]" for i in range(len(tts_tracks)))
        v_fc.append(
            f"{v_mix}amix=inputs={len(tts_tracks)}:normalize=0,"
            f"apad=whole_dur={total_dur:.4f},atrim=0:{total_dur:.4f},"
            f"highpass=f=90,equalizer=f=250:t=q:w=1:g=-2,equalizer=f=3200:t=q:w=1.2:g=3.5,"
            f"equalizer=f=9000:t=q:w=2:g=2,"
            f"acompressor=threshold=-16dB:ratio=3.5:attack=4:release=40,volume=1.35[vbus]"
        )
        _run([
            "ffmpeg", "-y", "-v", "error", *v_inputs,
            "-filter_complex", ";".join(v_fc),
            "-map", "[vbus]", "-ar", "48000", "-ac", "2", str(voice_bus)
        ], desc="voice bus")

    sfx_events = [s for s in storyboard.get("sfx_events", []) if Path(s["path"]).exists()]
    sfx_bus = work_dir / "sfx_bus.wav"
    if sfx_events:
        s_inputs: list[str] = []
        s_fc: list[str] = []
        for i, s in enumerate(sfx_events):
            s_inputs.extend(["-i", str(s["path"])])
            delay_ms = max(0, int(round(float(s["at"]) * 1000)))
            gain = float(s.get("gain", 0.72))
            s_fc.append(
                f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.02,volume={gain:.2f},adelay={delay_ms}|{delay_ms}[s{i}]"
            )
        s_mix = "".join(f"[s{i}]" for i in range(len(sfx_events)))
        s_fc.append(
            f"{s_mix}amix=inputs={len(sfx_events)}:normalize=0,"
            f"apad=whole_dur={total_dur:.4f},atrim=0:{total_dur:.4f}[sbus]"
        )
        _run([
            "ffmpeg", "-y", "-v", "error", *s_inputs,
            "-filter_complex", ";".join(s_fc),
            "-map", "[sbus]", "-ar", "48000", "-ac", "2", str(sfx_bus)
        ], desc="sfx bus")
    else:
        _run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.4f}",
            str(sfx_bus)
        ], desc="empty sfx bus")

    music_spec = storyboard.get("music") or {}
    bgm_path = Path(music_spec["path"]) if music_spec.get("path") else None
    pre_norm = work_dir / "pre_norm.wav"
    if bgm_path and bgm_path.exists():
        m_gain = max(0.18, min(0.65, float(music_spec.get("gain", 0.42))))
        m_duck_w = max(0.25, min(0.85, float(music_spec.get("duck_gain", 0.22)) / max(0.01, m_gain) * 0.72))
        mix_fc = (
            f"[0:a]asplit=2[voice][sc];"
            f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,aloop=loop=-1:size=2400000,"
            f"atrim=0:{total_dur:.4f},afade=t=in:st=0:d=0.5,afade=t=out:st={max(0.0, total_dur - 1.0):.3f}:d=1.0,volume={m_gain:.3f}[music];"
            f"[music][sc]sidechaincompress=threshold=0.025:ratio=6:attack=60:release=350[ducked];"
            f"[voice][ducked][2:a]amix=inputs=3:weights=1.0 {m_duck_w:.3f} 0.78:normalize=0[out]"
        )
        _run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(voice_bus), "-i", str(bgm_path), "-i", str(sfx_bus),
            "-filter_complex", mix_fc,
            "-map", "[out]", "-ar", "48000", "-ac", "2", str(pre_norm)
        ], desc="sidechain mix")
    else:
        _run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(voice_bus), "-i", str(sfx_bus),
            "-filter_complex", "[0:a][1:a]amix=inputs=2:weights=1.0 0.78:normalize=0[out]",
            "-map", "[out]", "-ar", "48000", "-ac", "2", str(pre_norm)
        ], desc="voice+sfx mix")

    # Two-pass EBU R128 loudness normalization to -14 LUFS / -1.0 dBTP
    p1 = subprocess.run([
        "ffmpeg", "-y", "-i", str(pre_norm),
        "-af", "loudnorm=I=-14:TP=-1.0:LRA=9:print_format=json",
        "-f", "null", os.devnull
    ], capture_output=True, text=True)
    master_wav = work_dir / "master_audio.wav"
    af_p2 = "loudnorm=I=-14:TP=-1.0:LRA=9"
    if p1.returncode == 0:
        matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr)
        if matches:
            try:
                stats = json.loads(matches[-1])
                keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
                vals = [float(stats[k]) for k in keys]
                if all(math.isfinite(v) for v in vals):
                    af_p2 = (
                        f"loudnorm=I=-14:TP=-1.0:LRA=9:"
                        f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
                        f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
                        f"offset={stats['target_offset']}:linear=true"
                    )
            except Exception:
                pass
    _run([
        "ffmpeg", "-y", "-v", "error", "-i", str(pre_norm),
        "-af", af_p2, "-ar", "48000", "-ac", "2", str(master_wav)
    ], desc="loudnorm pass 2")
    return master_wav


def _generate_ass_subtitles(storyboard: dict[str, Any], out_ass: Path, accent_ass: str = "&H003838FF&") -> Path:
    def fmt_t(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = t % 60
        return f"{h}:{m:02d}:{s:05.2f}"

    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Social,Liberation Sans,62,&H0018D8FF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0.8,0,1,5,3,2,80,80,435,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    beats = storyboard.get("karaoke_beats", [])
    for b_idx, beat in enumerate(beats):
        words = beat.get("words", [])
        if not words:
            continue
        start = float(words[0]["start"])
        end = float(words[-1]["end"]) + 0.08
        if b_idx + 1 < len(beats):
            nxt_words = beats[b_idx + 1].get("words", [])
            if nxt_words:
                nxt_start = float(nxt_words[0]["start"])
                if end > nxt_start:
                    end = max(start + 0.04, nxt_start)
        chunks = []
        for w in words:
            txt = str(w["word"]).strip()
            clean_upper = ""
            m_tok = re.match(r"^([^A-Za-z0-9]*)([A-Za-z0-9'-]+)([^A-Za-z0-9]*)$", txt)
            if m_tok:
                lead, core, trail = m_tok.groups()
                low = re.sub(r"[^a-z]", "", core.lower())
                if low in PROPER_NOUN_FIXES and PROPER_NOUN_FIXES[low]:
                    txt = f"{lead}{PROPER_NOUN_FIXES[low]}{trail}"
                clean_upper = re.sub(r"[^A-Z]", "", core.upper())
            txt = txt.upper()
            if not txt:
                continue
            dur_cs = max(8, int(round((float(w["end"]) - float(w["start"])) * 100)))
            if clean_upper in SHOCK_WORDS:
                chunks.append(f"{{\\1c{accent_ass}\\kf{dur_cs}}}{txt}{{\\1c&H0018D8FF&}}")
            else:
                chunks.append(f"{{\\kf{dur_cs}}}{txt}")
        if not chunks:
            continue
        lines.append(f"Dialogue: 0,{fmt_t(start)},{fmt_t(end)},Social,,0,0,0,,{' '.join(chunks)}\n")

    out_ass.write_text("".join(lines), encoding="utf-8")
    return out_ass


def render_ultimate_storyboard(storyboard: dict[str, Any], out_mp4: Path, work_dir: Path) -> Path:
    """Render storyboard with Ultimate Video Editor pipeline (theme presets, 3-act grades, xfade, bloom, sidechain + loudnorm, ASS)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    seg_dir = work_dir / "segments"
    ui_dir = work_dir / "ui"
    seg_dir.mkdir(exist_ok=True)
    ui_dir.mkdir(exist_ok=True)

    preset_name = str(storyboard.get("visual_preset") or "crimson_clash")
    theme = VISUAL_PRESETS.get(preset_name, VISUAL_PRESETS["crimson_clash"])
    transition = str(storyboard.get("transition") or theme["transition"])

    # 1. Clean raw panels (strip YouTube blurred sidebars & split tall/gutter pages)
    prepare_story_panels(storyboard, work_dir)

    # 2. Map each shot start timestamp to its narrative act for color grading & effects
    phases = storyboard.get("phases", [])
    hook_end = float(phases[0]["end"]) if len(phases) >= 1 else 4.5
    back_end = float(phases[1]["end"]) if len(phases) >= 2 else 20.0
    clim_end = float(phases[2]["end"]) if len(phases) >= 3 else 35.0

    shots = storyboard.get("shots", [])
    seg_paths: list[Path] = []
    shot_starts: list[float] = []
    t_cur = 0.0
    xfade_idx: int | None = None

    for idx, sh in enumerate(shots):
        shot_starts.append(t_cur)
        if t_cur < hook_end - 0.1:
            grade = "blockbuster"
            bloom = idx == 0
            chromatic = False
        elif t_cur < back_end - 0.1:
            grade = "moody"
            bloom = False
            chromatic = False
            if xfade_idx is None and idx > 0:
                xfade_idx = idx
        elif t_cur < clim_end - 0.1:
            grade = "climax"
            bloom = True
            chromatic = bool(sh.get("shake")) or (idx % 3 == 0)
        else:
            grade = "golden"
            bloom = False
            chromatic = False

        sh_copy = dict(sh)
        if idx == 0:
            sh_copy["flash"] = True
        seg_p = _render_segment(idx, sh_copy, grade, bloom, chromatic, seg_dir, theme=theme)
        seg_paths.append(seg_p)
        t_cur += float(sh["duration"])

    total_dur = round(t_cur, 4)

    def _concat_line(p: Path) -> str:
        esc = p.as_posix().replace("'", "'\\''")
        return f"file '{esc}'"

    # 3. Assemble timeline with themed xfade between Act 1 -> Act 2 (preserving exact total_dur)
    if xfade_idx is not None and xfade_idx >= 1 and len(seg_paths) > xfade_idx:
        act1_txt = work_dir / "act1.txt"
        act1_txt.write_text("\n".join(_concat_line(p) for p in seg_paths[:xfade_idx]), encoding="utf-8")
        act1_mp4 = work_dir / "act1.mp4"
        _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(act1_txt), "-c", "copy", str(act1_mp4)], "concat act1")

        act1_dur = sum(float(shots[i]["duration"]) for i in range(xfade_idx))
        xf_dur = min(0.24, act1_dur * 0.4)
        s_pad = work_dir / "s_pad.mp4"
        _run([
            "ffmpeg", "-y", "-v", "error", "-i", str(seg_paths[xfade_idx]),
            "-vf", f"tpad=stop_mode=clone:stop_duration={xf_dur:.4f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p",
            str(s_pad)
        ], "pad xfade target")
        act12_mp4 = work_dir / "act12.mp4"
        offset = max(0.05, act1_dur - xf_dur)
        _run([
            "ffmpeg", "-y", "-v", "error", "-i", str(act1_mp4), "-i", str(s_pad),
            "-filter_complex", f"[0:v][1:v]xfade=transition={transition}:duration={xf_dur:.4f}:offset={offset:.4f},format=yuv420p[v]",
            "-map", "[v]", "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p",
            str(act12_mp4)
        ], f"xfade {transition} Act 1 -> Act 2")
        final_list = [act12_mp4] + seg_paths[xfade_idx + 1:]
    else:
        final_list = seg_paths

    all_txt = work_dir / "concat_all.txt"
    all_txt.write_text("\n".join(_concat_line(p) for p in final_list), encoding="utf-8")
    base_video = work_dir / "base_video.mp4"
    _run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(all_txt), "-c", "copy", str(base_video)], "concat base video")

    # 4. Build mastered -14 LUFS audio
    master_wav = _build_master_audio(storyboard, total_dur, work_dir)

    # 5. UI overlays + retention progress bar + ASS karaoke captions LAST
    hook_png, cta_png, phase_overlays, pstrip_png = _render_ui_overlays(storyboard, ui_dir)
    ass_path = _generate_ass_subtitles(storyboard, work_dir / "captions.ass", accent_ass=str(theme["accent_ass"]))
    ass_esc = str(ass_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")

    inputs = ["-i", str(base_video)]
    fc_parts = [f"[0:v]trim=0:{total_dur:.4f},setpts=PTS-STARTPTS[cur0]"]
    cur_label = "cur0"
    in_idx = 1

    if hook_png and storyboard.get("hook_banner_overlay"):
        hb = storyboard["hook_banner_overlay"]
        inputs.extend(["-i", str(hook_png)])
        nxt = f"cur{in_idx}"
        fc_parts.append(
            f"[{cur_label}][{in_idx}:v]overlay=0:0:enable='between(t,{float(hb['start']):.3f},{float(hb['end']):.3f})'[{nxt}]"
        )
        cur_label = nxt
        in_idx += 1

    for p_png, ps, pe in phase_overlays:
        inputs.extend(["-i", str(p_png)])
        nxt = f"cur{in_idx}"
        fc_parts.append(
            f"[{cur_label}][{in_idx}:v]overlay=0:0:enable='between(t,{ps:.3f},{pe:.3f})'[{nxt}]"
        )
        cur_label = nxt
        in_idx += 1

    cta_start = float(phases[-1]["start"]) if phases else max(0.0, total_dur - 5.0)
    inputs.extend(["-i", str(cta_png)])
    nxt = f"cur{in_idx}"
    fc_parts.append(f"[{cur_label}][{in_idx}:v]overlay=0:0:enable='gte(t,{cta_start:.3f})'[{nxt}]")
    cur_label = nxt
    in_idx += 1

    # Progress bar
    inputs.extend(["-i", str(pstrip_png)])
    pbar_idx = in_idx
    in_idx += 1
    fc_parts.append(
        f"[{pbar_idx}:v]loop=loop=-1:size=1:start=0,fps={FPS},trim=0:{total_dur:.4f},setpts=PTS-STARTPTS,"
        f"crop=w=900:h=10:x='900*(1-min(1,t/{total_dur:.4f}))':y=0[pbar]"
    )
    nxt = f"cur{in_idx}"
    fc_parts.append(f"[{cur_label}][pbar]overlay=90:1555:shortest=1[{nxt}]")
    cur_label = nxt

    # ASS captions LAST + format
    fc_parts.append(f"[{cur_label}]ass='{ass_esc}',format=yuv420p[vout]")

    # Audio input last
    audio_idx = in_idx
    inputs.extend(["-i", str(master_wav)])

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    _run([
        "ffmpeg", "-y", "-v", "error",
        *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vout]", "-map", f"{audio_idx}:a",
        "-t", f"{total_dur:.4f}",
        "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-maxrate", "15M", "-bufsize", "30M",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_mp4),
    ], desc="final composite export")
    return out_mp4
