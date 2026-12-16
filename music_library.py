#!/usr/bin/env python3
"""Local music library and named playlists for Olive.

Two jobs:

* keep every track that actually plays: ``yt_cache`` is only a 7-day
  download cache, so a song that played once can vanish. ``keep()`` copies the
  finished MP3 into ``music_library/`` and records it in ``music_index.json``.
* named playlists in ``music_playlists.json`` ("Giulia's favourites",
  "Sunday reggae", ...), with add/remove/list/play support for the voice
  intents.

All state is local JSON written atomically. No network, no cloud.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Optional

log = logging.getLogger("olive-hub")
ROOT = os.path.dirname(os.path.abspath(__file__))
LIBRARY_DIR = os.environ.get("OLIVE_MUSIC_LIBRARY") or os.path.join(ROOT, "music_library")
INDEX_FILE = os.path.join(ROOT, "music_index.json")
PLAYLISTS_FILE = os.path.join(ROOT, "music_playlists.json")
DEFAULT_FAVOURITES = "Favourites"

_lock = threading.Lock()


# --------------------------------------------------------------------- io
def _load(path: str, fallback: dict[str, Any]) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else dict(fallback)
    except Exception:
        return dict(fallback)


def _save(path: str, data: dict[str, Any]) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".olive-music-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise


def _index() -> dict[str, Any]:
    data = _load(INDEX_FILE, {"version": 1, "tracks": {}})
    if not isinstance(data.get("tracks"), dict):
        data["tracks"] = {}
    return data


# ---------------------------------------------------------------- library
def safe_filename(artist: str, title: str, video_id: str = "") -> str:
    """Readable file name that survives Windows and the Echo's HTTP server."""
    stem = f"{artist or 'Unknown'} - {title or 'Untitled'}".strip(" -")
    stem = re.sub(r"[\u0000-\u001f<>:\"/\\|?*]+", "", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    if len(stem) > 90:
        stem = stem[:90].rstrip(" .")
    if not stem:
        stem = video_id or f"track-{int(time.time())}"
    return stem + ".mp3"


def keep(video_id: str, title: str, artist: str, cache_path: str) -> str:
    """Copy a finished download into the permanent library; return its path.

    Called after the track actually started playing, so "the songs that get
    played" are the ones kept.
    """
    vid = re.sub(r"[^A-Za-z0-9_-]", "", str(video_id or ""))
    if len(vid) != 11 or not cache_path or not os.path.isfile(cache_path):
        return ""
    if os.path.getsize(cache_path) < 1024:
        return ""
    with _lock:
        index = _index()
        entry = index["tracks"].get(vid)
        if entry:
            path = os.path.join(LIBRARY_DIR, str(entry.get("file") or ""))
            if os.path.isfile(path):
                return path
        os.makedirs(LIBRARY_DIR, exist_ok=True)
        name = safe_filename(artist, title, vid)
        target = os.path.join(LIBRARY_DIR, name)
        if os.path.exists(target):
            base, ext = os.path.splitext(name)
            target = os.path.join(LIBRARY_DIR, f"{base} [{vid}]{ext}")
        try:
            shutil.copy2(cache_path, target)
        except Exception as exc:
            log.warning("library copy failed for %s: %s", vid, exc)
            return ""
        index["tracks"][vid] = {
            "title": str(title or "Unknown"),
            "artist": str(artist or "Unknown"),
            "file": os.path.basename(target),
            "bytes": os.path.getsize(target),
            "added": time.time(),
        }
        index["updated_at"] = time.time()
        try:
            _save(INDEX_FILE, index)
        except Exception as exc:
            log.warning("library index save failed: %s", exc)
        log.info("music library: kept %s - %s (%d bytes)",
                 artist or "Unknown", title or "Unknown", os.path.getsize(target))
        return target


def has(video_id: str) -> bool:
    return str(video_id or "") in _index()["tracks"]


def path_for(video_id: str) -> str:
    entry = _index()["tracks"].get(str(video_id or ""))
    if not entry:
        return ""
    path = os.path.join(LIBRARY_DIR, str(entry.get("file") or ""))
    return path if os.path.isfile(path) else ""


def tracks(query: str = "", limit: int = 0) -> list[dict[str, Any]]:
    """Library tracks, newest first, optionally filtered by a spoken query."""
    rows = []
    for vid, entry in _index()["tracks"].items():
        rows.append({
            "videoId": vid,
            "title": str(entry.get("title") or "Unknown"),
            "artist": str(entry.get("artist") or "Unknown"),
            "file": str(entry.get("file") or ""),
            "bytes": int(entry.get("bytes") or 0),
            "added": float(entry.get("added") or 0),
        })
    rows.sort(key=lambda row: -row["added"])
    needle = re.sub(r"\s+", " ", str(query or "").strip().lower())
    if needle:
        words = [w for w in re.findall(r"[a-z0-9]+", needle) if len(w) > 2]
        rows = [row for row in rows
                if not words or all(
                    w in (row["title"] + " " + row["artist"]).lower() for w in words)]
    return rows[:limit] if limit else rows


def total_bytes() -> int:
    return sum(row["bytes"] for row in tracks())


# --------------------------------------------------------------- playlists
def _playlists() -> dict[str, Any]:
    data = _load(PLAYLISTS_FILE, {"version": 1, "playlists": {}})
    if not isinstance(data.get("playlists"), dict):
        data["playlists"] = {}
    return data


def clean_name(name: str) -> str:
    """Spoken playlist name -> lookup key ("my Giulia's playlist" -> ...)."""
    text = re.sub(r"\s+", " ", str(name or "").strip().strip(" .!?\"'"))
    text = re.sub(r"^(?:the|my|our)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+playlist$", "", text, flags=re.IGNORECASE)
    return text.strip().lower()


def pretty_name(key: str) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in str(key or "").split())


