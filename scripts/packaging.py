"""Generate curiosity-driven, canon-labeled YouTube Shorts packaging metadata at zero API cost."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
STORIES_CONFIG = ROOT / "config" / "comics_stories.json"

CANON_LABELS = {
    "confirmed_fact": "CONFIRMED FACT",
    "comic_canon": "COMIC CANON",
    "mcu_canon": "MCU CANON",
    "theory": "FAN THEORY",
}

CANON_DISCLAIMERS = {
    "theory": "Note: This Short explores fan speculation and comic parallels — not confirmed MCU plot.",
    "comic_canon": "Source status: Marvel Comics canon (separate from confirmed MCU continuity).",
    "mcu_canon": "Source status: Official MCU canon.",
    "confirmed_fact": "Source status: Verified production/publishing fact.",
}


def _fit_title(text: str, max_len: int = 100) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if "#shorts" not in clean.lower():
        clean = f"{clean} #shorts"
    if "#marvel" not in clean.lower() and len(clean) + 8 <= max_len:
        clean = f"{clean} #marvel"
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip(" .,-—:") + "..."


def _derive_title_variations(story: dict[str, Any]) -> list[str]:
    explicit = [str(t).strip() for t in (story.get("title_variations") or []) if str(t).strip()]
    if len(explicit) >= 3:
        return [_fit_title(t) for t in explicit[:3]]

    base_title = str(story.get("recommended_title") or story.get("title") or "").strip()
    banner = str(story.get("hook_banner") or "").strip().title()
    issue = str(story.get("issue") or "Marvel Comics").strip()
    cands: list[str] = []
    if base_title:
        cands.append(_fit_title(base_title))
    if banner:
        clean_b = banner.rstrip("?!.")
        cands.append(_fit_title(f"{clean_b} ({issue}) #shorts #marvel"))
        cands.append(_fit_title(f"Why {clean_b} Changed Everything #shorts #marvel"))
    if issue:
        cands.append(_fit_title(f"The Wildest Moment in {issue} #shorts #marvel"))

    deduped: list[str] = []
    seen: set[str] = set()
    for c in cands:
        key = c.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(c)
    while len(deduped) < 3:
        deduped.append(_fit_title(f"Hidden Marvel Lore From {issue} #shorts #marvel"))
    return deduped[:3]


def _derive_opening_text(story: dict[str, Any]) -> str:
    explicit = str(story.get("opening_text") or "").strip()
    if explicit:
        return explicit.upper()
    banner = str(story.get("hook_banner") or "").strip()
    if banner:
        return banner.upper()
    hook = str((story.get("script") or {}).get("hook") or "").strip()
    words = hook.split()[:6]
    return " ".join(words).upper().rstrip(",;:")


def _derive_thumbnail_suggestion(story: dict[str, Any]) -> str:
    explicit = str(story.get("thumbnail_suggestion") or "").strip()
    if explicit:
        return explicit
    issue = str(story.get("issue") or "the issue")
    return (
        f"Use the highest-contrast reaction or reveal panel from {issue} with centered faces, "
        "cropped free of borders/trade dress, paired with no clutter text."
    )


def build_packaging(story: dict[str, Any], panel_data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return complete, Shorts-ready packaging dict for a story."""
    canon_type = str(story.get("canon_type") or "comic_canon").strip().lower()
    if canon_type not in CANON_LABELS:
        canon_type = "comic_canon"
    canon_label = CANON_LABELS[canon_type]
    canon_note = CANON_DISCLAIMERS[canon_type]

    title_variations = _derive_title_variations(story)
    recommended_raw = str(story.get("recommended_title") or story.get("title") or title_variations[0]).strip()
    recommended_title = _fit_title(recommended_raw)
    if recommended_title not in title_variations:
        title_variations[0] = recommended_title

    hashtags_list = list(story.get("hashtags") or ["#marvel", "#shorts", "#comics"])
    if not any(h.lower() == "#shorts" for h in hashtags_list):
        hashtags_list.append("#shorts")
    if not any(h.lower() == "#marvel" for h in hashtags_list):
        hashtags_list.insert(0, "#marvel")
    hashtags_str = " ".join(hashtags_list)
    tags = [h.lstrip("#") for h in hashtags_list]

    sc = story.get("script") or {}
    issue = str(story.get("issue") or "Marvel Comics").strip()
    opening_text = _derive_opening_text(story)
    thumbnail_suggestion = _derive_thumbnail_suggestion(story)
    commentary_note = str(story.get("commentary_note") or "").strip()
    pinned_comment = str(story.get("pinned_comment") or sc.get("loop_cta") or "").strip()

    sources = [str(x).strip() for x in (story.get("sources") or []) if str(x).strip()]
    panel_sources = [str(x).strip() for x in ((panel_data or {}).get("source_urls") or []) if str(x).strip()]
    all_sources = list(dict.fromkeys([f"{issue} (Marvel Comics)", *sources, *panel_sources]))

    summary_line = str(story.get("description_summary") or f"{issue} — {opening_text}").strip()
    desc_parts = [summary_line]
    if commentary_note:
        desc_parts.append(commentary_note)
    desc_parts.append(canon_note)
    if pinned_comment:
        desc_parts.append(pinned_comment)
    if sources:
        desc_parts.append("References: " + " | ".join(sources[:3]))
    desc_parts.append(hashtags_str)
    description = "\n\n".join(p for p in desc_parts if p).strip()

    return {
        "recommended_title": recommended_title,
        "title_variations": title_variations,
        "description": description,
        "hashtags": hashtags_list,
        "tags": tags,
        "opening_text": opening_text,
        "thumbnail_suggestion": thumbnail_suggestion,
        "canon_type": canon_type,
        "canon_label": canon_label,
        "commentary_note": commentary_note,
        "pinned_comment": pinned_comment,
        "sources": all_sources,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default=str(STORIES_CONFIG))
    parser.add_argument("--story-id", help="Inspect packaging for a single story ID")
    args = parser.parse_args()

    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    stories = data["stories"] if isinstance(data, dict) and "stories" in data else [data]
    if args.story_id:
        stories = [s for s in stories if s.get("id") == args.story_id]
    out = [
        {"story_id": s.get("id"), **build_packaging(s)}
        for s in stories
    ]
    print(json.dumps(out if len(out) > 1 else (out[0] if out else {}), indent=2))


if __name__ == "__main__":
    main()
