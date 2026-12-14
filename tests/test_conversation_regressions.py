"""Regressions for conversation-pipeline faults found on 2026-12-14.

These cover the undefined-name crash in the music-duck restore, TV discovery
when the LAN filters mDNS, and media-outro transcripts Whisper invents.
"""
import inspect
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

import olive_hub
import tv


def test_restore_music_uses_the_context_speech_client():
    """The crash was NameError: name 'speech' is not defined.

    restore_music() is nested in chat(), where only ctx.speech exists.
    """
    source = Path(inspect.getsourcefile(olive_hub)).read_text(encoding="utf-8")
    assert "await speech.restore_duck(ctx.listening_duck)" not in source
    assert "await ctx.speech.restore_duck(ctx.listening_duck)" in source


def test_tv_known_hosts_accepts_ipv4_list():
    settings = SimpleNamespace(tv_cast_host="192.0.2.10, 198.51.100.7 203.0.113.99")
    control = tv.TvControl(settings)
    assert control._known_hosts() == ["192.0.2.10", "198.51.100.7", "203.0.113.99"]


def test_tv_known_hosts_ignores_names_and_duplicates():
    settings = SimpleNamespace(tv_cast_host="bedroom-tv, 192.0.2.10, 192.0.2.10")
    control = tv.TvControl(settings)
    assert control._known_hosts() == ["192.0.2.10"]


def test_tv_known_hosts_empty_when_not_configured():
    assert tv.TvControl(SimpleNamespace(tv_cast_host=""))._known_hosts() == []


@pytest.mark.parametrize("text", [
    "Please Like,lavut Hasan Title Castlera, thanks for watching!",
    "Thanks for watching!",
    "please like and subscribe",
    "See you next time",
    "amara.org",
])
def test_media_outro_transcripts_are_ignored(text):
    assert olive_hub.is_noise_transcript(text)


@pytest.mark.parametrize("text", [
    "turn the TV on",
    "what time is it",
    "thank you",
    "play some nice music",
    "stop",
])
def test_real_commands_are_not_mistaken_for_noise(text):
    assert not olive_hub.is_noise_transcript(text)


def test_echo_of_the_last_reply_is_detected():
    assert olive_hub.looks_like_echo("It's 13:00.", "It's 13:00.")
    assert not olive_hub.looks_like_echo("stop the music", "It's 13:00.")


def test_wakefulness_reads_the_android_power_state(monkeypatch):
    control = tv.TvControl(SimpleNamespace())

    async def fake_adb(*args, host="", timeout=0.0):
        return 0, "  mWakefulness=Asleep\n  mScreenOn=false"

    monkeypatch.setattr(control, "_adb", fake_adb)
    assert asyncio.run(control._wakefulness("192.0.2.10")) == "asleep"


def test_wait_awake_rejects_adb_connected_but_asleep(monkeypatch):
    """ADB answers while the panel sleeps; that must not count as awake.

    The old code returned True as soon as ``adb get-state`` said "device",
    so ``tv.on`` claimed success while the screen stayed off.
    """
    control = tv.TvControl(SimpleNamespace())

    async def fake_host():
        return "192.0.2.10"

    async def fake_port(host, port=5555, timeout=0.6):
        return True

    async def fake_connect(host=""):
        return True, ""

    async def fake_wakefulness(host):
        return "asleep"

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(control, "_adb_host_for_cast", fake_host)
    monkeypatch.setattr(control, "_port_open", fake_port)
    monkeypatch.setattr(control, "_adb_connect", fake_connect)
    monkeypatch.setattr(control, "_wakefulness", fake_wakefulness)
    monkeypatch.setattr(tv.asyncio, "sleep", no_sleep)

    assert asyncio.run(control._wait_awake(0.05)) is False


def test_wait_awake_accepts_a_real_awake_state(monkeypatch):
    control = tv.TvControl(SimpleNamespace())

    async def fake_host():
        return "192.0.2.10"

    async def fake_port(host, port=5555, timeout=0.6):
        return True

    async def fake_connect(host=""):
        return True, ""

    async def fake_wakefulness(host):
        return "awake"

    monkeypatch.setattr(control, "_adb_host_for_cast", fake_host)
    monkeypatch.setattr(control, "_port_open", fake_port)
    monkeypatch.setattr(control, "_adb_connect", fake_connect)
    monkeypatch.setattr(control, "_wakefulness", fake_wakefulness)

    assert asyncio.run(control._wait_awake(0.05)) is True
