"""Reliability fixes taken from the live log of 2026-12-15/16.

The log showed four different faults:

* the cloud model answered "I've sent that message to Giulia." without any
  WhatsApp call at all;
* a pending WhatsApp body accepted an unrelated sentence as the message;
* a YouTube Music request took 20 s to answer, so the speaker had stopped
  listening by the time Olive replied;
* the WhatsApp watchdog relaunched the bridge every 135 s all night while a
  locked Chromium profile made every attempt useless.
"""
import asyncio
import time
from types import SimpleNamespace

import olive_hub


# -- the LLM must never claim an action it did not take --------------------

def test_a_claimed_whatsapp_send_is_replaced():
    reply = olive_hub.honest_action_reply("I've sent that message to Giulia.")
    assert reply
    assert "haven't sent" in reply
    assert "whatsapp" in reply.lower()


def test_a_claimed_device_change_is_replaced():
    reply = olive_hub.honest_action_reply("I've turned on the kitchen light.")
    assert reply
    assert "haven't changed" in reply


def test_an_honest_answer_is_left_alone():
    assert olive_hub.honest_action_reply(
        "I can't send messages on my own.") is None
    assert olive_hub.honest_action_reply(
        "Paris is the capital of France.") is None


def test_the_prompt_forbids_claimed_actions():
    assert "Never claim you sent a message" in olive_hub.ACTION_RULES


# -- WhatsApp: construct, confirm, then deliver -----------------------------

def _ctx():
    return SimpleNamespace(
        http=object(),
        settings=SimpleNamespace(pending_ttl=60.0),
        pending=None,
        iot=SimpleNamespace(enabled=False, ready=[]),
    )


def _route_ctx(pending=None):
    """Just enough Context for Router.route (no intent matches "no"/"yes")."""
    return SimpleNamespace(
        http=object(),
        settings=SimpleNamespace(pending_ttl=60.0, memory_enabled=False),
        pending=pending,
        iot=SimpleNamespace(enabled=False, ready=[]),
        ha=SimpleNamespace(enabled=False),
        tuya=SimpleNamespace(enabled=False),
        trace_id="",
        conversation=SimpleNamespace(clear=lambda: None, drain=lambda: [],
                                     history=lambda: []),
        close_follow_up=lambda: None,
    )


def _confirmation():
    return {"kind": "whatsapp.confirm", "target": "39333@c.us", "body": "ciao",
            "display": "Giulia", "expires": time.monotonic() + 60}


def _bridge(monkeypatch, contacts=None, send_result=None):
    sent = []

    async def fake_status(_http):
        return {"ok": True, "status": "ready"}

    async def fake_contacts(_http, _query=""):
        return {"ok": True, "contacts": contacts or []}

    async def fake_send(_http, to, text):
        sent.append((to, text))
        return send_result or {"ok": True, "id": "true_393331234567@c.us_ABC"}

    monkeypatch.setattr(olive_hub.whatsapp_bridge, "status", fake_status)
    monkeypatch.setattr(olive_hub.whatsapp_bridge, "contacts", fake_contacts)
    monkeypatch.setattr(olive_hub.whatsapp_bridge, "send", fake_send)
    return sent


def test_a_message_is_quoted_back_before_it_is_sent(monkeypatch):
    sent = _bridge(monkeypatch, contacts=[{"id": "39333@c.us", "name": "Giulia"}])
    ctx = _ctx()
    reply = asyncio.run(olive_hub.h_whatsapp_send(
        "send a whatsapp to giulia saying ciao", None, ctx))
    assert reply.text == 'Send "ciao" to Giulia on WhatsApp?'
    assert ctx.pending["kind"] == "whatsapp.confirm"
    assert ctx.pending["target"] == "39333@c.us"
    assert sent == []


def test_yes_delivers_and_confirms_the_message_id(monkeypatch):
    sent = _bridge(monkeypatch)
    ctx = _ctx()
    router = olive_hub.Router(ctx)
    pending = {"kind": "whatsapp.confirm", "target": "39333@c.us", "body": "ciao",
               "display": "Giulia", "expires": time.monotonic() + 60}
    reply = asyncio.run(router._resolve_pending("yes", pending))
    assert reply.text.startswith("Sent on WhatsApp to Giulia")
    assert sent == [("39333@c.us", "ciao")]


def test_no_cancels_without_sending(monkeypatch):
    sent = _bridge(monkeypatch)
    ctx = _ctx()
    router = olive_hub.Router(ctx)
    pending = {"kind": "whatsapp.confirm", "target": "39333@c.us", "body": "ciao",
               "display": "Giulia", "expires": time.monotonic() + 60}
    reply = asyncio.run(router._resolve_pending("no", pending))
    assert "won't send" in reply.text
    assert sent == []


