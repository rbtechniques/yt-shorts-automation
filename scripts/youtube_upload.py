"""YouTube Data API v3 OAuth2 authenticator and Shorts uploader."""
import argparse
import base64
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
CLIENT_SECRET = CONFIG_DIR / "client_secret.json"
TOKEN_FILE = CONFIG_DIR / "token.json"
UPLOAD_HISTORY = ROOT / "output" / "upload_history.json"

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _decode_secret_env(var_name: str) -> str | None:
    raw = os.environ.get(var_name, "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        return raw
    try:
        return base64.b64decode(raw).decode("utf-8")
    except Exception:
        return raw


def get_credentials(allow_interactive: bool = False, force_reauth: bool = False) -> Credentials:
    creds = None
    if not force_reauth and TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    elif not force_reauth:
        token_env = _decode_secret_env("YOUTUBE_TOKEN_JSON")
        if token_env:
            creds = Credentials.from_authorized_user_info(json.loads(token_env), SCOPES)

    if not force_reauth and creds and creds.valid:
        return creds

    if not force_reauth and creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        try:
            TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        except OSError:
            pass
        return creds

    if not allow_interactive:
        missing = []
        if not CLIENT_SECRET.exists() and not os.environ.get("YOUTUBE_CLIENT_SECRET_JSON"):
            missing.append(str(CLIENT_SECRET))
        if not TOKEN_FILE.exists() and not os.environ.get("YOUTUBE_TOKEN_JSON"):
            missing.append(str(TOKEN_FILE))
        raise RuntimeError(
            "YouTube OAuth not configured for unattended upload. "
            f"Missing/expired: {', '.join(missing)}. "
            "Place your Google Cloud OAuth Desktop client JSON at config/client_secret.json "
            "and run: python scripts/youtube_upload.py --auth-only "
            "(or set YOUTUBE_TOKEN_JSON in your remote environment)."
        )

    if not CLIENT_SECRET.exists():
        secret_env = _decode_secret_env("YOUTUBE_CLIENT_SECRET_JSON")
        if secret_env:
            CLIENT_SECRET.parent.mkdir(parents=True, exist_ok=True)
            CLIENT_SECRET.write_text(secret_env, encoding="utf-8")
        else:
            raise FileNotFoundError(
                f"Missing {CLIENT_SECRET}. Download OAuth 2.0 Desktop Client JSON from Google Cloud Console "
                "(enable YouTube Data API v3) and save it to config/client_secret.json."
            )

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="select_account consent")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return creds


