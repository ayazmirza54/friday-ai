"""Runtime configuration.

Everything is read from ``JARVIS_*`` environment variables (or a ``.env`` file).
API keys are deliberately *not* settings: they live in the OS credential store
and are resolved through :mod:`jarvis.security.secrets`.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ProviderName = Literal["auto", "anthropic", "openai", "gemini", "ollama", "offline"]


def default_data_dir() -> Path:
    """Per-user data directory. The desktop shell and Vite dev server use the same rule."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Jarvis"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Jarvis"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "jarvis"


# A .env in the repository root or the working directory is honoured (later wins).
ENV_FILES = (Path(__file__).resolve().parents[2] / ".env", Path(".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JARVIS_", env_file=ENV_FILES, extra="ignore")

    # --- server -----------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = Field(default_factory=default_data_dir)
    api_token: str = ""  # empty: read/create <data_dir>/api_token
    log_level: str = "INFO"

    # --- persona ----------------------------------------------------------
    assistant_name: str = "Jarvis"
    user_title: str = "sir"

    # --- reasoning --------------------------------------------------------
    provider: ProviderName = "auto"
    max_agent_steps: int = 12
    history_messages: int = 24

    anthropic_fast_model: str = "claude-haiku-5-5"
    anthropic_smart_model: str = "claude-opus-5-5"
    anthropic_fast_effort: str = "low"
    anthropic_smart_effort: str = "medium"

    openai_base_url: str = "https://api.openai.com/v1"
    openai_fast_model: str = "gpt-5-mini"
    openai_smart_model: str = "gpt-5"

    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_fast_model: str = "gemini-2.5-flash"
    gemini_smart_model: str = "gemini-2.5-pro"

    ollama_enabled: bool = False
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    ollama_fast_model: str = "llama3.2"
    ollama_smart_model: str = "qwen2.5:14b"

    # --- voice ------------------------------------------------------------
    stt_engine: Literal["auto", "faster_whisper", "openai", "none"] = "auto"
    whisper_model: str = "small"
    whisper_compute_type: str = "int8"
    stt_language: str = ""  # empty: auto-detect (handles English and Hinglish)
    stt_prompt: str = "Jarvis. English aur Hinglish dono mein baat ho sakti hai."
    openai_stt_model: str = "gpt-4o-mini-transcribe"

    tts_engine: Literal["auto", "piper", "openai", "browser"] = "auto"
    piper_model: Path | None = None  # path to a Piper .onnx voice
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "onyx"

    # --- tools ------------------------------------------------------------
    # Extra directories the file tools may read, besides the user's home.
    allowed_roots: list[Path] = Field(default_factory=list)
    command_timeout_seconds: int = 60
    approval_timeout_seconds: int = 120

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jarvis.db"

    @property
    def token_path(self) -> Path:
        return self.data_dir / "api_token"

    def ensure_data_dir(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def resolve_api_token(self) -> str:
        """Return the local API token, creating it on first run.

        The token file is the single source of truth shared with the desktop
        shell; it is what stops other local web pages from driving the API.
        """
        if self.api_token:
            return self.api_token
        self.ensure_data_dir()
        path = self.token_path
        if path.exists():
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token
        token = secrets.token_urlsafe(32)
        path.write_text(token, encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:  # pragma: no cover - not meaningful on Windows
            pass
        return token
