"""Analyze YouTube Shorts performance from Studio CSV exports or optional YouTube Analytics API."""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN_PATH = ROOT / "config" / "weekly_campaign.json"
STORIES_CONFIG = ROOT / "config" / "comics_stories.json"
INSIGHTS_PATH = ROOT / "config" / "performance_insights.json"
TOKEN_FILE = ROOT / "config" / "token.json"

REQUIRED_ANALYTICS_SCOPES = {
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
}


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().replace(",", "").replace("%", "")
    if not s or s.lower() in ("-", "n/a", "nan"):
        return None
    # Handle mm:ss or hh:mm:ss durations
    if ":" in s:
        parts = s.split(":")
        try:
            nums = [float(x) for x in parts]
            if len(nums) == 2:
                return nums[0] * 60 + nums[1]
            if len(nums) == 3:
                return nums[0] * 3600 + nums[1] * 60 + nums[2]
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


def _norm_col(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _load_campaign_index() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_vid: dict[str, dict[str, Any]] = {}
    stories: dict[str, dict[str, Any]] = {}
    if STORIES_CONFIG.exists():
        for s in json.loads(STORIES_CONFIG.read_text(encoding="utf-8")).get("stories", []):
            if s.get("id"):
                stories[s["id"]] = s
    if CAMPAIGN_PATH.exists():
        camp = json.loads(CAMPAIGN_PATH.read_text(encoding="utf-8"))
        for r in camp.get("runs", []):
            vid = r.get("video_id")
            if vid:
                st = stories.get(r.get("story_id", ""), {})
                by_vid[vid] = {**st, **r}
    return by_vid, stories


def _load_csv_metrics(csv_path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return rows
        col_map = {_norm_col(c): c for c in reader.fieldnames}

        def _pick(row: dict[str, str], aliases: list[str]) -> float | None:
            for a in aliases:
                key = _norm_col(a)
                if key in col_map:
                    return _to_float(row.get(col_map[key]))
            return None

        def _pick_str(row: dict[str, str], aliases: list[str]) -> str:
            for a in aliases:
                key = _norm_col(a)
                if key in col_map:
                    return str(row.get(col_map[key]) or "").strip()
            return ""

        for row in reader:
            vid = _pick_str(row, ["Content", "Video ID", "video_id"])
            title = _pick_str(row, ["Video title", "Title"])
            if not vid or vid.lower() == "total":
                continue
            rows.append({
                "video_id": vid,
                "title": title,
                "views": _pick(row, ["Views"]),
                "engaged_views": _pick(row, ["Engaged views"]),
                "shown_in_feed": _pick(row, ["Shown in feed", "Feed impressions", "Impressions"]),
                "viewed_pct": _pick(row, ["Stayed to watch (%)", "Viewed (vs. swiped away)", "Viewed %"]),
                "avd_sec": _pick(row, ["Average view duration"]),
                "apv_pct": _pick(row, ["Average percentage viewed (%)", "Average percentage viewed"]),
                "subscribers": _pick(row, ["Subscribers gained", "Subscribers"]),
                "shares": _pick(row, ["Shares"]),
                "comments": _pick(row, ["Comments added", "Comments"]),
                "likes": _pick(row, ["Likes"]),
            })
    return rows


def _load_api_metrics(days: int = 28) -> list[dict[str, Any]]:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not TOKEN_FILE.exists():
        raise RuntimeError("Missing config/token.json. Pass --csv <studio_export.csv> instead.")
    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    granted = set(tok.get("scopes") or [])
    if not REQUIRED_ANALYTICS_SCOPES.issubset(granted):
        raise RuntimeError(
            "config/token.json lacks analytics scopes (currently only has: "
            f"{sorted(granted)}). Either export a Shorts CSV from YouTube Studio and pass --csv <file>, "
            "or re-authorize once with: python3 scripts/youtube_upload.py --auth-only --analytics-scopes"
        )

    creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), sorted(granted))
    by_vid, _ = _load_campaign_index()
    vids = list(by_vid.keys())
    if not vids:
        return []

    yt = build("youtube", "v3", credentials=creds)
    yta = build("youtubeAnalytics", "v2", credentials=creds)

    stats_by_vid: dict[str, dict[str, Any]] = {}
    for i in range(0, len(vids), 50):
        resp = yt.videos().list(part="snippet,statistics", id=",".join(vids[i:i + 50])).execute()
        for item in resp.get("items", []):
            st = item.get("statistics") or {}
            stats_by_vid[item["id"]] = {
                "title": (item.get("snippet") or {}).get("title", ""),
                "views": _to_float(st.get("viewCount")),
                "likes": _to_float(st.get("likeCount")),
                "comments": _to_float(st.get("commentCount")),
            }

    end_d = datetime.now(timezone.utc).date()
    start_d = end_d - timedelta(days=max(1, days))
    report = yta.reports().query(
        ids="channel==MINE",
        startDate=start_d.isoformat(),
        endDate=end_d.isoformat(),
        metrics="views,engagedViews,averageViewDuration,averageViewPercentage,subscribersGained,shares,comments",
        dimensions="video",
        filters=f"video=={','.join(vids[:50])}",
    ).execute()

    headers = [h["name"] for h in report.get("columnHeaders", [])]
    rows: list[dict[str, Any]] = []
    for raw in report.get("rows", []):
        m = dict(zip(headers, raw))
        vid = str(m.get("video"))
        s_info = stats_by_vid.get(vid, {})
        rows.append({
            "video_id": vid,
            "title": s_info.get("title", ""),
            "views": _to_float(m.get("views")) or s_info.get("views"),
            "engaged_views": _to_float(m.get("engagedViews")),
            "shown_in_feed": None,
            "viewed_pct": None,
            "avd_sec": _to_float(m.get("averageViewDuration")),
            "apv_pct": _to_float(m.get("averageViewPercentage")),
            "subscribers": _to_float(m.get("subscribersGained")),
            "shares": _to_float(m.get("shares")),
            "comments": _to_float(m.get("comments")) or s_info.get("comments"),
            "likes": s_info.get("likes"),
        })
    return rows


