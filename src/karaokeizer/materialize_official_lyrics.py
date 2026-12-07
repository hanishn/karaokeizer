"""Fetch and lock artist-published lyric evidence from HTTPS Bandcamp pages."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = "karaokeizer-official-lyrics-evidence/v1"


class LyricsParser(HTMLParser):
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.capture_depth: int | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.capture_depth is not None and tag == "br":
            self.parts.append("\n")
        if tag in self.VOID_TAGS:
            return
        self.depth += 1
        classes = dict(attrs).get("class") or ""
        if self.capture_depth is None and "lyricsText" in classes.split():
            self.capture_depth = self.depth

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID_TAGS:
            return
        if self.capture_depth == self.depth:
            self.capture_depth = None
        self.depth = max(0, self.depth - 1)

    def handle_data(self, data: str) -> None:
        if self.capture_depth is not None:
            self.parts.append(data)


def extract_bandcamp_lyrics(document: bytes) -> str:
    parser = LyricsParser()
    parser.feed(document.decode("utf-8", errors="replace"))
    lines = [" ".join(html.unescape(line).split()) for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line).strip()


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def materialize(manifest_path: Path, output_path: Path) -> dict:
    import requests

    manifest = json.loads(manifest_path.resolve(strict=True).read_text(encoding="utf-8"))
    tracks = []
    for row in manifest.get("tracks", []):
        url = str(row["url"])
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname or not parsed.hostname.endswith("bandcamp.com"):
            raise ValueError(f"official lyric source must be an HTTPS Bandcamp URL: {url}")
        response = requests.get(
            url,
            headers={"User-Agent": "Karaokeizer/1 official-lyrics-evidence"},
            timeout=30,
        )
        response.raise_for_status()
        document = response.content
        final_url = response.url
        lyrics = extract_bandcamp_lyrics(document)
        instrumental = bool(row.get("instrumental"))
        if not lyrics and not instrumental:
            raise ValueError(f"official source contains no lyricsText block: {url}")
        if lyrics and instrumental:
            raise ValueError(f"track declared instrumental but official source contains lyrics: {url}")
        tracks.append({
            "track": int(row["track"]),
            "title": row["title"],
            "source_url": url,
            "resolved_url": final_url,
            "source_role": "artist-published-bandcamp-lyrics",
            "source_document_sha256": digest(document),
            "lyrics_sha256": digest(lyrics.encode("utf-8")),
            "lyrics": lyrics,
            "instrumental": instrumental,
        })
    evidence = {
        "schema": SCHEMA,
        "retrieved_utc": datetime.now(UTC).isoformat(),
        "manifest": str(manifest_path.resolve()),
        "tracks": tracks,
        "pass": bool(tracks),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return evidence


def main() -> int:
    import requests

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        evidence = materialize(args.manifest, args.output)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps({"output": str(args.output.resolve()), "tracks": len(evidence["tracks"]), "pass": evidence["pass"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
