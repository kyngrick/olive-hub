"""Music library and named playlists (2026-12-16).

Covers the three things asked for by voice:

* songs that actually play are kept in ``music_library/`` so they survive the
  7-day download cache;
* Giulia can create and name her own playlists;
* "add this song", "play my <name> playlist" and "what's in the library" work
  without the cloud model inventing anything.
"""
import asyncio
from types import SimpleNamespace

import pytest

import music_library
import olive_hub


@pytest.fixture()
def library(tmp_path, monkeypatch):
    """Point the module at a scratch directory for every test."""
    monkeypatch.setattr(music_library, "LIBRARY_DIR", str(tmp_path / "music_library"))
    monkeypatch.setattr(music_library, "INDEX_FILE", str(tmp_path / "music_index.json"))
    monkeypatch.setattr(music_library, "PLAYLISTS_FILE", str(tmp_path / "music_playlists.json"))
    monkeypatch.setattr(olive_hub, "_YT_LAST_TRACK",
                        {"videoId": "", "title": "", "artist": ""})
    return tmp_path


def _track(video_id="dQw4w9WgXcQ", title="Song", artist="Artist"):
    return {"videoId": video_id, "title": title, "artist": artist}


# ------------------------------------------------------------------ library
def test_safe_filename_survives_windows_and_http():
    name = music_library.safe_filename('AC/DC', 'Back: in "Black"?', "dQw4w9WgXcQ")
    assert name.endswith(".mp3")
    assert "/" not in name and "\\" not in name and ":" not in name and '"' not in name


def test_keep_copies_the_played_file_into_the_library(library):
    cache = library / "dQw4w9WgXcQ.mp3"
    cache.write_bytes(b"x" * 4096)
    path = music_library.keep("dQw4w9WgXcQ", "Song", "Artist", str(cache))
    assert path and path.endswith(".mp3")
    assert music_library.has("dQw4w9WgXcQ")
    assert music_library.path_for("dQw4w9WgXcQ") == path
    rows = music_library.tracks()
    assert rows[0]["title"] == "Song"
    assert rows[0]["artist"] == "Artist"


def test_keep_is_idempotent_and_rejects_tiny_files(library):
    cache = library / "dQw4w9WgXcQ.mp3"
    cache.write_bytes(b"x" * 4096)
    first = music_library.keep("dQw4w9WgXcQ", "Song", "Artist", str(cache))
    second = music_library.keep("dQw4w9WgXcQ", "Song", "Artist", str(cache))
    assert first == second
    tiny = library / "tiny.mp3"
    tiny.write_bytes(b"x")
    assert music_library.keep("tiny", "Bad", "Artist", str(tiny)) == ""


def test_library_search_and_limit(library):
    for vid, title in (("aaaaaaaaaaa", "Shape of You"), ("bbbbbbbbbbb", "Reggae Night")):
        cache = library / f"{vid}.mp3"
        cache.write_bytes(b"x" * 2048)
        music_library.keep(vid, title, "Artist", str(cache))
    assert [r["title"] for r in music_library.tracks("shape")] == ["Shape of You"]
    assert len(music_library.tracks(limit=1)) == 1


# ---------------------------------------------------------------- playlists
def test_create_list_add_remove_delete_playlist(library):
    ok, message = music_library.create("Giulia's favourites")
    assert ok and "Giulia's Favourites" in message
    assert music_library.exists("giulia's favourites playlist")
    assert music_library.names() == ["Giulia's Favourites"]

    ok, message = music_library.add("giulia's favourites", _track())
    assert ok and "1 track" in message
    assert music_library.get("Giulia's favourites")[0]["videoId"] == "dQw4w9WgXcQ"

    ok, message = music_library.add("giulia's favourites", _track())
    assert ok and "already" in message

    ok, message = music_library.remove("giulia's favourites", "song")
    assert ok and not music_library.get("giulia's favourites")

    ok, message = music_library.delete("giulia's favourites")
    assert ok and not music_library.exists("giulia's favourites")


def test_add_creates_a_missing_playlist_and_favourites_is_implicit(library):
    ok, _ = music_library.add("road trip", _track())
    assert ok and music_library.exists("road trip")
    assert music_library.ensure_favourites() == music_library.DEFAULT_FAVOURITES
    assert music_library.exists(music_library.DEFAULT_FAVOURITES)


def test_summary_reports_counts(library):
    music_library.add("road trip", _track())
    music_library.add("road trip", _track("eeeeeeeeeee", "Second", "Artist"))
    summary = music_library.summary()
    assert summary["road trip"]["count"] == 2


