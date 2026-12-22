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
ANALYTICS_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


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


def _atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        os.chmod(tmp, mode)
    tmp.replace(path)


def _sanitize_tags(tags: list[str]) -> list[str]:
    clean: list[str] = []
    total_len = 0
    for raw in tags:
        t = str(raw).replace("<", "").replace(">", "").strip()
        if not t or t.lower() in {c.lower() for c in clean}:
            continue
        if len(clean) >= 15:
            break
        if total_len + len(t) > 480:
            continue
        clean.append(t)
        total_len += len(t) + 1
    return clean


def _load_creds_safe() -> Credentials | None:
    if TOKEN_FILE.exists():
        try:
            info = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
            return Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
        except Exception as exc:
            print(f"WARN: Failed to read {TOKEN_FILE}: {exc}; trying YOUTUBE_TOKEN_JSON.", file=sys.stderr, flush=True)
    token_env = _decode_secret_env("YOUTUBE_TOKEN_JSON")
    if token_env:
        try:
            info = json.loads(token_env)
            return Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
        except Exception as exc:
            print(f"WARN: Failed to parse YOUTUBE_TOKEN_JSON: {exc}", file=sys.stderr, flush=True)
    return None


def _wait_for_dns(host: str, max_wait: float = 30.0) -> None:
    import socket
    import time

    deadline = time.monotonic() + max_wait
    warned = False
    while True:
        try:
            socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            return
        except OSError:
            if time.monotonic() >= deadline:
                return
            if not warned:
                print(f"Waiting for DNS resolution ({host})...", file=sys.stderr, flush=True)
                warned = True
            time.sleep(2.0)


def get_credentials(
    allow_interactive: bool = False,
    force_reauth: bool = False,
    include_analytics_scopes: bool = False,
) -> Credentials:
    import time

    creds = None if force_reauth else _load_creds_safe()

    if not force_reauth and creds and creds.valid:
        return creds

    if not force_reauth and creds and creds.expired and creds.refresh_token:
        _wait_for_dns("oauth2.googleapis.com")
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                creds.refresh(Request())
                try:
                    _atomic_write_text(TOKEN_FILE, creds.to_json(), mode=0o600)
                except OSError:
                    pass
                return creds
            except Exception as exc:
                last_exc = exc
                if attempt < 3:
                    time.sleep(2 * attempt)
        # If token.json was stale/revoked, try YOUTUBE_TOKEN_JSON before failing
        token_env = _decode_secret_env("YOUTUBE_TOKEN_JSON")
        if token_env and TOKEN_FILE.exists():
            try:
                env_creds = Credentials.from_authorized_user_info(json.loads(token_env), SCOPES)
                if env_creds.expired and env_creds.refresh_token:
                    env_creds.refresh(Request())
                if env_creds.valid:
                    _atomic_write_text(TOKEN_FILE, env_creds.to_json(), mode=0o600)
                    return env_creds
            except Exception:
                pass
        if not allow_interactive and last_exc is not None:
            raise RuntimeError(
                f"YouTube OAuth token refresh failed: {last_exc}. "
                "Re-authorize locally and update YOUTUBE_TOKEN_JSON."
            ) from last_exc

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
            _atomic_write_text(CLIENT_SECRET, secret_env, mode=0o600)
        else:
            raise FileNotFoundError(
                f"Missing {CLIENT_SECRET}. Download OAuth 2.0 Desktop Client JSON from Google Cloud Console "
                "(enable YouTube Data API v3) and save it to config/client_secret.json."
            )

    scopes = ANALYTICS_SCOPES if include_analytics_scopes else SCOPES
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), scopes)
    creds = flow.run_local_server(port=0, prompt="select_account consent")
    _atomic_write_text(TOKEN_FILE, creds.to_json(), mode=0o600)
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
    import time

    if "#shorts" not in title.lower() and "#shorts" not in description.lower():
        title = f"{title} #shorts"
    if len(title) > 100:
        title = title[:97].rstrip() + "..."

    creds = get_credentials(allow_interactive=False)
    _wait_for_dns("www.googleapis.com")
    youtube = None
    last_build_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            youtube = build("youtube", "v3", credentials=creds)
            break
        except (OSError, TimeoutError) as exc:
            last_build_exc = exc
            if attempt < 3:
                time.sleep(2 * attempt)
    if youtube is None and last_build_exc is not None:
        raise last_build_exc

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
            "tags": _sanitize_tags(tags),
            "categoryId": category_id,
        },
        "status": status_body,
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    transient_err_count = 0
    while response is None:
        try:
            status, response = request.next_chunk(num_retries=5)
            transient_err_count = 0
            if status:
                print(f"Upload progress: {int(status.progress() * 100)}%", flush=True)
        except HttpError as exc:
            if exc.resp.status in (500, 502, 503, 504) and transient_err_count < 5:
                transient_err_count += 1
                time.sleep(min(30, 2 ** transient_err_count))
                continue
            raise
        except (OSError, TimeoutError) as exc:
            if transient_err_count < 5:
                transient_err_count += 1
                print(f"WARN: Transient upload error ({exc}); retrying...", file=sys.stderr, flush=True)
                time.sleep(min(30, 2 ** transient_err_count))
                continue
            raise

    vid = response["id"]
    thumb_status = "none"
    if thumbnail_path and Path(thumbnail_path).exists():
        try:
            youtube.thumbnails().set(
                videoId=vid,
                media_body=MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg"),
            ).execute(num_retries=3)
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

    hist = []
    if UPLOAD_HISTORY.exists():
        try:
            hist = json.loads(UPLOAD_HISTORY.read_text(encoding="utf-8"))
        except Exception:
            hist = []
    hist.append(record)
    try:
        _atomic_write_text(UPLOAD_HISTORY, json.dumps(hist, indent=2))
    except Exception as exc:
        print(f"WARN: Could not write {UPLOAD_HISTORY}: {exc}", file=sys.stderr, flush=True)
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
    parser.add_argument("--analytics-scopes", action="store_true", help="Include read-only YouTube Analytics scopes during OAuth consent")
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
        get_credentials(
            allow_interactive=True,
            force_reauth=True,
            include_analytics_scopes=args.analytics_scopes,
        )
        print(
            json.dumps(
                {
                    "status": "authenticated",
                    "token_file": str(TOKEN_FILE),
                    "analytics_scopes": bool(args.analytics_scopes),
                },
                indent=2,
            )
        )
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
