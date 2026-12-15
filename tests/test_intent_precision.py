"""Intent precision and WhatsApp delivery regressions (2026-12-15).

The router used to let broad patterns fire inside ordinary sentences:
"tell me how do i say good morning" ran the morning routine, "she is taking
off" read as a light state, "giulia is not a new device" started a network
scan, and "play giulia. let's see..." searched the radio directory. The
WhatsApp path also claimed success without checking the bridge.
"""
import asyncio
from types import SimpleNamespace

import pytest

import olive_hub


def _match(text: str):
    """Mirror the router's matching exactly (filler + strict-start guard)."""
    clean = olive_hub.normalise(text)
    active = [item for item in (*olive_hub.CUSTOM_INTENTS, *olive_hub.INTENTS)
              if item.name not in olive_hub.DISABLED_INTENTS]
    intent, hit = olive_hub.match_command_intents(clean, active)
    return (intent.name if intent is not None and hit is not None else None)


@pytest.mark.parametrize("text,expected", [
    # The regressions seen in olive_hub.err on 2026-12-14/15.
    ("for real, tell me what i like", "facts.list"),
    ("tell me how do i say good morning in italian", "knowledge"),
    ("giulia says her skin is getting prettier when she is taking off", None),
    ("giulia is not a new device", None),
    # Real commands still route.
    ("what do i like", "facts.list"),
    ("good morning", "routine.goodmorning"),
    ("can you tell me what's my wife's name", "facts.recall"),
    ("is the kitchen light on", "ha.state"),
    ("rock scan", "network.rockscan"),
    ("hey olive, please rock scan", "network.rockscan"),
    ("what devices are on the network", "network.devices"),
    ("my sister is a nurse", "facts.remember"),
])
def test_intent_matching_is_precise(text, expected):
    assert _match(text) == expected


@pytest.mark.parametrize("tail,expected", [
    ("play giulia. let's see if you see it", None),
    ("play some music and then tell me a long story about the sea", None),
    ("play", None),
    ("play groove salad", "groove salad"),
    ("put on jazz", "jazz"),
])
def test_play_tail_rejects_sentences(tail, expected):
    assert olive_hub.play_tail(tail) == expected


def _ctx():
    return SimpleNamespace(http=object())


def _deliver(monkeypatch, status, send_result, target="Anna", body="Ciao"):
    calls = {}

    async def fake_status(_http):
        return status

    async def fake_send(_http, to, text):
        calls["to"], calls["text"] = to, text
        return send_result

    monkeypatch.setattr(olive_hub.whatsapp_bridge, "status", fake_status)
    monkeypatch.setattr(olive_hub.whatsapp_bridge, "send", fake_send)
    reply = asyncio.run(olive_hub._wa_deliver(_ctx(), target, body, "Anna"))
    return reply, calls


def test_whatsapp_reports_an_unreachable_bridge(monkeypatch):
    reply, calls = _deliver(monkeypatch, {"ok": False, "error": "connection refused"},
                            {"ok": True, "id": "x"})
    assert "couldn't reach" in reply.text
    assert "connection refused" in reply.text
    assert calls == {}          # nothing was attempted


def test_whatsapp_reports_a_stuck_browser_with_the_repair_script(monkeypatch):
    reply, calls = _deliver(monkeypatch, {"ok": True, "status": "error",
                                          "lastError": "browser already running"},
                            {"ok": True, "id": "x"})
    assert "fix-whatsapp-bridge.ps1" in reply.text
    assert calls == {}


def test_whatsapp_asks_for_the_qr_when_logged_out(monkeypatch):
    reply, _calls = _deliver(monkeypatch, {"ok": True, "status": "qr"},
                             {"ok": True, "id": "x"})
    assert "QR" in reply.text


def test_whatsapp_confirms_with_the_message_id(monkeypatch):
    reply, calls = _deliver(monkeypatch, {"ok": True, "status": "ready"},
                            {"ok": True, "id": "true_393331234567@c.us_ABC"})
    assert reply.text.startswith("Sent on WhatsApp to Anna")
    assert calls["text"] == "Ciao"


def test_whatsapp_says_queued_without_an_id(monkeypatch):
    reply, _calls = _deliver(monkeypatch, {"ok": True, "status": "ready"},
                             {"ok": True})
    assert reply.text.startswith("Queued on WhatsApp to Anna")


def test_whatsapp_surfaces_a_send_failure(monkeypatch):
    reply, calls = _deliver(monkeypatch, {"ok": True, "status": "ready"},
                            {"ok": False, "error": "not registered on WhatsApp"})
    assert "couldn't send" in reply.text
    assert calls["to"] == "Anna"


def test_whatsapp_normalises_a_bare_number(monkeypatch):
    _reply, calls = _deliver(monkeypatch, {"ok": True, "status": "ready"},
                             {"ok": True, "id": "x"},
                             target="+39 333 123 4567")
    assert calls["to"] == "393331234567@c.us"