def _normalize_publish_at(publish_at: str) -> str:
    """Validate and convert an ISO-8601 timestamp (local if naive) to UTC RFC3339."""
    dt = datetime.fromisoformat(publish_at.strip())
    if dt.tzinfo is None:
        dt = dt.astimezone()
    dt_utc = dt.astimezone(timezone.utc)
    if dt_utc <= datetime.now(timezone.utc):
        raise ValueError(f"publish_at must be in the future: {publish_at}")
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_short(
    video_path: Path,
    title: str,
    description: str,
    tags: list[str],
    privacy: str = "public",
    category_id: str = "23",
    thumbnail_path: Path | None = None,
    publish_at: str | None = None,
) -> dict:
    if "#shorts" not in title.lower() and "#shorts" not in description.lower():
        title = f"{title} #shorts"
    if len(title) > 100:
        title = title[:97].rstrip() + "..."

    creds = get_credentials(allow_interactive=False)
    youtube = build("youtube", "v3", credentials=creds)

    publish_at_utc = _normalize_publish_at(publish_at) if publish_at else None
    effective_privacy = "private" if publish_at_utc else privacy

    status_body: dict = {
        "privacyStatus": effective_privacy,
        "selfDeclaredMadeForKids": False,
    }
    if publish_at_utc:
        status_body["publishAt"] = publish_at_utc

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags[:15],
            "categoryId": category_id,
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Upload progress: {int(status.progress() * 100)}%", flush=True)

    vid = response["id"]
    thumb_status = "none"
    if thumbnail_path and Path(thumbnail_path).exists():
        try:
            youtube.thumbnails().set(
                videoId=vid,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute()
            thumb_status = "uploaded"
        except HttpError as exc:
            thumb_status = f"skipped ({exc.resp.status})"
        except Exception as exc:
            thumb_status = f"skipped ({exc})"

    record = {
        "video_id": vid,
        "shorts_url": f"https://youtube.com/shorts/{vid}",
        "title": title,
        "privacy": effective_privacy,
        "publish_at": publish_at_utc,
        "thumbnail_status": thumb_status,
        "file": str(video_path),
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }

    UPLOAD_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    hist = []
    if UPLOAD_HISTORY.exists():
        hist = json.loads(UPLOAD_HISTORY.read_text(encoding="utf-8"))
    hist.append(record)
    UPLOAD_HISTORY.write_text(json.dumps(hist, indent=2), encoding="utf-8")
    return record


def cleanup_used_files(
    work_dir: Path,
    upload_result: dict,
    *,
    keep_work: bool = False,
    output_files: list[Path] | None = None,
    delete_output: bool = False,
) -> dict:
    """Delete intermediate work files (and optionally rendered outputs) once YouTube upload succeeds."""
    if upload_result.get("status") != "uploaded":
        return {"status": "skipped", "reason": "upload_not_completed", "deleted": []}
    if keep_work and not delete_output:
        return {"status": "skipped", "reason": "keep_work", "deleted": []}

    deleted: list[str] = []
    errors: list[str] = []

    if not keep_work and work_dir and Path(work_dir).exists():
        try:
            shutil.rmtree(work_dir)
            deleted.append(str(work_dir))
        except Exception as exc:
            errors.append(f"{work_dir}: {exc}")

    if delete_output and output_files:
        for p in output_files:
            if p and Path(p).exists():
                try:
                    Path(p).unlink()
                    deleted.append(str(p))
                except Exception as exc:
                    errors.append(f"{p}: {exc}")

    return {
        "status": "cleaned" if not errors else "partial",
        "deleted": deleted,
        "errors": errors,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--auth-only", action="store_true", help="Run interactive OAuth browser consent flow (always prompts to choose channel)")
    parser.add_argument("--switch-channel", action="store_true", help="Re-authenticate and switch the authorized YouTube channel")
    parser.add_argument("--video", help="MP4 path to upload")
    parser.add_argument("--title", default="Funny Viral Moment #shorts")
    parser.add_argument("--description", default="#shorts #comedy #viral")
    parser.add_argument("--tags", default="shorts,comedy,viral")
    parser.add_argument("--privacy", choices=["public", "unlisted", "private"], default="public")
    parser.add_argument("--publish-at", default=None, help="Optional ISO-8601 scheduled publish time (forces privacy=private)")
    parser.add_argument("--category", default="23")
    parser.add_argument("--thumbnail", help="Optional JPEG thumbnail path")
    args = parser.parse_args()

    if args.auth_only or args.switch_channel:
        get_credentials(allow_interactive=True, force_reauth=True)
        print(json.dumps({"status": "authenticated", "token_file": str(TOKEN_FILE)}, indent=2))
        sys.exit(0)

    if not args.video:
        parser.error("--video is required unless --auth-only is specified")

    try:
        rec = upload_short(
            Path(args.video),
            title=args.title,
            description=args.description,
            tags=[t.strip() for t in args.tags.split(",") if t.strip()],
            privacy=args.privacy,
            category_id=args.category,
            thumbnail_path=Path(args.thumbnail) if args.thumbnail else None,
            publish_at=args.publish_at,
        )
        print(json.dumps(rec, indent=2))
    except HttpError as e:
        print(json.dumps({"status": "http_error", "detail": str(e)}), file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(json.dumps({"status": "error", "detail": str(e)}), file=sys.stderr)
        sys.exit(1)
