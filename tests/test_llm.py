"""The model chain, against a fake provider."""
import asyncio
import json

import httpx2
import pytest

from app import llm

TALK = {"content": "What cuisine would you like?"}
ACT = {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "search_restaurants", "arguments": "{}"}}]}


@pytest.fixture
def ask(monkeypatch):
    """ask({model: status or delta}, must_act) -> (texts, reply, models tried)"""
    def run(answers, must_act=False):
        tried = []

        def provider(request):
            model = json.loads(request.content)["model"]
            tried.append(model)
            if isinstance(answers[model], int):
                return httpx2.Response(answers[model], text="no")
            chunk = json.dumps({"choices": [{"delta": answers[model]}]})
            return httpx2.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")
        real = httpx2.AsyncClient
        monkeypatch.setattr(llm.httpx2, "AsyncClient", lambda **_: real(transport=httpx2.MockTransport(provider)))
        monkeypatch.setattr(llm, "_resting", {})
        monkeypatch.setenv("GROQ_API_KEY", "test")
        monkeypatch.setenv("LLM_MODELS", ",".join(f"groq:{m}" for m in answers))

        async def collect():
            return [piece async for piece in llm.stream([], [{"type": "function"}], must_act)]
        pieces = asyncio.run(collect())
        return pieces[:-1], pieces[-1], tried
    return run


@pytest.mark.parametrize("status", [429, 500, 400])
def test_the_next_model_takes_over(ask, status):
    texts, reply, tried = ask({"a": status, "b": TALK})
    assert texts == [TALK["content"]] and reply.model == "b" and tried == ["a", "b"]


def test_a_model_that_talks_when_it_must_act_is_skipped(ask):
    texts, reply, _ = ask({"a": TALK, "b": ACT}, must_act=True)
    assert texts == [] and reply.model == "b" and reply.tool_calls[0]["function"]["name"] == "search_restaurants"


def test_when_nobody_answers_basic_mode_is_told(ask):
    with pytest.raises(llm.NoModelAvailable):
        ask({"a": 429, "b": TALK}, must_act=True)
