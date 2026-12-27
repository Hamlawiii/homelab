#!/usr/bin/env python3
"""
music-add.py — run on the HP after tagging new music in Picard.

  0. Duplicates: warns about songs that appear twice (same artist + title, or a
     Picard-numbered "Song (1).mp3"). Warning only — the sync prompt still asks you.
  1. Lyrics: finds songs in ~/Music/library with no .lrc/.txt next to them and asks
     LRCLIB (the same source LRCGET uses). Synced lyrics -> .lrc, plain -> .txt.
     Songs LRCLIB has nothing for are remembered and skipped next time (--retry to ask again).
  2. Sync: rsync dry run to the homelab. Stops if the homelab has files the HP doesn't
     (would be deleted) unless you pass --allow-delete. Shows what will be sent and only
     does the real run after you type "yes".

Usage:
  ./music-add.py                 # lyrics + sync
  ./music-add.py --retry         # also re-ask LRCLIB for songs it missed before
  ./music-add.py --no-lyrics     # sync only
  ./music-add.py --allow-delete  # sync even if it deletes (after nd-trash-1star.py)
  ./music-add.py --check-inbox   # BEFORE Picard: spot inbox songs you already have

Config for the sync step: ~/.config/music-add.conf
  HOMELAB_USER=your_ssh_user
  HOMELAB_HOSTS=192.168.1.50,100.64.0.10   # tried in order: home IP, then Tailscale
  HOMELAB_MUSIC=/srv/media/music/

Needs: python3-mutagen  ->  sudo apt install python3-mutagen
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

try:
    import mutagen
except ImportError:
    sys.exit("Missing mutagen. Install it with: sudo apt install python3-mutagen")

LIBRARY = (Path.home() / "Music" / "library").resolve()  # resolve() in case ~/Music is a symlink
INBOX = Path.home() / "Music" / "inbox"
STATE = Path.home() / ".local" / "state" / "music-add" / "no-lyrics.txt"
AUDIO = {".mp3", ".m4a", ".flac", ".ogg", ".opus"}
CONFIG = Path.home() / ".config" / "music-add.conf"
LRCLIB = "https://lrclib.net/api"
USER_AGENT = "music-add (personal homelab script)"
SHOW_MAX = 60


# ---------- lyrics ----------

def read_tags(path):
    f = mutagen.File(path, easy=True)
    if f is None:
        return None

    def first(key):
        v = f.get(key)
        return v[0].strip() if v else ""

    artist, title, album = first("artist"), first("title"), first("album")
    duration = int(round(f.info.length)) if getattr(f, "info", None) else 0
    if not artist or not title:
        return None
    return artist, title, album, duration


def lrclib(endpoint, params):
    url = f"{LRCLIB}/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def has_lyrics(r):
    return r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental")


def find_lyrics(artist, title, album, duration):
    if album and duration:
        hit = lrclib("get", {"artist_name": artist, "track_name": title,
                             "album_name": album, "duration": duration})
        if hit and has_lyrics(hit):
            return hit
    results = lrclib("search", {"artist_name": artist, "track_name": title}) or []
    close = [r for r in results
             if has_lyrics(r) and abs((r.get("duration") or 0) - duration) <= 2]
    close.sort(key=lambda r: (not r.get("syncedLyrics"),
                              abs((r.get("duration") or 0) - duration)))
    return close[0] if close else None


def lyrics_step(retry):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tried = set(STATE.read_text(encoding="utf-8").splitlines()) if STATE.exists() else set()
    # Forget songs that no longer exist; with --retry forget everything.
    missing = set() if retry else {r for r in tried if (LIBRARY / r).exists()}

    songs = sorted(p for p in LIBRARY.rglob("*")
                   if p.is_file() and p.suffix.lower() in AUDIO)
    todo = [p for p in songs
            if not p.with_suffix(".lrc").exists()
            and not p.with_suffix(".txt").exists()
            and (retry or str(p.relative_to(LIBRARY)) not in tried)]

    print(f"Lyrics: {len(todo)} song(s) without .lrc/.txt to look up.")
    found = 0
    for p in todo:
        rel = str(p.relative_to(LIBRARY))
        t = read_tags(p)
        if not t:
            print(f"  ? no artist/title tags: {rel}")
            missing.add(rel)
            continue
        try:
            hit = find_lyrics(*t)
        except Exception as e:                      # network trouble: try again next run
            print(f"  ! LRCLIB error ({e}): {rel}")
            continue
        if hit and hit.get("syncedLyrics"):
            p.with_suffix(".lrc").write_text(hit["syncedLyrics"], encoding="utf-8")
            print(f"  + synced  {rel}")
            found += 1
        elif hit and hit.get("plainLyrics"):
            p.with_suffix(".txt").write_text(hit["plainLyrics"], encoding="utf-8")
            print(f"  + plain   {rel}")
            found += 1
        elif hit and hit.get("instrumental"):
            print(f"  ~ instrumental  {rel}")
            missing.add(rel)
        else:
            print(f"  - not found  {rel}")
            missing.add(rel)
        time.sleep(0.5)                             # be polite to LRCLIB

    STATE.write_text("".join(f"{r}\n" for r in sorted(missing)), encoding="utf-8")
    print(f"Lyrics: {found} written, {len(missing)} remembered as not on LRCLIB "
          f"(fix by hand in LRCGET, or --retry later).\n")


# ---------- duplicates ----------

def norm(s):
    return " ".join(s.casefold().split())


def duplicate_check():
    """Warn (don't block) about songs that look like they're in the library twice."""
    groups, numbered = {}, []
    for p in sorted(LIBRARY.rglob("*")):
        if not (p.is_file() and p.suffix.lower() in AUDIO):
            continue
        if re.search(r" \(\d{1,2}\)$", p.stem):           # Picard's "Song (1).mp3"
            numbered.append(p)
        t = read_tags(p)
        if t:
            groups.setdefault((norm(t[0]), norm(t[1])), []).append(p)

    dups = [v for v in groups.values() if len(v) > 1]
    if not dups and not numbered:
        print("Duplicates: none found.\n")
        return
    print("Duplicates: these look like the same song more than once —")
    for files in dups:
        print("  same artist + title:")
        for f in files:
            print(f"    {f.relative_to(LIBRARY)}")
    for f in numbered:
        if not any(f in files for files in dups):
            print(f"  numbered copy: {f.relative_to(LIBRARY)}")
    print("  To remove one: rate it 1★ in Substreamer → nd-trash-1star.py, or gio trash it here.")
    print("  (Different versions — live, remix — are fine to keep.)\n")


def norm_title(s):
    s = s.casefold()
    s = re.sub(r"[\(\[].*?[\)\]]", " ", s)              # drop (feat. x), [remastered] ...
    s = re.split(r"\s(?:feat\.?|ft\.?|featuring)\s", s)[0]
    s = re.sub(r"[^\w\s]", " ", s)                       # punctuation (keeps Arabic letters)
    return " ".join(s.split())


def basic_info(path):
    """artist, title, seconds — falls back to the file name for untagged inbox files."""
    try:
        f = mutagen.File(path, easy=True)
    except Exception:
        f = None
    artist = title = ""
    secs = 0
    if f is not None:
        artist = (f.get("artist") or [""])[0]
        title = (f.get("title") or [""])[0]
        secs = int(round(f.info.length)) if getattr(f, "info", None) else 0
    if not title:                                        # "Artist - Title.mp3" or "01 Title.mp3"
        stem = re.sub(r"^\d+[\s.-]+", "", path.stem)
        title = stem.split(" - ")[-1]
        if not artist and " - " in stem:
            artist = stem.split(" - ")[0]
    return artist, title, secs


def inbox_check():
    """Find inbox files that are probably already in the library; offer to trash them."""
    inbox = [p for p in sorted(INBOX.rglob("*")) if p.is_file() and p.suffix.lower() in AUDIO]
    if not inbox:
        sys.exit(f"No audio files in {INBOX}.")
    lib, all_lib = {}, []
    for p in LIBRARY.rglob("*"):
        if p.is_file() and p.suffix.lower() in AUDIO:
            a, t, s = basic_info(p)
            lib.setdefault(norm_title(t), []).append((p, a, s))
            all_lib.append((p, a, t, s))

    hits = []
    for p in inbox:
        a, t, s = basic_info(p)
        found = None
        # 1) same title + (same artist or length within 3 s)
        for lp, la, ls in lib.get(norm_title(t), []):
            same_artist = norm(a) == norm(la) and a
            close_len = s and ls and abs(s - ls) <= 3
            if same_artist or close_len:
                sure = "likely" if (same_artist and close_len) else "check"
                found = (p, lp, a, la, s, ls, sure)
                break
        # 2) title spelled differently (e.g. Arabic written in Latin letters two ways):
        #    same length within 2 s + same artist or a similar-looking title
        if not found and s:
            for lp, la, lt, ls in all_lib:
                if not ls or abs(s - ls) > 2:
                    continue
                similar = SequenceMatcher(None, norm_title(t), norm_title(lt)).ratio() >= 0.6
                if (a and norm(a) == norm(la)) or similar:
                    found = (p, lp, a, la, s, ls, "spelling")
                    break
        if found:
            hits.append(found)

    print(f"Inbox: {len(inbox)} song(s), {len(hits)} probably already in the library.\n")
    for p, lp, a, la, s, ls, sure in hits:
        print(f"  [{sure}] inbox:   {p.relative_to(INBOX)}  ({a or '?'}, {s // 60}:{s % 60:02d})")
        print(f"          library: {lp.relative_to(LIBRARY)}  ({la or '?'}, {ls // 60}:{ls % 60:02d})")
    if not hits:
        return
    print("\n[likely] = same title, artist and length · [check] = same title and either the "
          "artist or the length matches · [spelling] = title spelled differently but same "
          "length and same artist or a similar title — listen if unsure.")
    likely = [h for h in hits if h[6] == "likely"]
    answer = input(f"\nTrash the {len(likely)} [likely] inbox copies? Type yes · "
                   f"'all' for all {len(hits)} · anything else = nothing: ").strip()
    chosen = likely if answer == "yes" else hits if answer == "all" else []
    if not chosen:
        print("Nothing changed. You can also trash single ones with gio trash.")
        return
    for p, *_ in chosen:
        subprocess.run(["gio", "trash", str(p)], check=True)
        print(f"  trashed {p.relative_to(INBOX)}")
    print("\nDone. Tag the rest in Picard as usual.")


# ---------- sync ----------

def load_config():
    if not CONFIG.exists():
        sys.exit(f"Missing {CONFIG} - see the top of this script for the format.")
    cfg = {}
    for line in CONFIG.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            cfg[key.strip()] = value.strip()
    for key in ("HOMELAB_USER", "HOMELAB_HOSTS", "HOMELAB_MUSIC"):
        if not cfg.get(key):
            sys.exit(f"{key} is missing in {CONFIG}")
    hosts = [h.strip() for h in cfg["HOMELAB_HOSTS"].split(",") if h.strip()]
    return cfg["HOMELAB_USER"], hosts, cfg["HOMELAB_MUSIC"]


def pick_host(user, hosts):
    for host in hosts:
        ok = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=3", "-o", "BatchMode=yes", f"{user}@{host}", "true"],
            capture_output=True).returncode == 0
        if ok:
            return host
    sys.exit("Can't reach the homelab over SSH (tried home IP and Tailscale). "
             "Is Tailscale on / is your SSH key loaded?")


def show(title, lines):
    print(title)
    for line in lines[:SHOW_MAX]:
        print(f"  {line}")
    if len(lines) > SHOW_MAX:
        print(f"  ... and {len(lines) - SHOW_MAX} more")


def sync_step(allow_delete):
    user, hosts, music_dir = load_config()
    host = pick_host(user, hosts)
    base = ["rsync", "-avh", "--delete", f"{LIBRARY}/", f"{user}@{host}:{music_dir}"]
    dry = subprocess.run(base[:2] + ["-n"] + base[2:], capture_output=True, text=True)
    if dry.returncode != 0:
        print(dry.stderr)
        sys.exit("rsync dry run failed — nothing synced.")

    lines = [l for l in dry.stdout.splitlines() if l.strip()]
    deleting = [l[len("deleting "):] for l in lines if l.startswith("deleting ")]
    noise = ("sending incremental", "sent ", "total size", "deleting ")
    sending = [l for l in lines
               if not l.startswith(noise) and l != "./" and not l.endswith("/")]

    print(f"Sync target: {host}")
    if deleting:
        show(f"The homelab has {len(deleting)} item(s) the HP doesn't — the sync would DELETE:",
             deleting)
        if not allow_delete:
            print("\nStopped. If you meant these deletions (e.g. after nd-trash-1star.py), "
                  "run again with --allow-delete.")
            return
    if not sending and not deleting:
        print("Homelab is already up to date.")
        return
    if sending:
        show(f"Will send {len(sending)} file(s):", sending)

    if input("\nSync now? Type yes: ").strip() != "yes":
        print("Nothing synced.")
        return
    subprocess.run(base, check=True)
    print("\nSynced. Navidrome picks it up at its next scan.")


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description="Lyrics + sync after tagging in Picard.")
    ap.add_argument("--retry", action="store_true", help="re-ask LRCLIB for songs it missed before")
    ap.add_argument("--no-lyrics", action="store_true", help="skip the lyrics step")
    ap.add_argument("--allow-delete", action="store_true", help="let the sync delete on the homelab")
    ap.add_argument("--check-inbox", action="store_true",
                    help="before Picard: find inbox songs already in the library, offer to trash them")
    args = ap.parse_args()

    if args.check_inbox:
        inbox_check()
        return

    if not LIBRARY.is_dir() or not any(LIBRARY.iterdir()):
        sys.exit(f"{LIBRARY} is missing or empty — refusing to sync with --delete.")

    if INBOX.is_dir():
        waiting = [p for p in INBOX.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO]
        if waiting:
            print(f"Note: {len(waiting)} file(s) still in {INBOX} — not tagged yet, "
                  f"they won't be synced.\n")

    duplicate_check()
    if not args.no_lyrics:
        lyrics_step(args.retry)
    sync_step(args.allow_delete)


if __name__ == "__main__":
    main()
