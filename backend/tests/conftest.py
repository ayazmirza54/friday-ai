from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from jarvis.api.app import Services, build_services
from jarvis.config import Settings
from jarvis.llm.base import Completion, StreamEvent, TextDelta
from jarvis.security.secrets import SecretStore


class MemoryKeyring:
    """In-memory stand-in for the OS credential store."""

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, name: str) -> str | None:
        return self.values.get((service, name))

    def set_password(self, service: str, name: str, value: str) -> None:
        self.values[(service, name)] = value

    def delete_password(self, service: str, name: str) -> None:
        del self.values[(service, name)]


class ScriptedProvider:
    """Replays a fixed list of completions and records what it was sent."""

    name = "scripted"

    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        completion = self.script.pop(0)
        if completion.text:
            yield TextDelta(completion.text)
        yield completion


@pytest.fixture(autouse=True)
def _no_provider_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path / "data",
        api_token="test-token",
        allowed_roots=[tmp_path],
        approval_timeout_seconds=5,
    )


@pytest.fixture
def keyring() -> MemoryKeyring:
    return MemoryKeyring()


@pytest.fixture
def services(settings: Settings, keyring: MemoryKeyring) -> Services:
    svc = build_services(settings, secrets=SecretStore(backend=keyring))
    yield svc
    svc.store.close()


class Recorder:
    """Collects emitted events and can answer approval requests automatically."""

    def __init__(self, approvals=None, approve: bool | None = None):
        self.events: list[dict[str, Any]] = []
        self._approvals = approvals
        self._approve = approve

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)
        if event["type"] == "approval_request" and self._approve is not None:
            self._approvals.resolve(event["id"], self._approve)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]
