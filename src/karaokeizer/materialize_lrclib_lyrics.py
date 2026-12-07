"""Fetch and lock exact-signature lyric evidence from the public LRCLIB API."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = "karaokeizer-source-lyrics-evidence/v1"
API = "https://lrclib.net/api/get"


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def normalized(value: object) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value).casefold()))


def materialize(album_manifest: Path, output_path: Path) -> dict:
    import requests

    manifest_path = album_manifest.resolve(strict=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    config = manifest.get("config") or {}
    artist = str(config["artist"])
    album = str(config["album"])
    tracks = []
    for row in manifest.get("tracks", []):
        track = int(row["number"])
        title = str(row["title"])
        duration = round(float(row["source_audio"]["duration_seconds"]))
        response = requests.get(
            API,
            params={"track_name": title, "artist_name": artist, "album_name": album, "duration": duration},
            headers={"User-Agent": "Karaokeizer/1.0 (local clean-room validation)"},
            timeout=30,
        )
        response.raise_for_status()
        document = response.content
        payload = response.json()
        if normalized(payload.get("trackName")) != normalized(title):
            raise ValueError(f"LRCLIB track identity mismatch for track {track}: {payload.get('trackName')!r}")
        if normalized(payload.get("artistName")) != normalized(artist):
            raise ValueError(f"LRCLIB artist identity mismatch for track {track}: {payload.get('artistName')!r}")
        if normalized(payload.get("albumName")) != normalized(album):
            raise ValueError(f"LRCLIB album identity mismatch for track {track}: {payload.get('albumName')!r}")
        matched_duration = float(payload["duration"])
        if abs(matched_duration - duration) > 2.0:
            raise ValueError(f"LRCLIB duration mismatch for track {track}: {matched_duration} != {duration}")
        instrumental = bool(payload.get("instrumental"))
        lyrics = str(payload.get("plainLyrics") or "").strip()
        if not instrumental and not lyrics:
            raise ValueError(f"LRCLIB record contains no plain lyrics for track {track}")
        tracks.append({
            "track": track,
            "title": title,
            "source_url": response.url,
            "resolved_url": response.url,
            "source_role": "community-maintained-lrclib-lyrics",
            "source_record_id": int(payload["id"]),
            "source_document_sha256": digest(document),
            "lyrics_sha256": digest(lyrics.encode("utf-8")),
            "lyrics": lyrics,
            "instrumental": instrumental,
            "matched_identity": {
                "artist": payload["artistName"],
                "album": payload["albumName"],
                "title": payload["trackName"],
                "duration_seconds": matched_duration,
            },
        })
    evidence = {
        "schema": SCHEMA,
        "retrieved_utc": datetime.now(UTC).isoformat(),
        "album_manifest": str(manifest_path),
        "album_manifest_sha256": digest(manifest_path.read_bytes()),
        "tracks": tracks,
        "pass": bool(tracks) and len(tracks) == len(manifest.get("tracks", [])),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return evidence


def main() -> int:
    import requests

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--album-manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        evidence = materialize(args.album_manifest, args.output)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(args.output.resolve()), "tracks": len(evidence["tracks"]), "pass": evidence["pass"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