def analyze_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_vid, _ = _load_campaign_index()
    enriched: list[dict[str, Any]] = []
    pillar_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    preset_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for r in rows:
        meta = by_vid.get(r["video_id"], {})
        item = {
            **r,
            "story_id": meta.get("story_id"),
            "pillar": meta.get("pillar") or meta.get("topic") or "Unclassified",
            "visual_preset": meta.get("visual_preset") or "legacy",
            "canon_type": meta.get("canon_type") or "comic_canon",
        }
        enriched.append(item)
        pillar_buckets[item["pillar"]].append(item)
        preset_buckets[item["visual_preset"]].append(item)

    def _avg(items: list[dict[str, Any]], key: str) -> float | None:
        vals = [float(x[key]) for x in items if x.get(key) is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    overall_viewed = _avg(enriched, "viewed_pct")
    overall_apv = _avg(enriched, "apv_pct")
    overall_avd = _avg(enriched, "avd_sec")
    overall_views = _avg(enriched, "views")

    # Compute relative pillar scores (-3 .. +5) to gently bias weekly_campaign.py
    pillar_summary: dict[str, dict[str, Any]] = {}
    pillar_scores: dict[str, float] = {}
    for pil, items in pillar_buckets.items():
        apv = _avg(items, "apv_pct")
        viewed = _avg(items, "viewed_pct")
        views = _avg(items, "views")
        score = 0.0
        if apv is not None and overall_apv:
            score += (apv - overall_apv) / 10.0
        if viewed is not None and overall_viewed:
            score += (viewed - overall_viewed) / 8.0
        if views is not None and overall_views and overall_views > 0:
            score += max(-1.5, min(2.0, (views / overall_views) - 1.0))
        pillar_scores[pil.lower()] = round(max(-3.0, min(5.0, score)), 2)
        pillar_summary[pil] = {
            "count": len(items),
            "avg_views": views,
            "avg_viewed_pct": viewed,
            "avg_apv_pct": apv,
            "avg_avd_sec": _avg(items, "avd_sec"),
            "score": pillar_scores[pil.lower()],
        }

    recommendations: list[str] = []
    if overall_viewed is not None:
        if overall_viewed < 60.0:
            recommendations.append(
                f"Average Viewed vs Swiped Away is {overall_viewed:.1f}% (<60%): test sharper 1–2s opening hooks, faster first visual motion, and clearer opening_text."
            )
        elif overall_viewed >= 72.0:
            recommendations.append(
                f"Strong scroll-stop rate ({overall_viewed:.1f}% stayed to watch): double down on the top-performing opening hook patterns."
            )
    if overall_apv is not None:
        if overall_apv < 75.0:
            recommendations.append(
                f"Average Percentage Viewed is {overall_apv:.1f}%: tighten scripts toward 25–35s and increase visual cuts inside the backstory section."
            )
        elif overall_apv >= 95.0:
            recommendations.append(
                f"High retention ({overall_apv:.1f}% APV): current pacing and payoff timing are working well."
            )

    weak_hooks = [
        {"video_id": x["video_id"], "story_id": x["story_id"], "viewed_pct": x["viewed_pct"]}
        for x in enriched
        if x.get("viewed_pct") is not None and x["viewed_pct"] < 55.0
    ]
    top_winners = sorted(
        enriched,
        key=lambda x: ((x.get("apv_pct") or 0.0) * 0.5 + (x.get("viewed_pct") or 0.0) * 0.5, x.get("views") or 0.0),
        reverse=True,
    )[:5]

    if not recommendations:
        recommendations.append(
            "Collect Viewed vs Swiped Away and APV data from more Shorts (Studio CSV or --api) to unlock hook and pillar tuning."
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "videos_analyzed": len(enriched),
        "overall": {
            "avg_views": overall_views,
            "avg_viewed_pct": overall_viewed,
            "avg_avd_sec": overall_avd,
            "avg_apv_pct": overall_apv,
            "total_subscribers": sum(float(x["subscribers"] or 0.0) for x in enriched),
            "total_shares": sum(float(x["shares"] or 0.0) for x in enriched),
            "total_comments": sum(float(x["comments"] or 0.0) for x in enriched),
        },
        "pillar_summary": pillar_summary,
        "pillar_scores": pillar_scores,
        "preset_summary": {
            k: {
                "count": len(v),
                "avg_viewed_pct": _avg(v, "viewed_pct"),
                "avg_apv_pct": _avg(v, "apv_pct"),
            }
            for k, v in preset_buckets.items()
        },
        "weak_hooks": weak_hooks,
        "top_winners": [
            {
                "video_id": w["video_id"],
                "story_id": w["story_id"],
                "pillar": w["pillar"],
                "views": w["views"],
                "viewed_pct": w["viewed_pct"],
                "apv_pct": w["apv_pct"],
            }
            for w in top_winners
        ],
        "recommendations": recommendations,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", help="Path to YouTube Studio Shorts CSV export")
    parser.add_argument("--api", action="store_true", help="Pull metrics via YouTube Data/Analytics API (requires readonly/analytics OAuth scopes)")
    parser.add_argument("--days", type=int, default=28)
    parser.add_argument("--out", default=str(INSIGHTS_PATH))
    args = parser.parse_args()

    if args.csv:
        rows = _load_csv_metrics(Path(args.csv))
    elif args.api:
        rows = _load_api_metrics(days=args.days)
    else:
        by_vid, _ = _load_campaign_index()
        print(json.dumps({
            "status": "setup_needed",
            "tracked_uploads": len(by_vid),
            "options": [
                "Export YouTube Studio Shorts CSV and run: python3 scripts/analytics_report.py --csv <file.csv>",
                "Or re-auth once with: python3 scripts/youtube_upload.py --auth-only --analytics-scopes && python3 scripts/analytics_report.py --api",
            ],
        }, indent=2))
        return

    insights = analyze_metrics(rows)
    out_p = Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(insights, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_p)
    print(json.dumps(insights, indent=2))


if __name__ == "__main__":
    main()