def test_an_ambiguous_answer_never_sends(monkeypatch):
    sent = _bridge(monkeypatch)
    ctx = _ctx()
    router = olive_hub.Router(ctx)
    pending = {"kind": "whatsapp.confirm", "target": "39333@c.us", "body": "ciao",
               "display": "Giulia", "expires": time.monotonic() + 60}
    reply = asyncio.run(router._resolve_pending("what time is it", pending))
    assert "cancelled" in reply.text
    assert sent == []


def test_an_unrelated_sentence_is_not_sent_to_the_contact(monkeypatch):
    """The 21:27 turn: "How are you feeling, baby?" must not reach Giulia."""
    sent = _bridge(monkeypatch, contacts=[{"id": "39333@c.us", "name": "Giulia"}])
    ctx = _ctx()
    router = olive_hub.Router(ctx)
    pending = {"kind": "whatsapp.body", "contact": "Giulia",
               "expires": time.monotonic() + 60}
    reply = asyncio.run(router._resolve_pending(
        "how are you feeling, baby? are you feeling better?", pending))
    assert reply.text.startswith('Send "how are you feeling, baby?')
    assert ctx.pending["kind"] == "whatsapp.confirm"
    assert sent == []


def test_a_locked_bridge_is_reported_not_guessed(monkeypatch):
    async def fake_status(_http):
        return {"ok": True, "status": "starting",
                "lastError": "The browser is already running for session9"}

    async def fake_send(*_args, **_kwargs):
        raise AssertionError("nothing may be sent while the bridge is stuck")

    async def fake_contacts(*_args, **_kwargs):
        return {"ok": True, "contacts": [{"id": "39333@c.us", "name": "Giulia"}]}

    monkeypatch.setattr(olive_hub.whatsapp_bridge, "status", fake_status)
    monkeypatch.setattr(olive_hub.whatsapp_bridge, "send", fake_send)
    monkeypatch.setattr(olive_hub.whatsapp_bridge, "contacts", fake_contacts)
    ctx = _ctx()
    router = olive_hub.Router(ctx)
    pending = {"kind": "whatsapp.confirm", "target": "39333@c.us", "body": "ciao",
               "display": "Giulia", "expires": time.monotonic() + 60}
    reply = asyncio.run(router._resolve_pending("yes", pending))
    assert "fix-whatsapp-bridge.ps1" in reply.text


# -- a bare "no" must answer the question, not close the conversation ------

def test_no_answers_the_pending_confirmation_instead_of_closing(monkeypatch):
    """The live 2026-12-16 bug: "no" replied "Okay." and kept the message."""
    sent = _bridge(monkeypatch)
    ctx = _route_ctx(_confirmation())
    router = olive_hub.Router(ctx)
    reply = asyncio.run(router.route("no"))
    assert reply is not None
    assert "won't send" in reply.text
    assert reply.intent == "whatsapp.send"
    assert ctx.pending is None
    assert sent == []


def test_yes_sends_through_route(monkeypatch):
    sent = _bridge(monkeypatch)
    ctx = _route_ctx(_confirmation())
    router = olive_hub.Router(ctx)
    reply = asyncio.run(router.route("yes"))
    assert reply.text.startswith("Sent on WhatsApp to Giulia")
    assert ctx.pending is None
    assert sent == [("39333@c.us", "ciao")]


def test_a_plain_no_still_closes_when_nothing_is_pending():
    ctx = _route_ctx(None)
    router = olive_hub.Router(ctx)
    reply = asyncio.run(router.route("no"))
    assert reply.intent == "close"
    assert reply.text == "Okay."


def test_closing_the_thread_drops_a_stale_question():
    ctx = _route_ctx({"kind": "timer", "expires": time.monotonic() + 60})
    router = olive_hub.Router(ctx)
    reply = asyncio.run(router.route("no thanks"))
    assert reply.intent == "close"
    assert ctx.pending is None


def test_an_expired_confirmation_cannot_be_answered(monkeypatch):
    sent = _bridge(monkeypatch)
    stale = _confirmation()
    stale["expires"] = time.monotonic() - 1
    ctx = _route_ctx(stale)
    router = olive_hub.Router(ctx)
    reply = asyncio.run(router.route("yes"))
    assert reply is None          # no live question: the LLM gets the turn
    assert ctx.pending is None    # and the stale question is gone
    assert sent == []


def test_a_bare_no_does_not_send_anything_with_the_bridge_locked(monkeypatch):
    sent = _bridge(monkeypatch)
    ctx = _route_ctx(_confirmation())
    router = olive_hub.Router(ctx)
    assert asyncio.run(router.route("nope")).intent == "whatsapp.send"
    assert sent == []


# -- memory: "remember that ..." must be answerable later -------------------

def _memory(tmp_path):
    import memory as memory_module
    return memory_module.PermanentMemory(
        path=str(tmp_path / "olive_memory.json"),
        legacy_path=str(tmp_path / "no_legacy.json"))


