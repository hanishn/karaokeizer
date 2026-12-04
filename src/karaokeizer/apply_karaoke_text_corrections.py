"""Apply reviewed lyric text to an existing timed transcript region.

This deliberately preserves the reviewed region's outer timing while dividing
that interval among the replacement words.  Corrections remain explicit JSON
evidence rather than hidden one-off edits to generated transcript files.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--corrections", required=True, type=Path)
    args = parser.parse_args()
    corrections = json.loads(args.corrections.read_text(encoding="utf-8"))["corrections"]
    for correction in corrections:
        path = args.transcripts / correction["file"]
        document = json.loads(path.read_text(encoding="utf-8"))
        left, right = float(correction["start"]), float(correction["end"])
        tokens = re.findall(r"\S+", correction["text"])
        overlaps = []
        for segment in document.get("segments", []):
            words = segment.get("words") or []
            selected = [word for word in words if float(word["start"]) < right and float(word["end"]) > left]
            if selected:
                overlaps.append((segment, selected))
        if not overlaps or not tokens:
            raise ValueError(f"correction must overlap timed words: {correction}")
        segment, selected = overlaps[0]
        words = segment["words"]
        first = words.index(selected[0])
        start = float(selected[0]["start"])
        end = float(overlaps[-1][1][-1]["end"])
        step = (end - start) / len(tokens)
        replacement = []
        for index, token in enumerate(tokens):
            replacement.append({
                "text": token,
                "start": round(start + index * step, 6),
                "end": round(start + (index + 1) * step, 6),
                "probability": 1.0,
                "source": "reviewed_text_correction",
            })
        # A reviewed phrase may cross Whisper's arbitrary segment boundary.
        # Insert it once in the first segment and remove every overlapped word
        # from subsequent segments while retaining unrelated surrounding words.
        for index, (target_segment, target_words) in enumerate(overlaps):
            original = target_segment["words"]
            retained = [word for word in original if word not in target_words]
            if index == 0:
                retained[first:first] = replacement
            target_segment["words"] = retained
            target_segment["text"] = " ".join(
                str(word.get("text") or word.get("word") or "").strip() for word in retained
            ).strip()
        document.setdefault("reviewed_text_corrections", []).append(correction)
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"files": len({item['file'] for item in corrections}), "corrections": len(corrections)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
