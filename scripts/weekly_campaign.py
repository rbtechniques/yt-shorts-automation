"""Manage the 1-week (7-day, max 21 Shorts) Ultimate Comics Shorts campaign ledger."""
import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN_PATH = ROOT / "config" / "weekly_campaign.json"
HISTORY_PATH = ROOT / "config" / "comics_history.json"
STORIES_CONFIG = ROOT / "config" / "comics_stories.json"
BATCH_STORIES_DIR = ROOT / "shorts_batch_20261213" / "stories"


def load_campaign() -> dict[str, Any]:
    return json.loads(CAMPAIGN_PATH.read_text(encoding="utf-8"))


def save_campaign(data: dict[str, Any]) -> None:
    CAMPAIGN_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def is_active(cfg: dict[str, Any]) -> tuple[bool, str]:
    if not cfg.get("enabled", True):
        return False, "campaign disabled"
    runs = cfg.get("runs", [])
    max_u = int(cfg.get("max_uploads", 21))
    if len(runs) >= max_u:
        return False, f"reached max_uploads ({len(runs)}/{max_u})"
    now = datetime.now().astimezone()
    end_at = datetime.fromisoformat(cfg["end_at"])
    if now > end_at:
        return False, f"past end_at ({cfg['end_at']})"
    return True, f"active ({len(runs)}/{max_u} uploaded)"


def _matches_topic_focus(story: dict[str, Any], focus: dict[str, Any]) -> bool:
    keywords = [str(k).strip().lower() for k in focus.get("keywords", []) if str(k).strip()]
    if not keywords:
        return False
    haystack = " ".join([
        str(story.get("id", "")),
        str(story.get("topic", "")),
        str(story.get("issue", "")),
        str(story.get("title", "")),
        str(story.get("hook_banner", "")),
        str(story.get("shock_tag", "")),
        " ".join(str(h) for h in story.get("hashtags", [])),
    ]).lower()
    return any(kw in haystack for kw in keywords)


def pick_next_story(cfg: dict[str, Any]) -> dict[str, Any]:
    active, reason = is_active(cfg)
    if not active:
        return {"status": "complete", "reason": reason, "uploaded": len(cfg.get("runs", []))}

    used = set()
    if HISTORY_PATH.exists():
        hist = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        used.update(hist.get("used_story_ids", []))
    for r in cfg.get("runs", []):
        if r.get("story_id"):
            used.add(r["story_id"])

    runs = cfg.get("runs", [])
    focus = cfg.get("topic_focus") or {}
    focus_name = focus.get("name")
    focus_keywords = focus.get("keywords") or []
    use_alternation = bool(focus.get("universe_alternation", True))
    priority_only = bool(focus.get("priority_only", False))

    # Alternate Marvel / DC based on last run when enabled
    last_univ = (runs[-1].get("universe", "").lower() if runs else "")
    want_univ = "dc" if last_univ == "marvel" else "marvel"

    candidates: list[tuple[str, dict[str, Any]]] = []
    if STORIES_CONFIG.exists():
        for s in json.loads(STORIES_CONFIG.read_text(encoding="utf-8")).get("stories", []):
            if s.get("id") not in used:
                candidates.append((str(STORIES_CONFIG), s))

    if BATCH_STORIES_DIR.exists():
        for p in sorted(BATCH_STORIES_DIR.glob("*.json")):
            if p.name.endswith("_meta.json"):
                continue
            s = json.loads(p.read_text(encoding="utf-8"))
            if s.get("id") and s["id"] not in used:
                candidates.append((str(p), s))

    if focus_keywords:
        focused = [c for c in candidates if _matches_topic_focus(c[1], focus)]
    else:
        focused = []

    if focused:
        if use_alternation:
            preferred = [c for c in focused if c[1].get("universe", "").lower() == want_univ]
            chosen_path, chosen = preferred[0] if preferred else focused[0]
        else:
            chosen_path, chosen = focused[0]
        return {
            "status": "ready",
            "story_id": chosen["id"],
            "universe": chosen.get("universe"),
            "issue": chosen.get("issue"),
            "topic_focus": focus_name,
            "focus_remaining": len(focused),
            "story_json_path": None if chosen_path == str(STORIES_CONFIG) else chosen_path,
            "runs_completed": len(runs),
            "max_uploads": int(cfg.get("max_uploads", 21)),
        }

    if focus_keywords and priority_only:
        return {
            "status": "need_new_story",
            "reason": f"All preset {focus_name or 'topic_focus'} stories used; generate a new {focus_name or 'focused'} story JSON in work/",
            "topic_focus": focus_name,
            "want_universe": "marvel",
        }

    if not candidates:
        return {"status": "need_new_story", "reason": "All preset stories used; generate a new Marvel/DC story JSON in work/", "want_universe": want_univ}

    # Prefer matching alternating universe
    preferred = [c for c in candidates if c[1].get("universe", "").lower() == want_univ]
    chosen_path, chosen = preferred[0] if preferred else candidates[0]

    # If chosen came from comics_stories.json, pass --story <id>; if standalone file, pass --story-json <path>
    return {
        "status": "ready",
        "story_id": chosen["id"],
        "universe": chosen.get("universe"),
        "issue": chosen.get("issue"),
        "story_json_path": None if chosen_path == str(STORIES_CONFIG) else chosen_path,
        "runs_completed": len(runs),
        "max_uploads": int(cfg.get("max_uploads", 21)),
    }


def record_upload(cfg: dict[str, Any], meta_path: Path) -> dict[str, Any]:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    up = meta.get("upload", {})
    if up.get("status") != "uploaded":
        raise RuntimeError(f"Cannot record non-uploaded meta: {meta_path}")
    entry = {
        "job_id": meta["job_id"],
        "story_id": meta["story_id"],
        "universe": meta.get("universe"),
        "video_id": up.get("video_id"),
        "shorts_url": up.get("shorts_url"),
        "uploaded_at": up.get("uploaded_at"),
    }
    cfg.setdefault("runs", []).append(entry)
    save_campaign(cfg)
    active, reason = is_active(cfg)
    return {"recorded": entry, "active": active, "status": reason}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--pick-next", action="store_true")
    parser.add_argument("--record-upload", help="Path to uploaded *_meta.json")
    args = parser.parse_args()

    cfg = load_campaign()
    if args.pick_next:
        print(json.dumps(pick_next_story(cfg), indent=2))
    elif args.record_upload:
        print(json.dumps(record_upload(cfg, Path(args.record_upload)), indent=2))
    else:
        active, reason = is_active(cfg)
        print(json.dumps({
            "campaign_id": cfg.get("campaign_id"),
            "active": active,
            "status": reason,
            "runs_completed": len(cfg.get("runs", [])),
            "max_uploads": cfg.get("max_uploads", 21),
            "end_at": cfg.get("end_at"),
        }, indent=2))


if __name__ == "__main__":
    main()
