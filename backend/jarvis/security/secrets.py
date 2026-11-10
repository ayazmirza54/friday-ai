"""API key storage backed by the operating system's credential store.

Windows Credential Manager, macOS Keychain or Secret Service via ``keyring``.
Environment variables take precedence so CI and power users can inject keys
without touching the store. Values are never logged or returned by the API.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

SERVICE = "jarvis-assistant"

# secret name -> environment variable
KNOWN_SECRETS: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


class SecretStoreError(RuntimeError):
    pass


class SecretStore:
    def __init__(self, backend=None):
        # ``backend`` is injectable for tests; defaults to the system keyring.
        self._backend = backend

    def _keyring(self):
        if self._backend is not None:
            return self._backend
        import keyring

        return keyring

    def _check(self, name: str) -> str:
        if name not in KNOWN_SECRETS:
            raise SecretStoreError(f"Unknown secret: {name}")
        return KNOWN_SECRETS[name]

    def get(self, name: str) -> str | None:
        env = self._check(name)
        value = os.environ.get(env)
        if value:
            return value
        try:
            return self._keyring().get_password(SERVICE, name) or None
        except Exception as exc:  # no usable credential store on this machine
            log.debug("Credential store unavailable: %s", exc)
            return None

    def source(self, name: str) -> str | None:
        """Where the secret comes from: ``"environment"``, ``"credential_store"`` or None."""
        if os.environ.get(self._check(name)):
            return "environment"
        try:
            if self._keyring().get_password(SERVICE, name):
                return "credential_store"
        except Exception:
            return None
        return None

    def set(self, name: str, value: str) -> None:
        self._check(name)
        value = value.strip()
        if not value:
            raise SecretStoreError("Refusing to store an empty secret")
        try:
            self._keyring().set_password(SERVICE, name, value)
        except Exception as exc:
            raise SecretStoreError(
                f"The OS credential store is unavailable ({exc.__class__.__name__}). "
                f"Set the {KNOWN_SECRETS[name]} environment variable instead."
            ) from exc

    def delete(self, name: str) -> None:
        self._check(name)
        try:
            self._keyring().delete_password(SERVICE, name)
        except Exception as exc:
            log.debug("Nothing to delete for %s: %s", name, exc)

    def status(self) -> dict[str, dict[str, str | bool | None]]:
        return {
            name: {"configured": (src := self.source(name)) is not None, "source": src, "env": env}
            for name, env in KNOWN_SECRETS.items()
        }
