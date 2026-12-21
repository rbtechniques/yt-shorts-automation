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
    tmp = CAMPAIGN_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(CAMPAIGN_PATH)


def is_active(cfg: dict[str, Any]) -> tuple[bool, str]:
    if not cfg.get("enabled", True):
        return False, "campaign disabled"
    runs = cfg.get("runs", [])
    max_u = cfg.get("max_uploads")
    if max_u is not None and int(max_u) > 0 and len(runs) >= int(max_u):
        return False, f"reached max_uploads ({len(runs)}/{int(max_u)})"
    end_at_raw = cfg.get("end_at")
    if end_at_raw:
        now = datetime.now().astimezone()
        end_at = datetime.fromisoformat(end_at_raw)
        if end_at.tzinfo is None:
            end_at = end_at.astimezone()
        if now > end_at:
            return False, f"past end_at ({end_at_raw})"
    if max_u is not None and int(max_u) > 0:
        return True, f"active ({len(runs)}/{int(max_u)} uploaded)"
    return True, f"active ({len(runs)} uploaded, continuous)"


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
        " ".join(str(t) for t in story.get("tags", [])),
    ]).lower()
    return any(kw in haystack for kw in keywords)


def _load_all_stories() -> list[tuple[str, dict[str, Any]]]:
    items: list[tuple[str, dict[str, Any]]] = []
    seen_ids: set[str] = set()
    if STORIES_CONFIG.exists():
        for s in json.loads(STORIES_CONFIG.read_text(encoding="utf-8")).get("stories", []):
            sid = s.get("id")
            if sid and sid not in seen_ids:
                seen_ids.add(sid)
                items.append((str(STORIES_CONFIG), s))
    if BATCH_STORIES_DIR.exists():
        for p in sorted(BATCH_STORIES_DIR.glob("*.json")):
            if p.name.endswith("_meta.json"):
                continue
            s = json.loads(p.read_text(encoding="utf-8"))
            sid = s.get("id")
            if sid and sid not in seen_ids:
                seen_ids.add(sid)
                items.append((str(p), s))
    return items


