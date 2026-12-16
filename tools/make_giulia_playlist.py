#!/usr/bin/env python3
"""Create Giulia's named favourites playlist once, without starting the hub.

Usage (from the olive_assist_v2 folder):

    .venv\\Scripts\\python.exe tools\\make_giulia_playlist.py
    .venv\\Scripts\\python.exe tools\\make_giulia_playlist.py "Road trip"
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import music_library  # noqa: E402

DEFAULT = "Giulia's favourites"

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    print(music_library.create(name)[1])
    print("Playlists now: " + ", ".join(music_library.names()))
