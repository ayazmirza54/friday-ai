"""Anthropic (Claude) adapter built on the official SDK."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from jarvis.llm.base import Completion, LLMError, StreamEvent, TextDelta, ToolCall

log = logging.getLogger(__name__)

# Models that accept the server-side refusal fallback (re-runs a declined
# request on another model inside the same call).
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_PREFIXES = ("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5", "claude-mythos-5")
_MAX_TOKENS = 16_000
_MALFORMED_RETRIES = 2


def to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Translate the neutral conversation to Messages API shape."""
    out: list[dict[str, Any]] = []
    for message in messages:
        role = message["role"]
        if role == "user":
            out.append({"role": "user", "content": message["content"]})
        elif role == "assistant":
            raw = (message.get("raw") or {}).get("anthropic")
            if raw is not None:
                # Replay the native turn unchanged (keeps thinking blocks valid).
                out.append({"role": "assistant", "content": raw})
                continue
            blocks: list[dict[str, Any]] = []
            if message.get("content"):
                blocks.append({"type": "text", "text": message["content"]})
            for call in message.get("tool_calls") or []:
                blocks.append(
                    {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                )
            if blocks:
                out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": message["tool_call_id"],
                "content": message["content"],
                "is_error": bool(message.get("is_error")),
            }
            # Results of parallel calls must share one user message.
            previous = out[-1] if out else None
            if (
                previous
                and previous["role"] == "user"
                and isinstance(previous["content"], list)
                and previous["content"]
                and previous["content"][0].get("type") == "tool_result"
            ):
                previous["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
    return out


def to_anthropic_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"],
            # Stream tool inputs as they are generated. Inputs are validated
            # against the schema by the tool registry before anything runs.
            "eager_input_streaming": True,
        }
        for t in tools
    ]


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        *,
        fast_effort: str = "low",
        smart_effort: str = "medium",
        client: Any = None,
    ):
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._effort = {"fast": fast_effort, "smart": smart_effort}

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
        system_blocks = [
            # Stable persona and rules: cached. Volatile context goes after the breakpoint.
            {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}},
        ]
        if context:
            system_blocks.append({"type": "text", "text": context})
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": _MAX_TOKENS,
            "system": system_blocks,
            "messages": to_anthropic_messages(messages),
            "output_config": {"effort": self._effort.get(tier, "medium")},
        }
        if tools:
            request["tools"] = to_anthropic_tools(tools)

        if model.startswith(_FALLBACK_PREFIXES):
            opener = self._client.beta.messages.stream
            request.update(betas=[_FALLBACK_BETA], fallbacks="default")
        else:
            opener = self._client.messages.stream

        for attempt in range(_MALFORMED_RETRIES + 1):
            emitted = False
            try:
                async with opener(**request) as stream:
                    async for event in stream:
                        if event.type == "text":
                            emitted = True
                            yield TextDelta(event.text)
                    final = await stream.get_final_message()
            except ValueError as exc:
                # The SDK could not parse a streamed tool input at all. There is
                # no tool_use id to answer, so re-issue the turn (bounded), but
                # only if nothing has been shown to the user yet.
                if emitted or attempt == _MALFORMED_RETRIES:
                    raise LLMError("The model produced a malformed tool request.") from exc
                log.warning("Malformed tool input from %s; retrying", model)
                continue
            except anthropic.AuthenticationError as exc:
                raise LLMError("The Anthropic API key was rejected. Check it in Settings.") from exc
            except anthropic.PermissionDeniedError as exc:
                raise LLMError(f"Anthropic denied access to {model}.") from exc
            except anthropic.NotFoundError as exc:
                raise LLMError(f"Anthropic does not recognise the model '{model}'.") from exc
            except anthropic.RateLimitError as exc:
                raise LLMError(
                    "Anthropic rate limit reached. Try again shortly.", retryable=True
                ) from exc
            except anthropic.APIStatusError as exc:
                raise LLMError(
                    f"Anthropic returned an error ({exc.status_code}): {exc.message}",
                    retryable=exc.status_code >= 500,
                ) from exc
            except anthropic.APIConnectionError as exc:
                raise LLMError(
                    "Could not reach Anthropic. Check your connection.", retryable=True
                ) from exc
            yield self._completion(final)
            return

    @staticmethod
    def _completion(final: Any) -> Completion:
        text = "".join(b.text for b in final.content if b.type == "text")
        calls = [
            ToolCall(
                id=b.id,
                name=b.name,
                arguments=b.input if isinstance(b.input, dict) else {},
                invalid=None if isinstance(b.input, dict) else str(b.input),
            )
            for b in final.content
            if b.type == "tool_use"
        ]
        stop = final.stop_reason or "end_turn"
        if stop == "refusal":
            calls = []  # a refusal can cut a tool call off mid-input; never run it
            text = text or "I'm not able to help with that request."
        usage = getattr(final, "usage", None)
        return Completion(
            text=text,
            tool_calls=calls,
            stop_reason=stop,
            raw={"anthropic": final.content},
            usage={
                "input_tokens": getattr(usage, "input_tokens", 0) or 0,
                "output_tokens": getattr(usage, "output_tokens", 0) or 0,
                "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            },
            model=getattr(final, "model", ""),
        )
