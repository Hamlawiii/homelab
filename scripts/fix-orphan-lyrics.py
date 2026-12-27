#!/usr/bin/env python3
"""
fix-orphan-lyrics.py — after Picard moves songs, put their .lrc/.txt back next to them.

Finds lyrics files in ~/Music/library with no song beside them, looks for the one song
in the library with the same file name, and moves the lyrics next to it. Then removes
folders left empty. Dry run by default; add --apply to actually move.

  ./fix-orphan-lyrics.py           # show what would happen
  ./fix-orphan-lyrics.py --apply   # do it
"""

import sys
from pathlib import Path

LIBRARY = (Path.home() / "Music" / "library").resolve()  # resolve() in case ~/Music is a symlink
AUDIO = {".mp3", ".m4a", ".flac", ".ogg", ".opus"}
LYRICS = {".lrc", ".txt"}
apply = "--apply" in sys.argv


def rel(p):
    return str(p.relative_to(LIBRARY))


songs_by_name = {}
for p in LIBRARY.rglob("*"):
    if p.is_file() and p.suffix.lower() in AUDIO:
        songs_by_name.setdefault(p.stem, []).append(p)

orphans = [p for p in sorted(LIBRARY.rglob("*"))
           if p.is_file() and p.suffix.lower() in LYRICS
           and not any(p.with_suffix(ext).exists() for ext in AUDIO)]

print(f"{len(orphans)} lyrics file(s) without a song next to them.\n")
moved = 0
for lyr in orphans:
    matches = songs_by_name.get(lyr.stem, [])
    if len(matches) != 1:
        print(f"  ? {rel(lyr)}  — {len(matches)} song(s) with that name, left alone")
        continue
    dest = matches[0].with_suffix(lyr.suffix)
    if dest.exists():
        print(f"  = {rel(lyr)}  — song already has {dest.suffix}, left alone")
        continue
    print(f"  {'move' if apply else 'would move'} {rel(lyr)}\n      -> {rel(dest)}")
    if apply:
        lyr.rename(dest)
        moved += 1

if apply:
    for d in sorted((p for p in LIBRARY.rglob("*") if p.is_dir()),
                    key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
            print(f"  removed empty folder {rel(d)}")
    print(f"\nMoved {moved}. Next: ./music-add.py --allow-delete")
else:
    print("\nDry run — nothing changed. Run again with --apply to do it.")