# ------------------------------------------------------- intent recognition
@pytest.mark.parametrize("phrase,intent,name", [
    ("create a playlist called Giulia's favourites", "playlist.create", "giulia's favourites"),
    ("make a playlist named sunday reggae", "playlist.create", "sunday reggae"),
    ("add this song to Giulia's favourites", "playlist.add", "giulia's favourites"),
    ("add it to my road trip playlist", "playlist.add", "road trip"),
    ("add this to my favourites", "playlist.add", "my favourites"),
    ("favourite this song", "music.favourite", None),
    ("play my road trip playlist", "playlist.play", "road trip"),
    ("what's in my road trip playlist", "playlist.show", "road trip"),
    ("what playlists do I have", "playlist.list", None),
    ("what songs have you downloaded", "library.list", None),
    ("play something from the library", "library.play", None),
    ("play shape of you from the library", "library.play", "shape of you"),
    ("remove song from road trip playlist", "playlist.remove", "road trip"),
    ("delete the road trip playlist", "playlist.delete", "road trip"),
])
def test_voice_phrases_reach_the_right_intent(phrase, intent, name):
    found, hit = olive_hub.match_command_intents(olive_hub.normalise(phrase), olive_hub.INTENTS)
    assert found is not None, phrase
    assert found.name == intent
    if name is not None:
        groups = hit.groupdict()
        assert (groups.get("name") or groups.get("query")) == name


def test_shopping_and_knowledge_questions_are_not_hijacked():
    for phrase in ("add milk to the shopping list", "what's in the fridge",
                   "remove milk from the shopping list",
                   "play music by buju banton", "play some jazz"):
        found, _ = olive_hub.match_command_intents(olive_hub.normalise(phrase), olive_hub.INTENTS)
        assert found is None or found.name not in {"playlist.add", "playlist.show",
                                                   "playlist.remove", "playlist.delete",
                                                   "library.play", "library.list"}


# ----------------------------------------------------------------- handlers
def _run(coro):
    return asyncio.run(coro)


def test_create_and_show_handlers(library):
    reply = _run(olive_hub.h_playlist_create("create a playlist called road trip",
                                             SimpleNamespace(groupdict=lambda: {"name": "road trip"}),
                                             None))
    assert "Created the playlist Road Trip" in reply.text
    reply = _run(olive_hub.h_playlist_list("what playlists do I have", None, None))
    assert "Road Trip (0 tracks)" in reply.text


def test_add_this_song_and_favourite_handler(library):
    olive_hub._YT_LAST_TRACK.update(_track())
    hit = SimpleNamespace(groupdict=lambda: {"song": "this", "name": "road trip"})
    reply = _run(olive_hub.h_playlist_add("add this song to road trip", hit, None))
    assert "Road Trip" in reply.text and "Song" in reply.text
    assert music_library.get("road trip")[0]["title"] == "Song"

    reply = _run(olive_hub.h_favourite_track("favourite this song", None, None))
    assert "Favourites" in reply.text
    assert music_library.get("Favourites")[0]["videoId"] == "dQw4w9WgXcQ"


def test_remove_and_delete_playlist_handlers(library):
    music_library.add("road trip", _track())
    hit = SimpleNamespace(groupdict=lambda: {"song": "song", "name": "road trip"})
    reply = _run(olive_hub.h_playlist_remove(
        "remove song from road trip playlist", hit, None))
    assert "Removed" in reply.text
    assert not music_library.get("road trip")

    hit = SimpleNamespace(groupdict=lambda: {"name": "road trip"})
    reply = _run(olive_hub.h_playlist_delete(
        "delete the road trip playlist", hit, None))
    assert "Deleted the playlist" in reply.text
    assert not music_library.exists("road trip")


def test_play_playlist_uses_the_library_rows(library, monkeypatch):
    music_library.add("road trip", _track())
    played = {}

    async def fake_play(ctx, rows, **kwargs):
        played["rows"] = rows
        return olive_hub.Reply("Playing Road Trip.", intent="playlist.play")

    monkeypatch.setattr(olive_hub, "_play_yt_tracks", fake_play)
    hit = SimpleNamespace(groupdict=lambda: {"name": "road trip"})
    reply = _run(olive_hub.h_playlist_play("play my road trip playlist", hit, None))
    assert reply.text == "Playing Road Trip."
    assert played["rows"][0]["videoId"] == "dQw4w9WgXcQ"


def test_library_handlers_report_and_play(library, monkeypatch):
    cache = library / "dQw4w9WgXcQ.mp3"
    cache.write_bytes(b"x" * 4096)
    music_library.keep("dQw4w9WgXcQ", "Song", "Artist", str(cache))

    reply = _run(olive_hub.h_library_list("what songs have you downloaded", None, None))
    assert "1 song in the library" in reply.text

    async def fake_play(ctx, rows, **kwargs):
        assert rows[0]["title"] == "Song"
        return olive_hub.Reply("Playing from your library.", intent="library.play")

    monkeypatch.setattr(olive_hub, "_play_yt_tracks", fake_play)
    hit = SimpleNamespace(groupdict=lambda: {"query": "songs"})
    reply = _run(olive_hub.h_library_play("play songs from the library", hit, None))
    assert "library" in reply.text.lower()
