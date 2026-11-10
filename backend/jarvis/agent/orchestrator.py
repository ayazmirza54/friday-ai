"""The agent loop: model turn -> tool calls -> results -> next model turn.

The loop is provider-agnostic and owns every safety decision: argument
validation, risk assessment, permission policy, human approval, untrusted
content fencing and the audit trail. Models only ever *propose* actions.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from jarvis.agent.prompts import context_block, system_prompt
from jarvis.config import Settings
from jarvis.llm.base import Completion, LLMError, TextDelta, ToolCall
from jarvis.llm.router import ModelRouter
from jarvis.memory.store import Store
from jarvis.security.policy import ApprovalBroker, Decision, PermissionPolicy
from jarvis.security.untrusted import wrap_untrusted
from jarvis.tools.registry import Emit, ToolContext, ToolRegistry, ToolResult

log = logging.getLogger(__name__)

_PREVIEW_CHARS = 600
_DECLINED = (
    "The user declined this action, so it was not run. Do not retry it or attempt a "
    "workaround; ask how they would like to proceed."
)


class Agent:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        registry: ToolRegistry,
        policy: PermissionPolicy,
        router: ModelRouter,
    ):
        self.settings = settings
        self.store = store
        self.registry = registry
        self.policy = policy
        self.router = router

    # --- context ----------------------------------------------------------
    def _history(self, conversation_id: str) -> list[dict[str, Any]]:
        rows = self.store.get_messages(conversation_id, limit=self.settings.history_messages)
        messages = [
            {"role": r["role"], "content": r["content"]}
            for r in rows
            if r["role"] in ("user", "assistant") and r["content"]
        ]
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        return messages

    def _memories(self, text: str) -> list[dict[str, Any]]:
        """Retrieval: standing preferences/instructions plus keyword matches for this request."""
        chosen: dict[int, dict[str, Any]] = {}
        for category in ("preference", "instruction"):
            for row in self.store.list_memories(category)[:10]:
                chosen[row["id"]] = row
        for row in self.store.search_memories(text, limit=8):
            chosen.setdefault(row["id"], row)
        return list(chosen.values())[:20]

    # --- one user turn ----------------------------------------------------
    async def run_turn(
        self,
        conversation_id: str,
        text: str,
        emit: Emit,
        approvals: ApprovalBroker,
    ) -> str:
        """Handle one user message end to end. Returns the assistant's reply text."""
        self.store.add_message(conversation_id, "user", text)
        selection = self.router.select(text)
        await emit(
            {
                "type": "turn_start",
                "conversation_id": conversation_id,
                "provider": selection.provider.name,
                "model": selection.model,
                "tier": selection.tier,
            }
        )
        system = system_prompt(self.settings)
        context = context_block(self.settings, self._memories(text))
        messages = self._history(conversation_id)
        tools = self.registry.specs()
        ctx = ToolContext(self.settings, self.store, emit, conversation_id)

        spoken: list[str] = []
        tainted = False
        usage = {"input_tokens": 0, "output_tokens": 0}
        try:
            for _ in range(self.settings.max_agent_steps):
                await emit({"type": "state", "state": "thinking"})
                completion: Completion | None = None
                step_text = ""
                async for event in selection.provider.stream(
                    model=selection.model,
                    system=system,
                    context=context,
                    messages=messages,
                    tools=tools,
                    tier=selection.tier,
                ):
                    if isinstance(event, TextDelta):
                        if not step_text:
                            await emit({"type": "state", "state": "responding"})
                            if spoken:
                                await emit({"type": "text_delta", "text": "\n\n"})
                        step_text += event.text
                        await emit({"type": "text_delta", "text": event.text})
                    else:
                        completion = event
                if completion is None:
                    raise LLMError("The model returned no response.")
                for key in usage:
                    usage[key] += completion.usage.get(key, 0)
                if completion.text and not step_text:
                    # Provider delivered text only in the final event.
                    await emit({"type": "text_delta", "text": completion.text})
                if completion.text:
                    spoken.append(completion.text)

                if completion.stop_reason == "max_tokens" and completion.tool_calls:
                    raise LLMError("The model's response was cut off before it could act.")
                if not completion.tool_calls:
                    break

                messages.append(
                    {
                        "role": "assistant",
                        "content": completion.text,
                        "tool_calls": completion.tool_calls,
                        "raw": completion.raw,
                    }
                )
                await emit({"type": "state", "state": "executing"})
                for call in completion.tool_calls:
                    result = await self._execute(call, ctx, approvals, tainted)
                    tainted = tainted or result.untrusted
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "name": call.name,
                            "content": result.content,
                            "is_error": result.is_error,
                        }
                    )
            else:
                note = "I've reached my step limit for one request, so I'll stop here."
                await emit({"type": "text_delta", "text": ("\n\n" if spoken else "") + note})
                spoken.append(note)
        except LLMError as exc:
            log.warning("LLM error: %s", exc)
            await emit({"type": "error", "message": str(exc)})
            await emit({"type": "state", "state": "idle"})
            return ""
        except asyncio.CancelledError:
            # Barge-in: keep what was already said so the next turn has context.
            if spoken:
                self.store.add_message(conversation_id, "assistant", "\n\n".join(spoken))
            raise

        reply = "\n\n".join(spoken).strip()
        if reply:
            self.store.add_message(conversation_id, "assistant", reply)
        await emit(
            {
                "type": "final",
                "conversation_id": conversation_id,
                "text": reply,
                "provider": selection.provider.name,
                "model": selection.model,
                "usage": usage,
            }
        )
        await emit({"type": "state", "state": "idle"})
        return reply

    # --- one tool call ----------------------------------------------------
    async def _execute(
        self, call: ToolCall, ctx: ToolContext, approvals: ApprovalBroker, tainted: bool
    ) -> ToolResult:
        tool = self.registry.get(call.name)
        if tool is None:
            return ToolResult(f"There is no tool named '{call.name}'.", is_error=True)
        if call.invalid is not None:
            return ToolResult(json.dumps({"INVALID_JSON": call.invalid}), is_error=True)
        if (problem := tool.validate(call.arguments)) is not None:
            return ToolResult(f"Invalid arguments for {call.name}: {problem}", is_error=True)

        assessment = tool.assessment(call.arguments)
        decision, reason = self.policy.decide(tool, assessment, tainted=tainted)
        summary = tool.summary(call.arguments)
        await ctx.emit(
            {
                "type": "tool_start",
                "id": call.id,
                "name": call.name,
                "category": tool.category,
                "arguments": call.arguments,
                "summary": summary,
                "risk": assessment.risk.label,
                "decision": decision.value,
            }
        )

        def audit(outcome: str, detail: str = "", duration_ms: int = 0) -> None:
            self.store.add_audit(
                tool=call.name,
                arguments=call.arguments,
                risk=assessment.risk.label,
                decision=decision.value,
                outcome=outcome,
                detail=detail,
                duration_ms=duration_ms,
                conversation_id=ctx.conversation_id,
            )

        async def finish(outcome: str, result: ToolResult, duration_ms: int = 0) -> ToolResult:
            audit(outcome, result.content[:500], duration_ms)
            await ctx.emit(
                {
                    "type": "tool_end",
                    "id": call.id,
                    "name": call.name,
                    "outcome": outcome,
                    "preview": result.content[:_PREVIEW_CHARS],
                    "duration_ms": duration_ms,
                }
            )
            return result

        if decision is Decision.DENY:
            return await finish("blocked", ToolResult(f"Not run. {reason}.", is_error=True))
        if decision is Decision.ASK:
            try:
                approved = await approvals.request(
                    ctx.emit,
                    {
                        "tool_call_id": call.id,
                        "tool": call.name,
                        "summary": summary,
                        "arguments": call.arguments,
                        "risk": assessment.risk.label,
                        "destructive": assessment.destructive,
                        "reason": reason,
                    },
                )
            except asyncio.CancelledError:
                audit("cancelled", "Interrupted while waiting for approval")
                raise
            if not approved:
                return await finish("denied", ToolResult(_DECLINED, is_error=True))

        started = time.monotonic()
        try:
            outcome = await tool.handler(call.arguments, ctx)
            result = outcome if isinstance(outcome, ToolResult) else ToolResult(str(outcome))
        except asyncio.CancelledError:
            audit("cancelled")
            raise
        except Exception as exc:  # a tool bug must not take the turn down
            log.exception("Tool %s failed", call.name)
            result = ToolResult(f"{call.name} failed: {exc}", is_error=True)
        duration_ms = int((time.monotonic() - started) * 1000)

        if result.untrusted:
            result.content = wrap_untrusted(result.content, result.source or call.name)
        return await finish("error" if result.is_error else "ok", result, duration_ms)
