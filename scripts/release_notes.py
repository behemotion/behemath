"""Print a release's notes, its CHANGELOG.md section:
python3 scripts/release_notes.py VERSION. The first section must be VERSION's."""

import sys
from pathlib import Path


def notes(changelog: str, version: str) -> str:
    sections = changelog.split("\n## ")[1:]
    if not sections or sections[0].split()[0] != version:
        raise SystemExit(f"CHANGELOG.md's first section is not {version}")
    return sections[0].split("\n", 1)[1].strip() + "\n"


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.stdout.write(notes((root / "CHANGELOG.md").read_text("utf-8"), sys.argv[1]))
