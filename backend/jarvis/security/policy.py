"""Permission policy and human approval.

``PermissionPolicy.decide`` is the only gate between a model's tool call and
its execution. Defaults follow least privilege:

==========  ===========================================================
SAFE        runs
MODERATE    runs, unless the turn is tainted by untrusted content
HIGH        asks the user
destructive always asks, whatever the per-tool override says
blocked     never runs
==========  ===========================================================

Users can override a tool to ``allow``, ``ask`` or ``deny``.
"""

from __future__ import annotations

import asyncio
import enum
import uuid
from typing import Any, Literal

from jarvis.memory.store import Store
from jarvis.tools.registry import Assessment, Emit, Risk, Tool

Mode = Literal["default", "allow", "ask", "deny"]
MODES: tuple[str, ...] = ("default", "allow", "ask", "deny")
_SETTINGS_KEY = "permissions"


class Decision(enum.Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PermissionPolicy:
    def __init__(self, store: Store):
        self._store = store

    def modes(self) -> dict[str, str]:
        return dict(self._store.get_setting(_SETTINGS_KEY, {}))

    def mode_for(self, tool_name: str) -> str:
        return self.modes().get(tool_name, "default")

    def set_mode(self, tool_name: str, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"Unknown permission mode: {mode}")
        modes = self.modes()
        if mode == "default":
            modes.pop(tool_name, None)
        else:
            modes[tool_name] = mode
        self._store.set_setting(_SETTINGS_KEY, modes)

    def decide(
        self, tool: Tool, assessment: Assessment, *, tainted: bool = False
    ) -> tuple[Decision, str]:
        mode = self.mode_for(tool.name)
        if assessment.blocked:
            return Decision.DENY, assessment.reason or "Blocked by the safety policy"
        if mode == "deny":
            return Decision.DENY, f"You have disabled the {tool.name} tool"
        if assessment.destructive:
            return Decision.ASK, assessment.reason or "Destructive action"
        if mode == "ask":
            return Decision.ASK, "You asked to confirm every use of this tool"
        if tainted and assessment.risk >= Risk.MODERATE:
            return (
                Decision.ASK,
                "This turn read content from an untrusted source, so actions need confirmation",
            )
        if mode == "allow":
            return Decision.ALLOW, "Allowed by your permission settings"
        if assessment.risk >= Risk.HIGH:
            return Decision.ASK, assessment.reason or "High-risk action"
        return Decision.ALLOW, assessment.reason


class ApprovalBroker:
    """Round-trips an approval request to the user interface and waits for the answer."""

    def __init__(self, timeout_seconds: float = 120):
        self._timeout = timeout_seconds
        self._pending: dict[str, asyncio.Future[bool]] = {}

    async def request(self, emit: Emit, payload: dict[str, Any]) -> bool:
        request_id = uuid.uuid4().hex
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await emit({"type": "approval_request", "id": request_id, **payload})
            return await asyncio.wait_for(future, timeout=self._timeout)
        except TimeoutError:
            await emit({"type": "approval_expired", "id": request_id})
            return False
        finally:
            self._pending.pop(request_id, None)

    def resolve(self, request_id: str, approved: bool) -> bool:
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False
        future.set_result(bool(approved))
        return True

    def cancel_all(self) -> None:
        """Abandon pending requests. Waiters see a cancellation, never an answer."""
        for future in list(self._pending.values()):
            future.cancel()
