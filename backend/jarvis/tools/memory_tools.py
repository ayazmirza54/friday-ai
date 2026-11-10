"""Long-term memory and task-planning tools."""

from __future__ import annotations

import json
from typing import Any

from jarvis.memory.store import MEMORY_CATEGORIES
from jarvis.tools.registry import Risk, ToolContext, ToolRegistry, ToolResult


def register(registry: ToolRegistry) -> None:
    @registry.tool(
        name="remember",
        description=(
            "Save something worth knowing in future conversations: a preference, a fact about "
            "the user, a project location, a frequently used application, a standing instruction "
            "or a recurring task. Save only what the user stated or clearly implied."
        ),
        parameters={
            "properties": {
                "content": {"type": "string", "minLength": 3, "maxLength": 1000},
                "category": {"type": "string", "enum": list(MEMORY_CATEGORIES)},
            },
            "required": ["content", "category"],
        },
        # Moderate: persists across sessions, so a tainted turn must ask first
        # (otherwise a web page could plant instructions for later).
        risk=Risk.MODERATE,
        category="memory",
        summarize=lambda a: f"Remember ({a.get('category')}): {a.get('content', '')}",
    )
    async def remember(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        memory = ctx.store.add_memory(args["content"], args["category"])
        await ctx.emit({"type": "memory_updated"})
        return ToolResult(f"Saved as memory #{memory['id']}.")

    @registry.tool(
        name="recall",
        description=(
            "Search saved memories. The most relevant memories are already provided with each "
            "request; use this to look further."
        ),
        parameters={
            "properties": {"query": {"type": "string", "minLength": 1}},
            "required": ["query"],
        },
        risk=Risk.SAFE,
        category="memory",
    )
    async def recall(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rows = ctx.store.search_memories(args["query"], limit=10)
        if not rows:
            return ToolResult("No matching memories.")
        return ToolResult(
            json.dumps(
                [{"id": r["id"], "category": r["category"], "content": r["content"]} for r in rows]
            )
        )

    @registry.tool(
        name="forget",
        description="Delete a saved memory by its id when the user asks you to forget something.",
        parameters={"properties": {"memory_id": {"type": "integer"}}, "required": ["memory_id"]},
        risk=Risk.MODERATE,
        category="memory",
        summarize=lambda a: f"Forget memory #{a.get('memory_id')}",
    )
    async def forget(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not ctx.store.delete_memory(int(args["memory_id"])):
            return ToolResult("There is no memory with that id.", is_error=True)
        await ctx.emit({"type": "memory_updated"})
        return ToolResult("Forgotten.")

    @registry.tool(
        name="set_plan",
        description=(
            "Show the user your plan for a task that needs several steps, and keep it updated. "
            "Call it once before starting with every step 'pending', then again whenever a "
            "step's status changes. Not needed for questions or single-action requests."
        ),
        parameters={
            "properties": {
                "steps": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 12,
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "minLength": 1, "maxLength": 200},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "done", "failed", "skipped"],
                            },
                        },
                        "required": ["title", "status"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["steps"],
        },
        risk=Risk.SAFE,
        category="planning",
    )
    async def set_plan(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        await ctx.emit({"type": "plan", "steps": args["steps"]})
        return ToolResult("Plan shown to the user.")
