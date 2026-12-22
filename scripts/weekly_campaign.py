"""Manage the continuous Marvel Ultimate Comics Shorts campaign ledger with pillar rotation & cooldowns."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN_PATH = ROOT / "config" / "weekly_campaign.json"
HISTORY_PATH = ROOT / "config" / "comics_history.json"
STORIES_CONFIG = ROOT / "config" / "comics_stories.json"
INSIGHTS_PATH = ROOT / "config" / "performance_insights.json"
BATCH_STORIES_DIR = ROOT / "shorts_batch_20261213" / "stories"

DEFAULT_PILLARS = [
    "Doctor Doom",
    "Cosmic Entities",
    "Avengers: Secret Wars",
    "Villains & Hidden Lore",
    "Avengers: Doomsday",
    "MCU Lore",
]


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
        str(story.get("pillar", "")),
        str(story.get("issue", "")),
        str(story.get("title", "")),
        str(story.get("hook_banner", "")),
        str(story.get("shock_tag", "")),
        " ".join(str(h) for h in story.get("hashtags", [])),
        " ".join(str(t) for t in story.get("tags", [])),
    ]).lower()
    return any(kw in haystack for kw in keywords)


def _classify_pillar(story: dict[str, Any]) -> str:
    explicit = str(story.get("pillar") or "").strip()
    if explicit:
        return explicit
    blob = " ".join([
        str(story.get("id", "")),
        str(story.get("topic", "")),
        str(story.get("title", "")),
        str(story.get("issue", "")),
        str(story.get("hook_banner", "")),
    ]).lower()
    if "doomsday" in blob:
        return "Avengers: Doomsday"
    if any(k in blob for k in ("doctor doom", "god emperor doom", "rabum alal", "-doom-", "doom_")):
        return "Doctor Doom"
    if any(k in blob for k in ("beyonders", "living tribunal", "galactus", "celestial", "infinity gauntlet", "molecule man", "franklin", "cosmic")):
        return "Cosmic Entities"
    if any(k in blob for k in ("mcu", "rdj", "movie", "cinematic", "avengers 5", "brand new day")):
        return "MCU Lore"
    if any(k in blob for k in ("punisher", "kingpin", "namor", "thanos", "venom", "magneto", "wolverine", "x-men", "spiderman", "spider-man", "miles")):
        return "Villains & Hidden Lore"
    if any(k in blob for k in ("secret wars", "secret-wars", "battleworld", "incursion")):
        return "Avengers: Secret Wars"
    return "Villains & Hidden Lore"


def _normalize_issue_key(issue: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9# ]", " ", (issue or "").lower())).strip()


def _load_insights_scores() -> dict[str, float]:
    if not INSIGHTS_PATH.exists():
        return {}
    try:
        data = json.loads(INSIGHTS_PATH.read_text(encoding="utf-8"))
        out: dict[str, float] = {}
        for k, v in (data.get("pillar_scores") or {}).items():
            if isinstance(v, (int, float)):
                out[str(k).lower()] = float(v)
        return out
    except Exception:
        return {}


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
            is_focus = _matches_topic_focus(story if story is not None else {"id": sid}, focus)
        if is_focus:
            count += 1
        else:
            break
    return count


def _score_candidate(
    story: dict[str, Any],
    source_path: str,
    recent_runs: list[dict[str, Any]],
    stories_by_id: dict[str, dict[str, Any]],
    pillar_scores: dict[str, float],
    pillar_rotation: bool,
) -> tuple[float, str, bool]:
    pillar = _classify_pillar(story)
    issue_key = _normalize_issue_key(str(story.get("issue", "")))
    recent_pillars = []
    recent_issues = set()
    recent_tokens: set[str] = set()
    stop = {"secret", "wars", "marvel", "comic", "comics", "vol", "the", "and", "vs", "of", "in", "to", "a"}
    for r in recent_runs:
        rs = stories_by_id.get(r.get("story_id", ""), {})
        rp = r.get("pillar") or _classify_pillar(rs or {"id": r.get("story_id", "")})
        recent_pillars.append(rp)
        rik = _normalize_issue_key(str(r.get("issue") or rs.get("issue", "")))
        if rik:
            recent_issues.add(rik)
        for tok in re.findall(r"[a-z]{4,}", str(r.get("story_id", "")).lower()):
            if tok not in stop:
                recent_tokens.add(tok)

    score = 0.0
    # Prefer enriched stories from config/comics_stories.json over legacy batch files
    if source_path == str(STORIES_CONFIG):
        score += 4.0
    if story.get("canon_type"):
        score += 1.5
    if story.get("sources"):
        score += 1.0
    if story.get("title_variations"):
        score += 0.5

    # Penalize repeating the exact same issue or very recent pillar
    cooldown_hit = False
    if issue_key and issue_key in recent_issues:
        score -= 6.0
        cooldown_hit = True
    if pillar_rotation and recent_pillars:
        if recent_pillars[-1] == pillar:
            score -= 5.0
            cooldown_hit = True
        elif pillar in recent_pillars[-2:]:
            score -= 2.5

    # Mild penalty for heavy character/topic overlap with last 2 runs
    cand_tokens = {
        tok for tok in re.findall(r"[a-z]{4,}", str(story.get("id", "")).lower()) if tok not in stop
    }
    overlap = len(cand_tokens & recent_tokens)
    score -= min(3.0, overlap * 0.75)

    # Bias gently toward high-performing pillars from real analytics (when available)
    if pillar.lower() in pillar_scores:
        score += max(-3.0, min(5.0, pillar_scores[pillar.lower()]))

    return score, pillar, cooldown_hit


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
    marvel_only = bool(cfg.get("marvel_only", False))
    pillar_rotation = bool(cfg.get("pillar_rotation", True))
    cooldown_n = int(cfg.get("recent_cooldown_runs", 4) or 4)
    focus = cfg.get("topic_focus") or {}
    focus_name = focus.get("name")
    focus_keywords = focus.get("keywords") or []
    use_alternation = bool(focus.get("universe_alternation", False)) if marvel_only else bool(focus.get("universe_alternation", True))
    priority_only = bool(focus.get("priority_only", False))
    ratio_focus = int(focus.get("ratio_focus") or 0)
    ratio_other = int(focus.get("ratio_other") or 0)
    other_univ = str(focus.get("other_universe") or "").strip().lower()

    all_stories = _load_all_stories()
    stories_by_id = {s["id"]: s for _, s in all_stories}
    candidates = [(path, s) for path, s in all_stories if s.get("id") not in used]

    if marvel_only:
        candidates = [(p, s) for p, s in candidates if str(s.get("universe", "")).lower() == "marvel"]

    if focus_keywords:
        focused = [c for c in candidates if _matches_topic_focus(c[1], focus)]
        other = [c for c in candidates if not _matches_topic_focus(c[1], focus)]
        consecutive_focus = _count_consecutive_focus_runs(runs, focus, stories_by_id)
    else:
        focused = []
        other = candidates
        consecutive_focus = 0

    mix_enabled = bool(not marvel_only and focus_keywords and ratio_focus > 0 and ratio_other > 0 and other_univ)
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
                "pillar": _classify_pillar(chosen),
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

    pool = focused if focused else candidates
    if not pool:
        return {
            "status": "need_new_story",
            "reason": (
                "All preset Marvel stories used; generate a new Marvel story JSON in work/ following config/comics_stories.json schema."
                if marvel_only
                else "All preset stories used; generate a new Marvel/DC story JSON in work/"
            ),
            "topic_focus": focus_name,
            "want_universe": "marvel",
            "suggested_pillars": cfg.get("topic_pillars", DEFAULT_PILLARS),
        }

    if focus_keywords and priority_only and not focused:
        return {
            "status": "need_new_story",
            "reason": f"All preset {focus_name or 'topic_focus'} stories used; generate a new {focus_name or 'focused'} story JSON in work/",
            "topic_focus": focus_name,
            "slot_type": "focus",
            "want_universe": "marvel",
        }

    if use_alternation and not marvel_only:
        last_univ = runs[-1].get("universe", "").lower() if runs else ""
        want_univ = "dc" if last_univ == "marvel" else "marvel"
        preferred = [c for c in pool if c[1].get("universe", "").lower() == want_univ]
        if preferred:
            pool = preferred

    recent_runs = runs[-max(1, cooldown_n):] if runs else []
    pillar_scores = _load_insights_scores()
    ranked: list[tuple[float, int, str, dict[str, Any], str, bool]] = []
    for idx, (path, s) in enumerate(pool):
        sc, pil, cd_hit = _score_candidate(s, path, recent_runs, stories_by_id, pillar_scores, pillar_rotation)
        ranked.append((sc, -idx, path, s, pil, cd_hit))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best_score, _, chosen_path, chosen, chosen_pillar, cooldown_hit = ranked[0]

    out: dict[str, Any] = {
        "status": "ready",
        "story_id": chosen["id"],
        "universe": chosen.get("universe"),
        "issue": chosen.get("issue"),
        "pillar": chosen_pillar,
        "canon_type": chosen.get("canon_type"),
        "topic_focus": focus_name if focused else None,
        "slot_type": "focus" if focused else "marvel",
        "marvel_only": marvel_only,
        "cooldown_avoided": not cooldown_hit,
        "selection_score": round(best_score, 2),
        "focus_remaining": len(focused),
        "marvel_remaining": len(candidates) if marvel_only else sum(1 for _, s in candidates if str(s.get("universe", "")).lower() == "marvel"),
        "story_json_path": None if chosen_path == str(STORIES_CONFIG) else chosen_path,
        "runs_completed": len(runs),
        "max_uploads": None if cfg.get("max_uploads") is None else int(cfg["max_uploads"]),
    }
    if mix_enabled:
        out["mix_ratio"] = mix_label
        out["consecutive_focus"] = consecutive_focus
        out["next_other_in"] = max(0, ratio_focus - consecutive_focus)
    return out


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
        "issue": meta.get("issue"),
        "pillar": meta.get("pillar") or _classify_pillar(probe),
        "canon_type": meta.get("canon_type") or probe.get("canon_type"),
        "visual_preset": meta.get("visual_preset") or probe.get("visual_preset"),
        "bgm_mood": meta.get("bgm_mood") or probe.get("bgm_mood"),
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
            "marvel_only": bool(cfg.get("marvel_only", False)),
            "status": reason,
            "continuous": cfg.get("max_uploads") is None and not cfg.get("end_at"),
            "runs_completed": len(cfg.get("runs", [])),
            "max_uploads": cfg.get("max_uploads"),
            "end_at": cfg.get("end_at"),
            "topic_pillars": cfg.get("topic_pillars", DEFAULT_PILLARS),
        }, indent=2))


if __name__ == "__main__":
    main()
