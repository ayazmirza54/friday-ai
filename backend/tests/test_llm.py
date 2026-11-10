from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from jarvis.llm.anthropic_provider import (
    AnthropicProvider,
    to_anthropic_messages,
    to_anthropic_tools,
)
from jarvis.llm.base import Completion, LLMError, TextDelta, ToolCall
from jarvis.llm.openai_compat import OpenAICompatProvider, to_openai_messages
from jarvis.llm.router import classify_complexity

TOOLS = [{"name": "system_stats", "description": "stats", "parameters": {"type": "object"}}]
CONVERSATION = [
    {"role": "user", "content": "check cpu and disk"},
    {
        "role": "assistant",
        "content": "Checking.",
        "tool_calls": [ToolCall("a", "system_stats", {}), ToolCall("b", "list_processes", {})],
    },
    {"role": "tool", "tool_call_id": "a", "name": "system_stats", "content": "{}"},
    {
        "role": "tool",
        "tool_call_id": "b",
        "name": "list_processes",
        "content": "boom",
        "is_error": True,
    },
]


async def collect(stream) -> tuple[str, Completion]:
    text, final = "", None
    async for event in stream:
        if isinstance(event, TextDelta):
            text += event.text
        else:
            final = event
    assert final is not None
    return text, final


def sse(*chunks: dict) -> bytes:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"]
    return "".join(lines).encode()


def chunk(delta: dict, finish: str | None = None) -> dict:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


# --- OpenAI-compatible ------------------------------------------------------
async def test_openai_stream_text_and_tool_calls() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=sse(
                chunk({"content": "Let me "}),
                chunk({"content": "check."}),
                chunk(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "function": {
                                    "name": "find_largest_files",
                                    "arguments": '{"path": "Down',
                                },
                            }
                        ]
                    }
                ),
                chunk({"tool_calls": [{"index": 0, "function": {"arguments": 'loads"}'}}]}),
                chunk(
                    {
                        "tool_calls": [
                            {
                                "index": 1,
                                "id": "call_2",
                                "function": {"name": "system_stats", "arguments": ""},
                            }
                        ]
                    }
                ),
                chunk({}, "tool_calls"),
            ),
            headers={"content-type": "text/event-stream"},
        )

    provider = OpenAICompatProvider(
        "openai", "https://api.example/v1/", "sk-x", transport=httpx.MockTransport(handler)
    )
    text, final = await collect(
        provider.stream(model="m", system="S", context="C", messages=CONVERSATION, tools=TOOLS)
    )
    assert text == "Let me check." == final.text
    assert final.stop_reason == "tool_use"
    assert [(c.id, c.name, c.arguments) for c in final.tool_calls] == [
        ("call_1", "find_largest_files", {"path": "Downloads"}),
        ("call_2", "system_stats", {}),
    ]
    assert seen["auth"] == "Bearer sk-x"
    body = seen["body"]
    assert body["stream"] is True and body["tools"][0]["function"]["name"] == "system_stats"
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool", "tool"]
    assert body["messages"][0]["content"] == "S\n\nC"


async def test_openai_malformed_tool_arguments_are_flagged() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse(
                chunk(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "c",
                                "function": {"name": "t", "arguments": '{"a": '},
                            }
                        ]
                    }
                ),
                chunk({}, "tool_calls"),
            ),
        )

    provider = OpenAICompatProvider("ollama", "http://x/v1", transport=httpx.MockTransport(handler))
    _, final = await collect(
        provider.stream(model="m", system="", context="", messages=CONVERSATION[:1], tools=[])
    )
    assert final.tool_calls[0].invalid == '{"a":'


@pytest.mark.parametrize(
    ("status", "fragment", "retryable"),
    [
        (401, "API key was rejected", False),
        (404, "does not recognise", False),
        (429, "rate limit", True),
        (500, "returned an error", True),
    ],
)
async def test_openai_http_errors_are_friendly(status, fragment, retryable) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(status, text="nope"))
    provider = OpenAICompatProvider("openai", "http://x/v1", "k", transport=transport)
    with pytest.raises(LLMError) as info:
        await collect(
            provider.stream(model="m", system="", context="", messages=CONVERSATION[:1], tools=[])
        )
    assert fragment in str(info.value) and info.value.retryable is retryable


async def test_openai_connection_error() -> None:
    def handler(request):
        raise httpx.ConnectError("refused")

    provider = OpenAICompatProvider(
        "ollama", "http://127.0.0.1:11434/v1", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(LLMError, match="Is it running"):
        await collect(
            provider.stream(model="m", system="", context="", messages=CONVERSATION[:1], tools=[])
        )


def test_openai_message_translation() -> None:
    out = to_openai_messages("sys", "", CONVERSATION)
    assert out[2]["tool_calls"][1] == {
        "id": "b",
        "type": "function",
        "function": {"name": "list_processes", "arguments": "{}"},
    }
    assert out[3] == {"role": "tool", "tool_call_id": "a", "content": "{}"}


# --- Anthropic ----------------------------------------------------------------
def test_anthropic_message_translation_groups_parallel_results() -> None:
    out = to_anthropic_messages(CONVERSATION)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["type"] for b in out[1]["content"]] == ["text", "tool_use", "tool_use"]
    results = out[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert results[1]["is_error"] is True


def test_anthropic_replays_native_turn_verbatim() -> None:
    native = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "a", "name": "t", "input": {}},
    ]
    out = to_anthropic_messages(
        [{"role": "assistant", "content": "", "tool_calls": [], "raw": {"anthropic": native}}]
    )
    assert out[0]["content"] is native


