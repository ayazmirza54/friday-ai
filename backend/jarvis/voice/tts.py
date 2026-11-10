"""Text-to-speech.

Engines, in ``auto`` order:

1. ``piper``   - local neural voice (needs ``JARVIS_PIPER_MODEL``). Offline.
2. ``openai``  - hosted voice, if an OpenAI key exists.
3. ``browser`` - no server audio; the desktop shell speaks with the operating
   system's built-in voices (Web Speech API). Always available.

The assistant uses stock synthetic voices. It does not clone or imitate any
real person's voice.
"""

from __future__ import annotations

import asyncio
import io
import logging
import threading
import wave
from typing import Any

import httpx

from jarvis.config import Settings
from jarvis.security.secrets import SecretStore
from jarvis.voice.stt import VoiceUnavailable, _has_module

log = logging.getLogger(__name__)

MAX_TTS_CHARS = 2_000


class TextToSpeech:
    def __init__(self, settings: Settings, secrets: SecretStore):
        self._settings = settings
        self._secrets = secrets
        self._voice: Any = None
        self._lock = threading.Lock()

    def engine(self) -> str:
        choice = self._settings.tts_engine
        model = self._settings.piper_model
        local = _has_module("piper") and model is not None and model.exists()
        cloud = self._secrets.get("openai") is not None
        if choice == "piper":
            return "piper" if local else "browser"
        if choice == "openai":
            return "openai" if cloud else "browser"
        if choice == "browser":
            return "browser"
        return "piper" if local else "openai" if cloud else "browser"

    async def synthesize(self, text: str) -> bytes:
        """Return WAV audio for ``text``. Raises ``VoiceUnavailable`` for the browser engine."""
        text = text.strip()[:MAX_TTS_CHARS]
        if not text:
            raise ValueError("Nothing to say.")
        engine = self.engine()
        if engine == "piper":
            return await asyncio.to_thread(self._synthesize_piper, text)
        if engine == "openai":
            return await self._synthesize_openai(text)
        raise VoiceUnavailable("Server-side speech is not configured; use the built-in voice.")

    def _synthesize_piper(self, text: str) -> bytes:
        with self._lock:
            if self._voice is None:
                from piper import PiperVoice

                log.info("Loading Piper voice %s", self._settings.piper_model)
                self._voice = PiperVoice.load(str(self._settings.piper_model))
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wav:
                # piper-tts renamed this method in 1.3.
                synth = getattr(self._voice, "synthesize_wav", None) or self._voice.synthesize
                synth(text, wav)
            return buffer.getvalue()

    async def _synthesize_openai(self, text: str) -> bytes:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{self._settings.openai_base_url.rstrip('/')}/audio/speech",
                headers={"Authorization": f"Bearer {self._secrets.get('openai')}"},
                json={
                    "model": self._settings.openai_tts_model,
                    "voice": self._settings.openai_tts_voice,
                    "input": text,
                    "response_format": "wav",
                },
            )
        if response.status_code >= 400:
            raise VoiceUnavailable(f"Speech synthesis failed ({response.status_code}).")
        return response.content
