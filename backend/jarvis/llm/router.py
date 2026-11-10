"""Chooses a provider and a model for each request.

Short, single-action requests go to a fast, inexpensive model; requests that
look like analysis or multi-step work go to a more capable one. This keeps
voice latency and cost down without the user having to think about models.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jarvis.config import Settings
from jarvis.llm.anthropic_provider import AnthropicProvider
from jarvis.llm.base import LLMProvider
from jarvis.llm.offline import OfflineProvider
from jarvis.llm.openai_compat import OpenAICompatProvider
from jarvis.memory.store import Store
from jarvis.security.secrets import SecretStore

PROVIDERS = ("anthropic", "openai", "gemini", "ollama", "offline")
_AUTO_ORDER = ("anthropic", "openai", "gemini", "ollama")

_COMPLEX = re.compile(
    r"\b(analy[sz]e|debug|diagnose|investigate|refactor|review|compare|plan|design|architect|"
    r"propose|explain why|root cause|step by step|summari[sz]e|write (a|an|the|some)|"
    r"fix|implement|workflow|research|and then|after that|then)\b",
    re.IGNORECASE,
)


def classify_complexity(text: str) -> str:
    """Return ``"smart"`` for requests that need deeper reasoning, else ``"fast"``."""
    stripped = text.strip()
    if len(stripped) > 240:
        return "smart"
    if len(_COMPLEX.findall(stripped)) >= 1 and len(stripped.split()) > 6:
        return "smart"
    if stripped.count(",") + stripped.count(" and ") >= 3:
        return "smart"
    return "fast"


@dataclass
class Selection:
    provider: LLMProvider
    model: str
    tier: str


class ModelRouter:
    def __init__(self, settings: Settings, secrets: SecretStore, store: Store):
        self._settings = settings
        self._secrets = secrets
        self._store = store
        self._cache: dict[tuple[str, str], LLMProvider] = {}

    # --- configuration ----------------------------------------------------
    def preferred(self) -> str:
        """The user's provider choice (runtime setting overrides the environment)."""
        return self._store.get_setting("provider", self._settings.provider)

    def set_preferred(self, name: str) -> None:
        if name != "auto" and name not in PROVIDERS:
            raise ValueError(f"Unknown provider: {name}")
        self._store.set_setting("provider", name)

    def availability(self) -> dict[str, bool]:
        return {
            "anthropic": self._secrets.get("anthropic") is not None,
            "openai": self._secrets.get("openai") is not None,
            "gemini": self._secrets.get("gemini") is not None,
            "ollama": self._settings.ollama_enabled or self.preferred() == "ollama",
            "offline": True,
        }

    def active(self) -> str:
        """The provider that will actually serve the next request."""
        preferred = self.preferred()
        available = self.availability()
        if preferred != "auto":
            return preferred if available.get(preferred) else "offline"
        return next((name for name in _AUTO_ORDER if available[name]), "offline")

    def models(self, name: str) -> dict[str, str]:
        if name == "offline":
            return {"fast": "reflex", "smart": "reflex"}
        s = self._settings
        return {
            "fast": getattr(s, f"{name}_fast_model"),
            "smart": getattr(s, f"{name}_smart_model"),
        }

    # --- selection --------------------------------------------------------
    def select(self, text: str) -> Selection:
        name = self.active()
        tier = classify_complexity(text)
        return Selection(self._provider(name), self.models(name)[tier], tier)

    def _provider(self, name: str) -> LLMProvider:
        s = self._settings
        key = self._secrets.get(name) if name in ("anthropic", "openai", "gemini") else None
        cache_key = (name, key or "")
        if cache_key in self._cache:
            return self._cache[cache_key]
        provider: LLMProvider
        if name == "anthropic":
            provider = AnthropicProvider(
                key or "",
                fast_effort=s.anthropic_fast_effort,
                smart_effort=s.anthropic_smart_effort,
            )
        elif name == "openai":
            provider = OpenAICompatProvider("openai", s.openai_base_url, key)
        elif name == "gemini":
            provider = OpenAICompatProvider("gemini", s.gemini_base_url, key)
        elif name == "ollama":
            provider = OpenAICompatProvider("ollama", s.ollama_base_url)
        else:
            provider = OfflineProvider()
        # Drop instances built with a key that has since been replaced.
        self._cache = {k: v for k, v in self._cache.items() if k[0] != name}
        self._cache[cache_key] = provider
        return provider
