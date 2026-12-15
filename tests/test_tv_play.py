"""TV music routing: a station is cast, a song opens in the TV's YouTube."""
import asyncio
from types import SimpleNamespace

import olive_hub


class FakeTV:
    def __init__(self):
        self.calls = []

    async def cast_audio(self, url, title=""):
        self.calls.append(("cast", url, title))
        return SimpleNamespace(ok=True, message=f"Casting {title}")

    async def ensure_awake(self):
        return SimpleNamespace(ok=True)

    async def adb_view_url(self, url, package=""):
        self.calls.append(("view", url, package))
        return SimpleNamespace(ok=True, message="opened")


class FakeRadio:
    def __init__(self, station=None):
        self.station = station

    async def best(self, query):
        return self.station


def _ctx(radio):
    return SimpleNamespace(tv=FakeTV(), radio=radio, http=object())


def test_a_named_station_is_cast_to_the_tv():
    ctx = _ctx(FakeRadio({"url": "https://stream.example/jazz", "name": "Jazz FM"}))
    reply = asyncio.run(olive_hub.h_tv_play("play jazz on the tv", None, ctx))
    assert ctx.tv.calls == [("cast", "https://stream.example/jazz", "Jazz FM")]
    assert "Casting Jazz FM" in reply.text


def test_a_song_opens_youtube_on_the_tv(monkeypatch):
    async def fake_resolve(_http, query):
        assert "bohemian rhapsody" in query
        return "https://www.youtube.com/watch?v=abc12345678", True

    monkeypatch.setattr(olive_hub, "resolve_youtube_url", fake_resolve)
    ctx = _ctx(FakeRadio(None))
    reply = asyncio.run(olive_hub.h_tv_play(
        "play bohemian rhapsody on the tv", None, ctx))
    assert ctx.tv.calls == [(
        "view", "https://www.youtube.com/watch?v=abc12345678",
        "com.google.android.youtube.tv",
    )]
    assert reply.text == "Playing bohemian rhapsody on the TV from YouTube."


def test_an_unresolvable_video_still_answers(monkeypatch):
    async def fake_resolve(_http, query):
        raise TimeoutError("slow")

    monkeypatch.setattr(olive_hub, "resolve_youtube_url", fake_resolve)
    ctx = _ctx(FakeRadio(None))
    reply = asyncio.run(olive_hub.h_tv_play("play nothing at all on the tv", None, ctx))
    assert "couldn't find anything" in reply.text
    assert ctx.tv.calls == []