def test_remembering_a_fact_uses_the_fact_intent():
    intent, _hit = olive_hub.match_command_intents(
        olive_hub.normalise("remember that my favourite colour is blue"),
        olive_hub.INTENTS)
    assert intent is not None and intent.name == "facts.remember"


def test_remembering_the_milk_is_still_a_note():
    intent, _hit = olive_hub.match_command_intents(
        olive_hub.normalise("note that the milk is finished"),
        olive_hub.INTENTS)
    assert intent is not None and intent.name == "note.add"


def test_a_remembered_my_fact_can_be_asked_back(tmp_path):
    mem = _memory(tmp_path)
    ctx = SimpleNamespace(memory=mem,
                          facts=SimpleNamespace(recall=lambda _q: None))
    asyncio.run(olive_hub.h_personal_fact(
        "remember that my favourite colour is blue", None, ctx))
    reply = asyncio.run(olive_hub.h_personal_fact(
        "what is my favourite colour", None, ctx))
    assert "blue" in reply.text
    assert reply.intent == "facts.recall"


def test_a_note_answers_a_recall_with_other_spelling(tmp_path):
    mem = _memory(tmp_path)
    mem.add_note("my favorite color is green")
    assert mem.recall("favourite colour") == "my favorite color is green"


def test_recall_still_finds_plain_facts(tmp_path):
    mem = _memory(tmp_path)
    mem.remember("birthday", "29 October")
    assert mem.recall("birthday") == "29 October"


# -- noisy "facts" must never be stored ------------------------------------

def test_a_pronoun_is_not_a_fact(tmp_path):
    mem = _memory(tmp_path)
    assert mem.remember("likes you", "you") is False
    assert mem.snapshot()["facts"] == {}


def test_a_garbled_sentence_is_not_a_fact(tmp_path):
    mem = _memory(tmp_path)
    assert mem.remember("likes that sense message to julia",
                        "that sense message to julia") is False


def test_a_question_is_not_a_fact(tmp_path):
    mem = _memory(tmp_path)
    assert mem.remember("likes her in italian?", "her in italian?") is False


def test_a_real_fact_with_digits_is_kept(tmp_path):
    mem = _memory(tmp_path)
    assert mem.remember("speaker", "LibreEcho OS 0.14.5 at 192.168.1.228") is True


def test_a_long_asr_hallucination_is_not_a_note(tmp_path):
    import memory as memory_module
    junk = ("all of those monetisation strategies we talked about at the "
            "start of the video. We am in Troy")
    assert memory_module._note_ok(junk) is False
    assert memory_module._note_ok("that I love Giulia") is True


def test_noisy_stored_facts_are_ignored_on_load(tmp_path):
    import json
    path = tmp_path / "olive_memory.json"
    path.write_text(json.dumps({
        "version": 1,
        "facts": {
            "likes you": {"value": "you"},
            "birthday": {"value": "october 29"},
        },
        "notes": [],
        "topics": [],
    }), encoding="utf-8")
    import memory as memory_module
    mem = memory_module.PermanentMemory(
        path=str(path), legacy_path=str(tmp_path / "none.json"))
    assert "birthday" in mem.facts
    assert "likes you" not in mem.facts


# -- answers that used to be silent or unhelpful ---------------------------

def test_an_unknown_device_lists_the_names_that_work():
    ctx = SimpleNamespace(iot=SimpleNamespace(
        enabled=True, ready=[{"name": "kitchen light"}]))
    hint = olive_hub.known_devices_hint(ctx)
    assert "kitchen light" in hint


def test_no_devices_says_so_without_json_instructions():
    ctx = SimpleNamespace(iot=SimpleNamespace(enabled=False, ready=[]))
    hint = olive_hub.known_devices_hint(ctx)
    assert "iot_keys.json" in hint
    assert "No local devices" in hint


def test_a_slow_download_is_acknowledged_before_it_finishes(monkeypatch):
    async def slow_worker(_ctx, _rows, *, autoplay=True):
        await asyncio.sleep(0.25)
        return olive_hub.Reply("Playing Test - Song from your YouTube Music account "
                               "on the speaker.")

    monkeypatch.setattr(olive_hub, "_yt_play_worker", slow_worker)
    monkeypatch.setattr(olive_hub, "YT_FAST_ACK", 0.02)

    async def run():
        ctx = SimpleNamespace(speech=SimpleNamespace(), http=None)
        started = time.monotonic()
        reply = await olive_hub._play_yt_tracks(
            ctx, [{"videoId": "abc", "artist": "Test", "title": "Song"}])
        elapsed = time.monotonic() - started
        await asyncio.sleep(0.35)  # let the background task finish
        return reply, elapsed

    reply, elapsed = asyncio.run(run())
    assert elapsed < 0.2
    assert reply is not None
    assert "Test - Song" in reply.text
