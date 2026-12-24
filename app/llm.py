"""One small client for a chain of free models.

Gemini and Groq both speak the OpenAI chat format, so one function covers both. Each model
has its own daily quota: when one is exhausted or slow, the next takes over.
"""
import json
import os
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2

_PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", "GEMINI_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
}
_DEFAULT_CHAIN = ("gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,"
                  "groq:openai/gpt-oss-120b,groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b")
_EXTRA = {"openai/gpt-oss-120b": {"reasoning_effort": "low"}, "openai/gpt-oss-20b": {"reasoning_effort": "low"},
          "qwen/qwen3.8-27b": {"reasoning_format": "hidden"}}

_UNSIGNED = {"google": {"thought_signature": "skip_thought_signature_validator"}}

_resting: dict[str, float] = {}  # model -> time it may be tried again


class NoModelAvailable(Exception):
    """Every model in the chain is out of quota or down."""


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0


def chain() -> list[str]:
    names = os.getenv("LLM_MODELS", _DEFAULT_CHAIN).split(",")
    return [n.strip() for n in names if n.strip() and os.getenv(_PROVIDERS[n.strip().split(":")[0]][1])]


def _rest_seconds(status: int, headers, body: str) -> float:
    if status == 429:
        if re.search(r"per ?day|\bRPD\b|\bTPD\b", body, re.I):
            return 1800
        wait = headers.get("retry-after") or (re.search(r'"retryDelay":\s*"(\d+)', body) or [None, "30"])[1]
        return min(float(wait) + 1, 1800) if str(wait).replace(".", "").isdigit() else 30
    return 60 if status >= 500 else 600


def _for_provider(messages: list[dict], provider: str) -> list[dict]:
    """Gemini signs its tool calls and refuses to continue a chat where one is unsigned, unless it
    carries this documented placeholder. Groq rejects the field altogether."""
    if provider == "gemini":
        return [{**m, "tool_calls": [{**m["tool_calls"][0], "extra_content": m["tool_calls"][0].get("extra_content") or _UNSIGNED},
                                     *m["tool_calls"][1:]]} if m.get("tool_calls") else m for m in messages]
    return [{**m, "tool_calls": [{k: v for k, v in c.items() if k != "extra_content"} for c in m["tool_calls"]]}
            if m.get("tool_calls") else m for m in messages]


def _merge(calls: list[dict], part: dict) -> None:
    """Tool calls arrive in pieces. Groq numbers them, Gemini only gives each a new id."""
    index = part.get("index")
    known = next((c for c in calls if (index is not None and c["_i"] == index and part.get("id") in (None, c["id"]))
                  or (part.get("id") and c["id"] == part["id"])), None)
    fn = part.get("function") or {}
    if known is None:
        known = {"_i": index, "id": part.get("id") or f"call_{len(calls)}", "type": "function",
                 "function": {"name": "", "arguments": ""}}
        calls.append(known)
    known["function"]["name"] += fn.get("name") or ""
    known["function"]["arguments"] += fn.get("arguments") or ""
    if part.get("extra_content"):
        known["extra_content"] = part["extra_content"]


async def stream(messages: list[dict], tools: list[dict], must_act: bool = False) -> AsyncIterator[str | Reply]:
    """Yield text pieces as they arrive, then one Reply with the whole answer.

    With `must_act` the answer has to be a tool call. Some free models ignore that setting and chat
    instead, so their words are held back and the next model gets its turn."""
    timeout = httpx2.Timeout(12, connect=5)  # a healthy model starts within 3 s; a hungry person should not wait for a stuck one
    async with httpx2.AsyncClient(timeout=timeout) as http:
        for name in chain():
            if _resting.get(name, 0) > time.monotonic():
                continue
            provider, model = name.split(":", 1)
            url, key = _PROVIDERS[provider]
            body = {"model": model, "messages": _for_provider(messages, provider), "stream": True,
                    "stream_options": {"include_usage": True}, "temperature": 0.2, **_EXTRA.get(model, {})}
            if tools:
                body |= {"tools": tools, "tool_choice": "required" if must_act else "auto"}
            reply = Reply(model=model)
            try:
                async with http.stream("POST", url, json=body,
                                       headers={"Authorization": f"Bearer {os.environ[key]}"}) as response:
                    if response.status_code != 200:
                        detail = (await response.aread()).decode(errors="replace")
                        if response.status_code not in (400, 413):  # those are about this request, not the model
                            _resting[name] = time.monotonic() + _rest_seconds(response.status_code, response.headers, detail)
                        why = (re.search(r'"message":\s*"([^"]{0,160})', detail) or ["", ""])[1] if response.status_code == 400 else ""
                        print(f"llm: {name} answered {response.status_code}, trying the next model. {why}".strip(), flush=True)
                        continue
                    async for line in response.aiter_lines():
                        if not line.startswith("data: ") or line == "data: [DONE]":
                            continue
                        chunk = json.loads(line[6:])
                        if usage := chunk.get("usage"):
                            reply.tokens_in = usage.get("prompt_tokens", 0)
                            reply.tokens_out = max(usage.get("total_tokens", 0) - reply.tokens_in, 0)
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if text := delta.get("content"):
                                reply.text += text
                                if not must_act:
                                    yield text
                            for part in delta.get("tool_calls") or []:
                                _merge(reply.tool_calls, part)
            except (httpx2.HTTPError, json.JSONDecodeError) as error:
                _resting[name] = time.monotonic() + 300  # stuck once, stuck for a while: do not make every message wait
                print(f"llm: {name} failed ({type(error).__name__}), trying the next model", flush=True)
                if must_act or not reply.text:
                    continue
                reply.tool_calls = []  # half an answer was already shown: keep it, act on nothing
            if not reply.tool_calls and (must_act or not reply.text):
                print(f"llm: {name} gave no usable answer, trying the next model", flush=True)
                continue
            if must_act and reply.text:
                yield reply.text
            for call in reply.tool_calls:
                call.pop("_i", None)
            yield reply
            return
    raise NoModelAvailable
