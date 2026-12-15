"""Research path: a miss must fall through to the LLM, not dead-end."""
import asyncio
from types import SimpleNamespace

import pytest

import olive_hub


class FakeKnowledge:
    def __init__(self, answer):
        self.answer = answer
        self.queries = []

    async def lookup(self, query):
        self.queries.append(query)
        return self.answer


def _ctx(answer):
    return SimpleNamespace(knowledge=FakeKnowledge(answer))


def test_a_wikipedia_hit_is_spoken_in_two_sentences():
    ctx = _ctx("Paris is the capital of France. It has 2.1 million people. More text.")
    reply = asyncio.run(olive_hub.h_knowledge(
        "what is the capital of france", None, ctx))
    assert reply.text == ("Paris is the capital of France. "
                          "It has 2.1 million people.")
    assert reply.intent == "knowledge"


def test_a_miss_is_declined_so_the_llm_answers():
    ctx = _ctx(None)
    reply = asyncio.run(olive_hub.h_knowledge(
        "how do i reset my router", None, ctx))
    assert reply is None


def test_the_router_propagates_a_declined_turn():
    async def decline(_text, _match, _ctx):
        return None

    router = olive_hub.Router(SimpleNamespace())
    assert asyncio.run(router._run("knowledge", decline, "hello", None)) is None


def test_a_handler_error_still_answers():
    async def boom(_text, _match, _ctx):
        raise RuntimeError("backend down")

    router = olive_hub.Router(SimpleNamespace())
    reply = asyncio.run(router._run("knowledge", boom, "hello", None))
    assert reply is not None and reply.text


def test_lookup_prefers_the_instant_answer(monkeypatch):
    class FakeResp:
        status = 200

        def __init__(self, payload):
            self.payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def json(self, content_type=None):
            return self.payload

    class FakeHTTP:
        def __init__(self):
            self.urls = []

        def get(self, url, **kwargs):
            self.urls.append(url)
            if "duckduckgo" in url:
                return FakeResp({"AbstractText": "Paris is the capital."})
            return FakeResp({})

    http = FakeHTTP()
    knowledge = olive_hub.Knowledge(http)
    assert asyncio.run(knowledge.lookup("capital of france")) == "Paris is the capital."
    assert all("duckduckgo" in url for url in http.urls)
