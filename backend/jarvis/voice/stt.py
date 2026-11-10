"""Speech-to-text.

Engines, in ``auto`` order:

1. ``faster_whisper`` - local Whisper (CTranslate2). Private and offline once
   the model is downloaded. Installed with the ``voice`` extra.
2. ``openai``         - a hosted transcription model, if an OpenAI key exists.

Whisper auto-detects the language, which is what makes code-switched Hinglish
work; ``JARVIS_STT_PROMPT`` biases spelling toward Roman-script Hinglish.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import logging
import threading
from typing import Any

import httpx

from jarvis.config import Settings
from jarvis.security.secrets import SecretStore

log = logging.getLogger(__name__)


class VoiceUnavailable(RuntimeError):
    """No usable engine. The message tells the user how to enable one."""


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


class SpeechToText:
    def __init__(self, settings: Settings, secrets: SecretStore):
        self._settings = settings
        self._secrets = secrets
        self._model: Any = None
        self._lock = threading.Lock()

    def engine(self) -> str:
        choice = self._settings.stt_engine
        local = _has_module("faster_whisper")
        cloud = self._secrets.get("openai") is not None
        if choice == "none":
            return "none"
        if choice == "faster_whisper":
            return "faster_whisper" if local else "none"
        if choice == "openai":
            return "openai" if cloud else "none"
        return "faster_whisper" if local else "openai" if cloud else "none"

    async def transcribe(self, audio: bytes, language: str | None = None) -> dict[str, str]:
        engine = self.engine()
        language = language or self._settings.stt_language or None
        if engine == "faster_whisper":
            text, detected = await asyncio.to_thread(self._transcribe_local, audio, language)
        elif engine == "openai":
            text, detected = await self._transcribe_openai(audio, language)
        else:
            raise VoiceUnavailable(
                "No speech recognition engine is available. Install the local engine with "
                "`pip install -e .[voice]` or add an OpenAI API key in Settings."
            )
        return {"text": text.strip(), "language": detected or "", "engine": engine}

    # --- local ------------------------------------------------------------
    def _load(self) -> Any:
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                log.info("Loading Whisper model '%s'", self._settings.whisper_model)
                self._model = WhisperModel(
                    self._settings.whisper_model,
                    device="auto",
                    compute_type=self._settings.whisper_compute_type,
                )
            return self._model

    def _transcribe_local(self, audio: bytes, language: str | None) -> tuple[str, str]:
        model = self._load()
        segments, info = model.transcribe(
            io.BytesIO(audio),
            language=language,
            vad_filter=True,
            beam_size=1,
            initial_prompt=self._settings.stt_prompt or None,
        )
        return " ".join(s.text.strip() for s in segments), getattr(info, "language", "") or ""

    # --- hosted -----------------------------------------------------------
    async def _transcribe_openai(self, audio: bytes, language: str | None) -> tuple[str, str]:
        data = {"model": self._settings.openai_stt_model}
        if language:
            data["language"] = language
        if self._settings.stt_prompt:
            data["prompt"] = self._settings.stt_prompt
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self._settings.openai_base_url.rstrip('/')}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self._secrets.get('openai')}"},
                data=data,
                files={"file": ("speech.wav", audio, "audio/wav")},
            )
        if response.status_code >= 400:
            raise VoiceUnavailable(f"Transcription failed ({response.status_code}).")
        return response.json().get("text", ""), language or ""
