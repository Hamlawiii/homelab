#!/usr/bin/env python3
"""
nd-trash-1star.py — trash songs rated 1 star in Navidrome, on the HP.

Flow:
  1. Log in to Navidrome (native API) and fetch every song.
  2. Keep the ones rated exactly 1 star.
  3. Map each one to its file in ~/Music/library and show the list.
  4. Only after you type "yes": gio trash each song + its .lrc/.txt sidecars,
     then remove album/artist folders left empty.
  5. Print the rsync dry run to run next. Nothing on the homelab is touched.

Config: ~/.config/nd-cleanup.conf (chmod 600), three lines:
  ND_URL=http://192.168.1.50:4533
  ND_USER=your_navidrome_user
  ND_PASS=your_navidrome_password

Python 3 standard library only.
"""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

LIBRARY = (Path.home() / "Music" / "library").resolve()  # resolve() in case ~/Music is a symlink
CONFIG = Path.home() / ".config" / "nd-cleanup.conf"
CONTAINER_MUSIC = "/music/"      # Navidrome sees the library at /music (compose.yaml)
SIDECARS = (".lrc", ".txt")
PAGE = 500


def load_config():
    if not CONFIG.exists():
        sys.exit(f"Missing {CONFIG}. Create it (see the top of this script).")
    if CONFIG.stat().st_mode & 0o077:
        sys.exit(f"{CONFIG} is readable by others. Run: chmod 600 {CONFIG}")
    cfg = {}
    for line in CONFIG.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    for key in ("ND_URL", "ND_USER", "ND_PASS"):
        if not cfg.get(key):
            sys.exit(f"{key} missing in {CONFIG}")
    return cfg["ND_URL"].rstrip("/"), cfg["ND_USER"], cfg["ND_PASS"]


def login(url, user, password):
    body = json.dumps({"username": user, "password": password}).encode()
    req = urllib.request.Request(
        f"{url}/auth/login", data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)["token"]


def fetch_songs(url, token):
    songs, start = [], 0
    while True:
        req = urllib.request.Request(
            f"{url}/api/song?_start={start}&_end={start + PAGE}",
            headers={"x-nd-authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            batch = json.load(r)
        songs.extend(batch)
        if len(batch) < PAGE:
            return songs
        start += PAGE


def to_local(path):
    """Navidrome path -> file under ~/Music/library (or None)."""
    if path.startswith(CONTAINER_MUSIC):
        rel = path[len(CONTAINER_MUSIC):]
    elif path.startswith("/"):
        return None                      # unknown absolute path: don't guess
    else:
        rel = path
    local = (LIBRARY / rel).resolve()
    if LIBRARY.resolve() not in local.parents:
        return None                      # never step outside the library
    return local


def main():
    url, user, password = load_config()
    try:
        token = login(url, user, password)
        songs = fetch_songs(url, token)
    except Exception as e:
        sys.exit(f"Could not talk to Navidrome at {url}: {e}")

    rated = [s for s in songs if s.get("rating") == 1]
    print(f"{len(songs)} songs in Navidrome, {len(rated)} rated 1 star.\n")
    if not rated:
        return

    found, problems = [], []
    for s in rated:
        label = f"{s.get('artist', '?')} — {s.get('title', '?')}"
        local = to_local(s.get("path", ""))
        if local and local.is_file():
            found.append((label, local))
        else:
            problems.append((label, s.get("path", "")))

    if problems:
        print("Not found on the HP (skipped — check by hand):")
        for label, p in problems:
            print(f"  ! {label}\n      Navidrome path: {p}")
        print()
    if not found:
        return

    print("Will move to the HP Trash (with .lrc/.txt sidecars):")
    for label, local in found:
        print(f"  - {label}\n      {local.relative_to(LIBRARY)}")
    if input(f"\nTrash these {len(found)} song(s)? Type yes: ").strip() != "yes":
        print("Nothing changed.")
        return

    folders = set()
    for _, local in found:
        targets = [local] + [local.with_suffix(ext) for ext in SIDECARS
                             if local.with_suffix(ext).exists()]
        for t in targets:
            subprocess.run(["gio", "trash", str(t)], check=True)
            print(f"  trashed {t.relative_to(LIBRARY)}")
        folders.update([local.parent, local.parent.parent])

    # Remove album, then artist folders, only if now empty (never the library itself).
    for d in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        if d != LIBRARY and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            print(f"  removed empty folder {d.relative_to(LIBRARY)}")

    print("\nDone on the HP. Next, mirror to the homelab — dry run first:")
    print("  rsync -avhn --delete ~/Music/library/ your_ssh_user@your_homelab:/srv/media/music/")


if __name__ == "__main__":
    main()