def create(name: str) -> tuple[bool, str]:
    key = clean_name(name)
    if not key:
        return False, "What should I call the playlist?"
    with _lock:
        data = _playlists()
        if key in data["playlists"]:
            return False, f"The playlist {pretty_name(key)} already exists."
        data["playlists"][key] = {"name": pretty_name(key), "created": time.time(),
                                  "tracks": []}
        data["updated_at"] = time.time()
        _save(PLAYLISTS_FILE, data)
    return True, (f"Created the playlist {pretty_name(key)}. "
                  "Say: add this song to it.")


def exists(name: str) -> bool:
    return clean_name(name) in _playlists()["playlists"]


def names() -> list[str]:
    return [str(entry.get("name") or pretty_name(key))
            for key, entry in _playlists()["playlists"].items()]


def get(name: str) -> list[dict[str, Any]]:
    entry = _playlists()["playlists"].get(clean_name(name)) or {}
    return [dict(t) for t in (entry.get("tracks") or []) if t.get("videoId")]


def add(name: str, track: dict[str, Any]) -> tuple[bool, str]:
    video_id = str(track.get("videoId") or "")
    if not video_id:
        return False, "I don't have a track to add."
    key = clean_name(name)
    with _lock:
        data = _playlists()
        entry = data["playlists"].get(key)
        created = False
        if entry is None:
            entry = {"name": pretty_name(key), "created": time.time(), "tracks": []}
            data["playlists"][key] = entry
            created = True
        rows = entry.setdefault("tracks", [])
        if any(str(t.get("videoId")) == video_id for t in rows):
            return True, (f"{track.get('artist', '')} - {track.get('title', '')}"
                          f" is already in {entry['name']}.")
        rows.append({
            "videoId": video_id,
            "title": str(track.get("title") or "Unknown"),
            "artist": str(track.get("artist") or "Unknown"),
            "added": time.time(),
        })
        data["updated_at"] = time.time()
        _save(PLAYLISTS_FILE, data)
    label = f"{track.get('artist', '')} - {track.get('title', '')}".strip(" -")
    prefix = "Created" if created else "Added to"
    return True, (f"{prefix} {entry['name']}: {label}. "
                  f"{len(rows)} track{'s' if len(rows) != 1 else ''}.")


def remove(name: str, query: str) -> tuple[bool, str]:
    key = clean_name(name)
    with _lock:
        data = _playlists()
        entry = data["playlists"].get(key)
        if entry is None:
            return False, f"I don't have a playlist called {pretty_name(key)}."
        needle = str(query or "").strip().lower()
        kept, removed = [], None
        for track in entry.get("tracks") or []:
            label = f"{track.get('artist', '')} {track.get('title', '')}".lower()
            if removed is None and needle and needle in label:
                removed = track
                continue
            kept.append(track)
        if removed is None:
            return False, f"I couldn't find {query} in {entry['name']}."
        entry["tracks"] = kept
        data["updated_at"] = time.time()
        _save(PLAYLISTS_FILE, data)
    return True, (f"Removed {removed.get('artist', '')} - "
                  f"{removed.get('title', '')} from {entry['name']}.")


def delete(name: str) -> tuple[bool, str]:
    key = clean_name(name)
    with _lock:
        data = _playlists()
        entry = data["playlists"].pop(key, None)
        if entry is None:
            return False, f"I don't have a playlist called {pretty_name(key)}."
        data["updated_at"] = time.time()
        _save(PLAYLISTS_FILE, data)
    return True, f"Deleted the playlist {entry.get('name') or pretty_name(key)}."


def ensure_favourites() -> str:
    """The implicit playlist behind "favourite this song"."""
    if not exists(DEFAULT_FAVOURITES):
        create(DEFAULT_FAVOURITES)
    return DEFAULT_FAVOURITES


def summary() -> dict[str, Any]:
    data = _playlists()
    return {
        key: {
            "name": entry.get("name") or pretty_name(key),
            "count": len(entry.get("tracks") or []),
        }
        for key, entry in data["playlists"].items()
    }
