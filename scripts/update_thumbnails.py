"""Update thumbnails on existing or scheduled YouTube Shorts via YouTube Data API v3."""
import argparse
import json
import sys
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import youtube_upload


def set_thumbnail(video_id: str, thumbnail_path: Path) -> dict:
    if not thumbnail_path.exists():
        raise FileNotFoundError(f"Thumbnail not found: {thumbnail_path}")
    creds = youtube_upload.get_credentials(allow_interactive=False)
    youtube = build("youtube", "v3", credentials=creds)
    mime = "image/png" if thumbnail_path.suffix.lower() == ".png" else "image/jpeg"
    resp = youtube.thumbnails().set(
        videoId=video_id,
        media_body=MediaFileUpload(str(thumbnail_path), mimetype=mime),
    ).execute()
    return {"video_id": video_id, "thumbnail": str(thumbnail_path), "items": resp.get("items", [])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--video-id", required=True, help="YouTube video ID")
    parser.add_argument("--thumbnail", required=True, help="Path to JPEG/PNG thumbnail")
    args = parser.parse_args()
    res = set_thumbnail(args.video_id, Path(args.thumbnail))
    print(json.dumps(res, indent=2))
