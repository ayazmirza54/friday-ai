"""Provider-neutral LLM interface.

The agent loop speaks only these types. Each adapter translates them to and
from one vendor's wire format, so adding a provider never touches the loop.

Neutral conversation format (a list of dicts):

* ``{"role": "user", "content": str}``
* ``{"role": "assistant", "content": str, "tool_calls": [ToolCall], "raw": {provider: ...}}``
* ``{"role": "tool", "tool_call_id": str, "name": str, "content": str, "is_error": bool}``

``raw`` lets an adapter replay its own native turn verbatim (for example
Anthropic thinking blocks, which must be passed back unchanged).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Set when the provider returned arguments that could not be parsed.
    invalid: str | None = None


@dataclass
class TextDelta:
    text: str


@dataclass
class Completion:
    """Final event of a stream: the whole assistant turn."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"  # end_turn | tool_use | max_tokens | refusal
    raw: Any = None
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""


StreamEvent = TextDelta | Completion


class LLMError(RuntimeError):
    """A provider failure with a message that is safe to show the user."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class LLMProvider(Protocol):
    name: str

    def stream(
        self,
        *,
        model: str,
        system: str,
        context: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tier: str = "fast",
    ) -> AsyncIterator[StreamEvent]:
        """Stream one assistant turn.

        ``system`` is the stable prompt (cacheable); ``context`` is the
        per-request part (time, retrieved memories). Yields ``TextDelta``
        events and exactly one final ``Completion``.
        """
        ...
