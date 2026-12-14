"""Tests for the camera page: URL resolution, routes and intent wiring.

Run: .venv\\Scripts\\python.exe -m pytest tests/test_camera_page.py -q
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import camera as camera_mod  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from aiohttp import web  # noqa: E402


class FakeSettings:
    hub_port = 8765
    camera_stream_url = ""
    camera_name = "camera"
    camera_device_id = ""


class FakeTuya:
    enabled = True

    def __init__(self, name="Front Camera"):
        self.name = name

    async def resolve(self, phrase):
        return {"id": "devaaabbbcccdddeee", "name": self.name}

    async def devices(self):
        return [{"id": "devaaabbbcccdddeee", "name": self.name}]

    def _client(self):
        return self

    def cloudrequest(self, url, action=None, post=None, query=None):
        return {"success": True, "result": {"url": "https://example.invalid/live.m3u8",
                                            "type": "hls"}}


class BadTuya(FakeTuya):
    def cloudrequest(self, url, action=None, post=None, query=None):
        return {"success": False, "code": 1106, "msg": "permission denied"}


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_static_url_wins():
    s = FakeSettings()
    s.camera_stream_url = "https://example.invalid/fixed.m3u8"
    page = camera_mod.Camera(s, FakeTuya())
    assert run(page.stream_url()) == "https://example.invalid/fixed.m3u8"


def test_tuya_allocate_is_cached(monkeypatch):
    calls = []

    class Counting(FakeTuya):
        def cloudrequest(self, url, action=None, post=None, query=None):
            calls.append(url)
            return super().cloudrequest(url, action, post, query)

    page = camera_mod.Camera(FakeSettings(), Counting())
    first = run(page.stream_url())
    second = run(page.stream_url())
    assert first == second == "https://example.invalid/live.m3u8"
    assert len(calls) == 1, "the allocated URL should be reused for a few minutes"
    assert calls[0].endswith("/stream/actions/allocate")


def test_no_device_raises_readable_error():
    class Empty(FakeTuya):
        async def resolve(self, phrase):
            return None

        async def devices(self):
            return []

    page = camera_mod.Camera(FakeSettings(), Empty())
    try:
        run(page.stream_url())
    except camera_mod.CameraUnavailable as exc:
        assert "No Tuya device matched" in str(exc)
    else:
        raise AssertionError("expected CameraUnavailable")


def test_tuya_refusal_surfaces_message():
    page = camera_mod.Camera(FakeSettings(), BadTuya())
    try:
        run(page.stream_url())
    except camera_mod.CameraUnavailable as exc:
        assert "permission denied" in str(exc)
    else:
        raise AssertionError("expected CameraUnavailable")


def test_page_and_routes():
    async def scenario():
        page = camera_mod.Camera(FakeSettings(), FakeTuya())
        app = web.Application()
        page.register(app)
        async with TestClient(TestServer(app)) as client:
            html = await (await client.get("/camera")).text()
            data = await (await client.get("/camera/stream")).json()
            js = await client.get("/camera/hls.js")
            return html, data, js.status, len(await js.read())

    html, data, status, size = run(scenario())
    assert "hls.js" in html and "<video" in html
    assert data["url"].endswith(".m3u8") and data["type"] == "hls"
    assert status == 200 and size > 100_000


def test_hls_js_is_vendored():
    assert camera_mod.HLS_JS.endswith("hls.min.js")
    body = Path(camera_mod.HLS_JS).read_bytes()
    assert len(body) > 100_000


def test_intents_match_and_do_not_shadow_tv_power():
    import olive_hub

    intents = {i.name: i for i in olive_hub.INTENTS}
    show = intents["camera.show"].patterns
    hide = intents["camera.hide"].patterns

    def hit(patterns, text):
        return any(p.search(text) for p in patterns)

    assert hit(show, "show the camera on the tv")
    assert hit(show, "put the camera on the tv")
    assert hit(show, "mostra la telecamera sulla tv")
    assert hit(hide, "close the camera on the tv")

    assert not hit(show, "turn the tv on")
    assert not hit(show, "play radio italia on the tv")
    # camera intents must be declared before tv.stop so "close the camera on
    # the tv" is not swallowed by the generic stop handler.
    names = [i.name for i in olive_hub.INTENTS]
    assert names.index("camera.show") < names.index("tv.stop")
    assert names.index("camera.hide") < names.index("tv.stop")
