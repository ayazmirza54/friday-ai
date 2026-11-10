"""Adapter for OpenAI-compatible Chat Completions endpoints.

One implementation serves OpenAI, Google Gemini (its OpenAI-compatible
endpoint) and local Ollama models; only the base URL, key and model differ.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from jarvis.llm.base import Completion, LLMError, StreamEvent, TextDelta, ToolCall


def to_openai_messages(
    system: str, context: str, messages: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": f"{system}\n\n{context}".strip()}]
    for message in messages:
        role = message["role"]
        if role == "user":
            out.append({"role": "user", "content": message["content"]})
        elif role == "assistant":
            item: dict[str, Any] = {"role": "assistant", "content": message.get("content") or ""}
            calls = message.get("tool_calls") or []
            if calls:
                item["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in calls
                ]
            out.append(item)
        elif role == "tool":
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": message["tool_call_id"],
                    "content": message["content"],
                }
            )
    return out


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in tools
    ]


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 120.0,
    ):
        self.name = name
        self._base_url = base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(
            headers=headers, transport=transport, timeout=httpx.Timeout(timeout, connect=10.0)
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def stream(
        self,
        *,
        model: str,
        system: str,
        context: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tier: str = "fast",
    ) -> AsyncIterator[StreamEvent]:
        body: dict[str, Any] = {
            "model": model,
            "messages": to_openai_messages(system, context, messages),
            "stream": True,
        }
        if tools:
            body["tools"] = to_openai_tools(tools)

        text_parts: list[str] = []
        pending: dict[int, dict[str, str]] = {}  # tool calls accumulate by index
        finish = "stop"
        try:
            async with self._client.stream(
                "POST", f"{self._base_url}/chat/completions", json=body
            ) as response:
                if response.status_code >= 400:
                    detail = (await response.aread()).decode("utf-8", "replace")[:300]
                    raise LLMError(
                        self._describe(response.status_code, model, detail),
                        retryable=response.status_code in (429, 500, 502, 503),
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            text_parts.append(delta["content"])
                            yield TextDelta(delta["content"])
                        for call in delta.get("tool_calls") or []:
                            slot = pending.setdefault(
                                call.get("index", 0), {"id": "", "name": "", "arguments": ""}
                            )
                            function = call.get("function") or {}
                            slot["id"] = call.get("id") or slot["id"]
                            slot["name"] = function.get("name") or slot["name"]
                            slot["arguments"] += function.get("arguments") or ""
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
        except httpx.ConnectError as exc:
            raise LLMError(
                f"Could not reach {self.name} at {self._base_url}. Is it running?", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Connection to {self.name} failed: {exc}", retryable=True) from exc

        calls = [self._tool_call(slot) for _, slot in sorted(pending.items()) if slot["name"]]
        stop_reason = {
            "length": "max_tokens",
            "content_filter": "refusal",
        }.get(finish, "tool_use" if calls else "end_turn")
        yield Completion(
            text="".join(text_parts), tool_calls=calls, stop_reason=stop_reason, model=model
        )

    @staticmethod
    def _tool_call(slot: dict[str, str]) -> ToolCall:
        call_id = slot["id"] or f"call_{uuid.uuid4().hex[:12]}"
        raw = slot["arguments"].strip() or "{}"
        try:
            arguments = json.loads(raw)
        except json.JSONDecodeError:
            return ToolCall(call_id, slot["name"], {}, invalid=raw)
        if not isinstance(arguments, dict):
            return ToolCall(call_id, slot["name"], {}, invalid=raw)
        return ToolCall(call_id, slot["name"], arguments)

    def _describe(self, status: int, model: str, detail: str) -> str:
        if status in (401, 403):
            return f"The {self.name} API key was rejected. Check it in Settings."
        if status == 404:
            return f"{self.name} does not recognise the model '{model}'."
        if status == 429:
            return f"{self.name} rate limit reached. Try again shortly."
        return f"{self.name} returned an error ({status}): {detail}"
