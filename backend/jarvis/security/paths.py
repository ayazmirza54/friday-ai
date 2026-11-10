"""Filesystem access policy for the file tools.

Reads are confined to the user's home directory plus any configured roots, and
credential material is refused even inside those roots.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from jarvis.config import Settings

_KNOWN_FOLDERS = {
    "downloads": "Downloads",
    "documents": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
    "home": "",
}

# Path components that never get read.
_SENSITIVE_PARTS = frozenset(
    {
        ".ssh",
        ".gnupg",
        ".aws",
        ".azure",
        ".kube",
        ".docker",
        ".password-store",
        "credentials",
        "login data",
        "cookies",
        "keychains",
        "microsoft\\credentials",
        "microsoft\\protect",
        "microsoft\\vault",
    }
)
_SENSITIVE_NAME = re.compile(
    r"^(\.env(\..*)?|.*\.(pem|key|pfx|p12|kdbx|keystore)|id_(rsa|ed25519|ecdsa|dsa)(\.pub)?|"
    r"\.netrc|\.npmrc|\.pypirc|api_token|ntuser\.dat.*|sam|security)$",
    re.IGNORECASE,
)


class PathNotAllowed(PermissionError):
    pass


def expand_path(raw: str) -> Path:
    """Expand ``~``, environment variables and names like "Downloads"."""
    text = raw.strip().strip('"').strip("'")
    alias = _KNOWN_FOLDERS.get(text.lower())
    if alias is not None:
        return (Path.home() / alias).resolve()
    return Path(os.path.expandvars(os.path.expanduser(text))).resolve()


def allowed_roots(settings: Settings) -> list[Path]:
    roots = [Path.home().resolve()]
    roots.extend(Path(p).expanduser().resolve() for p in settings.allowed_roots)
    return roots


def is_sensitive(path: Path) -> bool:
    lowered = str(path).lower().replace("/", "\\")
    parts = {p.lower() for p in path.parts}
    for marker in _SENSITIVE_PARTS:
        if ("\\" in marker and marker in lowered) or marker in parts:
            return True
    return bool(_SENSITIVE_NAME.match(path.name))


def resolve_readable(raw: str, settings: Settings) -> Path:
    """Resolve ``raw`` and verify the read policy. Raises :class:`PathNotAllowed`."""
    path = expand_path(raw)
    if not any(path == root or root in path.parents for root in allowed_roots(settings)):
        raise PathNotAllowed(
            f"{path} is outside the folders Jarvis may read. "
            "Add it to JARVIS_ALLOWED_ROOTS to grant access."
        )
    data_dir = settings.data_dir.resolve()
    if path == data_dir or data_dir in path.parents:
        raise PathNotAllowed("Jarvis's own data directory is not readable through tools.")
    if is_sensitive(path):
        raise PathNotAllowed(f"{path} looks like credential material and is never read.")
    return path