def test_anthropic_tools_use_eager_streaming() -> None:
    tool = to_anthropic_tools(TOOLS)[0]
    assert tool["input_schema"] == {"type": "object"} and tool["eager_input_streaming"] is True


class FakeStream:
    def __init__(self, events, final):
        self._events, self._final = events, final

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for event in self._events:
            yield event

    async def get_final_message(self):
        return self._final


class FakeMessages:
    def __init__(self, final):
        self.final, self.calls = final, []

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        events = [
            SimpleNamespace(type="text", text=b.text)
            for b in self.final.content
            if b.type == "text"
        ]
        return FakeStream(events, self.final)


def fake_client(final):
    plain, beta = FakeMessages(final), FakeMessages(final)
    return SimpleNamespace(messages=plain, beta=SimpleNamespace(messages=beta)), plain, beta


def message(content, stop_reason="end_turn"):
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        model="claude-test",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0),
    )


async def test_anthropic_stream_and_request_shape() -> None:
    final = message(
        [
            SimpleNamespace(type="text", text="Checking."),
            SimpleNamespace(type="tool_use", id="tu_1", name="system_stats", input={}),
        ],
        "tool_use",
    )
    client, plain, beta = fake_client(final)
    provider = AnthropicProvider("k", client=client)
    text, done = await collect(
        provider.stream(
            model="claude-haiku-5-5",
            system="persona",
            context="now",
            messages=CONVERSATION[:1],
            tools=TOOLS,
            tier="fast",
        )
    )
    assert text == "Checking." and done.stop_reason == "tool_use"
    assert done.tool_calls[0].name == "system_stats"
    assert done.raw == {"anthropic": final.content}
    assert done.usage["input_tokens"] == 10
    request = plain.calls[0]
    assert beta.calls == [] and "fallbacks" not in request and "thinking" not in request
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert request["system"][1]["text"] == "now"
    assert request["output_config"] == {"effort": "low"}


async def test_anthropic_opus_uses_refusal_fallback() -> None:
    client, plain, beta = fake_client(message([SimpleNamespace(type="text", text="ok")]))
    provider = AnthropicProvider("k", client=client)
    await collect(
        provider.stream(
            model="claude-opus-5-5",
            system="s",
            context="",
            messages=CONVERSATION[:1],
            tools=[],
            tier="smart",
        )
    )
    request = beta.calls[0]
    assert plain.calls == []
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    assert request["output_config"] == {"effort": "medium"}
    assert len(request["system"]) == 1 and "tools" not in request


async def test_anthropic_refusal_never_runs_tools() -> None:
    final = message(
        [SimpleNamespace(type="tool_use", id="x", name="run_command", input={})], "refusal"
    )
    client, *_ = fake_client(final)
    _, done = await collect(
        AnthropicProvider("k", client=client).stream(
            model="claude-haiku-5-5", system="s", context="", messages=CONVERSATION[:1], tools=TOOLS
        )
    )
    assert done.tool_calls == [] and done.stop_reason == "refusal" and done.text


# --- routing --------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "tier"),
    [
        ("open chrome", "fast"),
        ("what's my cpu usage", "fast"),
        ("what time is it", "fast"),
        (
            "check my GitHub repository, identify failing CI workflows, analyze the errors, "
            "and propose fixes",
            "smart",
        ),
        ("summarize the errors in my latest application logs", "smart"),
        ("x" * 300, "smart"),
    ],
)
def test_complexity_routing(text: str, tier: str) -> None:
    assert classify_complexity(text) == tier


def test_router_auto_selection(services, keyring, monkeypatch) -> None:
    router = services.router
    assert router.active() == "offline"
    services.secrets.set("gemini", "g-key")
    assert router.active() == "gemini"
    services.secrets.set("anthropic", "a-key")
    assert router.active() == "anthropic"
    selection = router.select("open notepad")
    assert (selection.provider.name, selection.model, selection.tier) == (
        "anthropic",
        "claude-haiku-5-5",
        "fast",
    )
    assert router.select("analyze why my build fails and propose a fix").model == "claude-opus-5-5"
    router.set_preferred("openai")  # preferred but no key: falls back rather than failing
    assert router.active() == "offline"
    router.set_preferred("ollama")
    assert router.active() == "ollama" and router.select("hi").model == "llama3.2"
    with pytest.raises(ValueError):
        router.set_preferred("skynet")
