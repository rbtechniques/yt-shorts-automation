"""Validate Marvel YouTube Shorts story JSONs for schema, pacing, hooks, canon tags, and sources."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STORIES_CONFIG = ROOT / "config" / "comics_stories.json"

VALID_CANON_TYPES = {"confirmed_fact", "comic_canon", "mcu_canon", "theory"}
VALID_VISUAL_PRESETS = {"crimson_clash", "cosmic_void", "doom_obsidian", "golden_legacy"}
VALID_BGM_MOODS = {"comic_bgm", "cosmic_tension", "doom_orchestral", "lore_mystery", "tension_bed"}

GENERIC_INTRO_RE = re.compile(
    r"^\s*(?:did you know|have you ever wondered|in this video|today we(?:'re| are)|"
    r"hey guys|welcome back|let's talk about|here's why you should|fun fact)",
    re.IGNORECASE,
)

DANGLING_CTA_RE = re.compile(
    r"(?:—|--|-)\s*(?:because(?:\s+this\s+\w+(?:\s+\w+){0,3})?)\s*$",
    re.IGNORECASE,
)

ABSOLUTE_CLAIM_RE = re.compile(
    r"(?<!not )(?<!nothing is )(?<!isn't )(?<!is not )\b(?:confirmed|officially happening|will definitely|guaranteed to|marvel confirmed)\b",
    re.IGNORECASE,
)

DEFAULT_WORDS_PER_SEC = 2.85  # calibrated for Kokoro af_heart @ 1.2x speed (~171 wpm)


def estimate_duration_sec(story: dict[str, Any], speed: float = 1.2) -> float:
    sc = story.get("script") or {}
    full = " ".join(str(sc.get(k, "")).strip() for k in ("hook", "backstory", "climax", "loop_cta"))
    words = len(re.findall(r"\S+", full))
    wps = DEFAULT_WORDS_PER_SEC * (max(0.7, float(speed)) / 1.2)
    # Account for hook flash (0.35s) + brief inter-segment pauses (~0.75s)
    return round(words / wps + 1.1, 1)


def _word_count(story: dict[str, Any]) -> int:
    sc = story.get("script") or {}
    full = " ".join(str(sc.get(k, "")).strip() for k in ("hook", "backstory", "climax", "loop_cta"))
    return len(re.findall(r"\S+", full))


def validate_story(story: dict[str, Any], *, require_marvel: bool = True) -> dict[str, Any]:
    """Return structured validation report for a single story dict."""
    errors: list[str] = []
    warnings: list[str] = []
    sid = str(story.get("id") or "<missing>")

    for key in ("id", "universe", "issue", "hook_banner", "script"):
        if not story.get(key):
            errors.append(f"Missing required field '{key}'.")

    universe = str(story.get("universe") or "")
    if require_marvel and universe.lower() != "marvel":
        warnings.append(f"Universe is '{universe}' (channel is configured for Marvel-only).")

    sc = story.get("script") or {}
    for seg in ("hook", "backstory", "climax", "loop_cta"):
        val = str(sc.get(seg, "")).strip()
        if not val:
            errors.append(f"Missing script segment 'script.{seg}'.")

    hook = str(sc.get("hook", "")).strip()
    cta = str(sc.get("loop_cta", "")).strip()
    wc = _word_count(story)
    est_sec = estimate_duration_sec(story, float(story.get("voice_speed", 1.2)))

    if hook:
        if GENERIC_INTRO_RE.search(hook):
            warnings.append("Hook starts with a generic intro phrase (avoid 'Did you know?' / 'In this video').")
        hook_words = len(hook.split())
        if hook_words > 20:
            warnings.append(f"Hook is {hook_words} words (target <=18 words for punchy 1–2s opening).")

    if cta and DANGLING_CTA_RE.search(cta):
        warnings.append("CTA ends with a dangling '—because...' stub instead of a complete question/comment driver or true loop.")

    if est_sec < 20.0:
        warnings.append(f"Estimated duration {est_sec}s ({wc}w) is below 25–40s target.")
    elif est_sec > 42.0:
        warnings.append(f"Estimated duration {est_sec}s ({wc}w) exceeds 25–40s target (trim filler if possible).")

    canon_type = str(story.get("canon_type") or "").strip().lower()
    if not canon_type:
        warnings.append("Missing 'canon_type' (expected: confirmed_fact, comic_canon, mcu_canon, or theory).")
    elif canon_type not in VALID_CANON_TYPES:
        errors.append(f"Invalid canon_type '{canon_type}'; must be one of {sorted(VALID_CANON_TYPES)}.")

    full_text = " ".join(str(sc.get(k, "")) for k in ("hook", "backstory", "climax", "loop_cta"))
    if canon_type == "theory" and ABSOLUTE_CLAIM_RE.search(full_text):
        warnings.append("Theory story contains absolute wording ('confirmed'/'definitely'); soften speculation.")

    sources = story.get("sources") or []
    if not sources:
        warnings.append("Missing 'sources' verification list (issue citations or verified URLs).")

    t_vars = story.get("title_variations") or []
    if len(t_vars) < 3:
        warnings.append("Fewer than 3 'title_variations' provided (packaging module will auto-generate defaults).")
    for tv in t_vars:
        if len(str(tv)) > 100:
            warnings.append(f"Title variation exceeds 100 chars: '{str(tv)[:50]}...'")

    if not story.get("opening_text"):
        warnings.append("Missing 'opening_text' (will fall back to hook_banner).")
    if not story.get("commentary_note"):
        warnings.append("Missing 'commentary_note' (original analysis angle recommended for reused-content protection).")

    vp = story.get("visual_preset")
    if vp and vp not in VALID_VISUAL_PRESETS:
        warnings.append(f"Unknown visual_preset '{vp}'; expected one of {sorted(VALID_VISUAL_PRESETS)}.")
    mood = story.get("bgm_mood")
    if mood and mood not in VALID_BGM_MOODS:
        warnings.append(f"Unknown bgm_mood '{mood}'; expected one of {sorted(VALID_BGM_MOODS)}.")

    status = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "story_id": sid,
        "status": status,
        "word_count": wc,
        "est_duration_sec": est_sec,
        "canon_type": canon_type or None,
        "pillar": story.get("pillar") or story.get("topic") or None,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default=str(STORIES_CONFIG), help="Story JSON file or comics_stories.json")
    parser.add_argument("--allow-non-marvel", action="store_true")
    parser.add_argument("--only-id", help="Validate a single story ID inside comics_stories.json")
    args = parser.parse_args()

    p = Path(args.file)
    data = json.loads(p.read_text(encoding="utf-8"))
    stories = data["stories"] if isinstance(data, dict) and "stories" in data else [data]
    if args.only_id:
        stories = [s for s in stories if s.get("id") == args.only_id]

    results = [validate_story(s, require_marvel=not args.allow_non_marvel) for s in stories]
    summary = {
        "file": str(p),
        "total": len(results),
        "pass": sum(1 for r in results if r["status"] == "pass"),
        "warn": sum(1 for r in results if r["status"] == "warn"),
        "fail": sum(1 for r in results if r["status"] == "fail"),
        "results": results,
    }
    print(json.dumps(summary, indent=2))
    if summary["fail"] > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