def _count_consecutive_focus_runs(
    runs: list[dict[str, Any]],
    focus: dict[str, Any],
    stories_by_id: dict[str, dict[str, Any]],
) -> int:
    focus_name = str(focus.get("name", "")).strip()
    count = 0
    for r in reversed(runs):
        run_topic = r.get("topic_focus")
        if run_topic is not None:
            is_focus = bool(focus_name and str(run_topic).strip() == focus_name)
        else:
            sid = r.get("story_id", "")
            story = stories_by_id.get(sid)
            if story is not None:
                is_focus = _matches_topic_focus(story, focus)
            else:
                is_focus = _matches_topic_focus({"id": sid}, focus)
        if is_focus:
            count += 1
        else:
            break
    return count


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
    ratio_focus = int(focus.get("ratio_focus") or 0)
    ratio_other = int(focus.get("ratio_other") or 0)
    other_univ = str(focus.get("other_universe") or "DC").strip().lower()

    # Alternate Marvel / DC based on last run when enabled
    last_univ = (runs[-1].get("universe", "").lower() if runs else "")
    want_univ = "dc" if last_univ == "marvel" else "marvel"

    all_stories = _load_all_stories()
    stories_by_id = {s["id"]: s for _, s in all_stories}
    candidates = [(path, s) for path, s in all_stories if s.get("id") not in used]

    if focus_keywords:
        focused = [c for c in candidates if _matches_topic_focus(c[1], focus)]
        other = [c for c in candidates if not _matches_topic_focus(c[1], focus)]
        consecutive_focus = _count_consecutive_focus_runs(runs, focus, stories_by_id)
    else:
        focused = []
        other = candidates
        consecutive_focus = 0

    mix_enabled = bool(focus_keywords and ratio_focus > 0 and ratio_other > 0)
    mix_label = f"{ratio_focus}:{ratio_other}" if mix_enabled else None

    if mix_enabled and consecutive_focus >= ratio_focus:
        other_pref = [c for c in other if c[1].get("universe", "").lower() == other_univ]
        if other_pref or other:
            chosen_path, chosen = other_pref[0] if other_pref else other[0]
            return {
                "status": "ready",
                "story_id": chosen["id"],
                "universe": chosen.get("universe"),
                "issue": chosen.get("issue"),
                "topic_focus": None,
                "slot_type": "other",
                "mix_ratio": mix_label,
                "consecutive_focus": consecutive_focus,
                "focus_remaining": len(focused),
                "other_remaining": len(other_pref) if other_pref else len(other),
                "story_json_path": None if chosen_path == str(STORIES_CONFIG) else chosen_path,
                "runs_completed": len(runs),
                "max_uploads": None if cfg.get("max_uploads") is None else int(cfg["max_uploads"]),
            }
        return {
            "status": "need_new_story",
            "reason": f"Mix slot due for {other_univ.upper()} ({mix_label} cycle after {consecutive_focus} {focus_name} shorts), but no unused {other_univ.upper()} preset stories remain.",
            "topic_focus": None,
            "slot_type": "other",
            "mix_ratio": mix_label,
            "want_universe": other_univ,
        }

    if focused:
        if use_alternation:
            preferred = [c for c in focused if c[1].get("universe", "").lower() == want_univ]
            chosen_path, chosen = preferred[0] if preferred else focused[0]
        else:
            chosen_path, chosen = focused[0]
        out: dict[str, Any] = {
            "status": "ready",
            "story_id": chosen["id"],
            "universe": chosen.get("universe"),
            "issue": chosen.get("issue"),
            "topic_focus": focus_name,
            "slot_type": "focus",
            "focus_remaining": len(focused),
            "story_json_path": None if chosen_path == str(STORIES_CONFIG) else chosen_path,
            "runs_completed": len(runs),
            "max_uploads": None if cfg.get("max_uploads") is None else int(cfg["max_uploads"]),
        }
        if mix_enabled:
            out["mix_ratio"] = mix_label
            out["consecutive_focus"] = consecutive_focus
            out["next_other_in"] = max(0, ratio_focus - consecutive_focus)
        return out

    if focus_keywords and priority_only:
        return {
            "status": "need_new_story",
            "reason": f"All preset {focus_name or 'topic_focus'} stories used; generate a new {focus_name or 'focused'} story JSON in work/",
            "topic_focus": focus_name,
            "slot_type": "focus",
            "mix_ratio": mix_label,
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
        "max_uploads": None if cfg.get("max_uploads") is None else int(cfg["max_uploads"]),
    }


def record_upload(cfg: dict[str, Any], meta_path: Path) -> dict[str, Any]:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    up = meta.get("upload", {})
    if up.get("status") != "uploaded":
        raise RuntimeError(f"Cannot record non-uploaded meta: {meta_path}")
    runs = cfg.setdefault("runs", [])
    job_id = meta["job_id"]
    video_id = up.get("video_id")
    existing = next(
        (r for r in runs if (video_id and r.get("video_id") == video_id) or r.get("job_id") == job_id),
        None,
    )
    if existing is not None:
        active, reason = is_active(cfg)
        return {"recorded": existing, "already_recorded": True, "active": active, "status": reason}

    focus = cfg.get("topic_focus") or {}
    stories_by_id = {s["id"]: s for _, s in _load_all_stories()}
    probe = dict(stories_by_id.get(meta["story_id"], {}))
    probe.setdefault("id", meta["story_id"])
    probe.setdefault("issue", meta.get("issue", ""))
    probe.setdefault("title", meta.get("title", ""))
    probe.setdefault("tags", meta.get("tags", []))
    matched_topic = focus.get("name") if (focus.get("keywords") and _matches_topic_focus(probe, focus)) else None

    entry = {
        "job_id": job_id,
        "story_id": meta["story_id"],
        "universe": meta.get("universe"),
        "topic_focus": matched_topic,
        "video_id": video_id,
        "shorts_url": up.get("shorts_url"),
        "uploaded_at": up.get("uploaded_at"),
    }
    runs.append(entry)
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
            "continuous": cfg.get("max_uploads") is None and not cfg.get("end_at"),
            "runs_completed": len(cfg.get("runs", [])),
            "max_uploads": cfg.get("max_uploads"),
            "end_at": cfg.get("end_at"),
        }, indent=2))


if __name__ == "__main__":
    main()
