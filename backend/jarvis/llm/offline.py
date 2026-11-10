"""Offline "reflex" provider: no model, no network.

Used when no LLM is configured (or ``JARVIS_PROVIDER=offline``). It maps a
handful of common spoken commands straight to tools with pattern matching, so
basic system control works without any API key. It is deliberately small: it
does not reason, plan or hold a conversation, and it says so when asked for
anything beyond its patterns.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote_plus

from jarvis.llm.base import Completion, StreamEvent, TextDelta, ToolCall

_I = re.IGNORECASE
_FILLER = r"(?:please|can you|could you|would you|hey|jarvis|,)\s*"


def _clean(text: str) -> str:
    text = re.sub(rf"^(?:{_FILLER})+", "", text.strip(), flags=_I)
    return text.rstrip(" .!?")


def match_intent(text: str) -> ToolCall | str:
    """Return a tool call for a recognised command, otherwise a spoken reply."""
    query = _clean(text)

    def call(tool: str, **arguments: Any) -> ToolCall:
        return ToolCall(id=f"offline_{uuid.uuid4().hex[:10]}", name=tool, arguments=arguments)

    if m := re.search(
        r"\b(?:largest|biggest|heaviest)\s+files?\b(?:.*?\b(?:in|inside|under|from)\s+(?:my\s+|the\s+)?(.+))?",
        query,
        _I,
    ):
        folder = (m.group(1) or "Downloads").strip()
        folder = re.sub(r"\s+(folder|directory)$", "", folder, flags=_I)
        return call("find_largest_files", path=folder, limit=5)
    if m := re.search(
        r"\bsearch(?:\s+(?:the\s+)?(?:web|internet|google))?\s+for\s+(.+)", query, _I
    ):
        return call("open_url", url=f"https://www.google.com/search?q={quote_plus(m.group(1))}")
    if re.search(r"\b(process(es)?|what(?:'s| is) (using|eating|hogging))\b", query, _I):
        by_memory = bool(re.search(r"\b(memory|ram)\b", query, _I))
        return call("list_processes", sort_by="memory" if by_memory else "cpu", limit=5)
    if re.search(
        r"\b(cpu|memory|ram|disk|battery|uptime|system (status|stats|health)|usage)\b", query, _I
    ):
        return call("system_stats")
    if m := re.match(r"(?:open|launch|start|run)\s+(?:up\s+)?(?:the\s+)?(.+)", query, _I):
        target = m.group(1).strip()
        if re.match(r"https?://", target, _I):
            return call("open_url", url=target)
        if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", target):
            return call("open_url", url=f"https://{target}")
        return call("open_application", name=target)
    if m := re.match(r"remember\s+(?:that\s+)?(.+)", query, _I):
        return call("remember", content=m.group(1), category="fact")
    if re.search(r"\bwhat (do you|can you) (remember|know about me)\b", query, _I):
        return call("recall", query="user preference project remember")
    if re.search(r"\b(time|date|day)\b", query, _I) and len(query) < 40:
        return time.strftime("It is %I:%M %p on %A, %d %B %Y.").replace(" 0", " ")
    if re.fullmatch(r"(hi|hello|hey|good (morning|afternoon|evening))( there)?", query, _I):
        return "At your service. I'm in offline mode, so I can handle system commands for now."
    return (
        "I'm running in offline reflex mode, with no language model connected. I can report "
        "system status, list processes, find large files, open applications and web pages, and "
        "remember notes. Add an API key or enable Ollama in Settings for full conversation."
    )


def describe_result(name: str, content: str, is_error: bool) -> str:
    """Turn a tool result into one spoken sentence."""
    if is_error and "declined" in content:
        return "Understood. I've left that alone."
    if is_error and content.startswith("Not run."):
        return f"I can't do that. {content.removeprefix('Not run.').strip()}"
    if is_error:
        return f"That didn't work. {content[:300]}"
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return content[:400]
    if name == "system_stats":
        mem, disk = data["memory"], data["disk"]
        reply = (
            f"CPU is at {data['cpu']['percent']:.0f} percent. Memory is at {mem['percent']:.0f} "
            f"percent, {mem['used_gb']:.1f} of {mem['total_gb']:.1f} gigabytes. The system drive "
            f"is {disk['percent']:.0f} percent full."
        )
        if data.get("battery"):
            reply += f" Battery is at {data['battery']['percent']} percent."
        return reply
    if name == "list_processes" and data:
        top = ", ".join(
            f"{p['name']} at {p['cpu_percent']:.0f} percent CPU and {p['memory_mb']:.0f} megabytes"
            for p in data[:3]
        )
        return f"The busiest processes are {top}."
    if name == "find_largest_files":
        files = data.get("largest") or []
        if not files:
            return f"I found no files in {data.get('root')}."
        top = "; ".join(
            f"{f['path'].replace(chr(92), '/').rsplit('/', 1)[-1]}, {f['size']}" for f in files[:3]
        )
        note = "" if data.get("complete") else " The scan was cut short, so this may be partial."
        return f"The largest files in {data['root']} are: {top}.{note}"
    if name == "recall" and isinstance(data, list):
        return "Here is what I have: " + "; ".join(item["content"] for item in data[:5]) + "."
    return content[:400]


class OfflineProvider:
    name = "offline"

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
        last = messages[-1]
        if last["role"] == "tool":
            reply = describe_result(last["name"], last["content"], bool(last.get("is_error")))
        else:
            intent = match_intent(str(last.get("content", "")))
            available = {t["name"] for t in tools}
            if isinstance(intent, ToolCall) and intent.name in available:
                yield Completion(tool_calls=[intent], stop_reason="tool_use", model="offline")
                return
            reply = intent if isinstance(intent, str) else "That capability is not available."
        yield TextDelta(reply)
        yield Completion(text=reply, model="offline")
