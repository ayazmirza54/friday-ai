"""Tool registry: the single place capabilities are declared.

A tool is a name, a JSON-Schema for its arguments, a static risk level and an
async handler. Adding a capability means registering one more ``Tool``; the
agent loop, permission policy, audit trail and UI pick it up automatically.
"""

from __future__ import annotations

import enum
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import jsonschema

if TYPE_CHECKING:
    from jarvis.config import Settings
    from jarvis.memory.store import Store

Emit = Callable[[dict[str, Any]], Awaitable[None]]


class Risk(enum.IntEnum):
    SAFE = 0  # read-only, local
    MODERATE = 1  # visible side effects or network access; easy to undo
    HIGH = 2  # arbitrary execution, writes, anything hard to undo

    @property
    def label(self) -> str:
        return self.name.lower()


@dataclass(frozen=True)
class Assessment:
    """Risk of one concrete call (static tool risk refined by its arguments)."""

    risk: Risk
    reason: str = ""
    destructive: bool = False
    blocked: bool = False


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    # True when the content came from outside the user's control (web pages,
    # documents). It is fenced before the model sees it and taints the turn.
    untrusted: bool = False
    source: str = ""


@dataclass
class ToolContext:
    settings: Settings
    store: Store
    emit: Emit
    conversation_id: str | None = None


Handler = Callable[[dict[str, Any], ToolContext], Awaitable[ToolResult | str]]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    risk: Risk = Risk.SAFE
    category: str = "general"
    # Optional per-call refinement, e.g. classifying a shell command.
    assess: Callable[[dict[str, Any]], Assessment] | None = None
    # One-line, human-readable description of a call for approval prompts.
    summarize: Callable[[dict[str, Any]], str] | None = None
    _validator: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.parameters.setdefault("type", "object")
        self.parameters.setdefault("properties", {})
        self.parameters.setdefault("additionalProperties", False)
        jsonschema.Draft202012Validator.check_schema(self.parameters)
        self._validator = jsonschema.Draft202012Validator(self.parameters)

    def validate(self, arguments: Any) -> str | None:
        """Return an error message if ``arguments`` do not satisfy the schema."""
        if not isinstance(arguments, dict):
            return "Arguments must be a JSON object."
        errors = sorted(self._validator.iter_errors(arguments), key=lambda e: list(e.path))
        if not errors:
            return None
        return "; ".join(
            f"{'/'.join(map(str, e.path)) or 'arguments'}: {e.message}" for e in errors[:3]
        )

    def assessment(self, arguments: dict[str, Any]) -> Assessment:
        if self.assess is not None:
            return self.assess(arguments)
        return Assessment(self.risk)

    def summary(self, arguments: dict[str, Any]) -> str:
        if self.summarize is not None:
            return self.summarize(arguments)
        inner = ", ".join(f"{k}={v!r}" for k, v in arguments.items())
        return f"{self.name}({inner})"

    def spec(self) -> dict[str, Any]:
        """Provider-neutral description handed to LLM adapters."""
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool
        return tool

    def tool(self, **kwargs: Any) -> Callable[[Handler], Handler]:
        """Decorator form: ``@registry.tool(name=..., description=..., parameters=...)``."""

        def decorator(handler: Handler) -> Handler:
            self.register(Tool(handler=handler, **kwargs))
            return handler

        return decorator

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return sorted(self._tools.values(), key=lambda t: (t.category, t.name))

    def specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self.all()]

    def __len__(self) -> int:
        return len(self._tools)
