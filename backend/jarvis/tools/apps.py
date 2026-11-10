"""Launching applications and opening URLs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import webbrowser
from typing import Any
from urllib.parse import urlparse

from jarvis.security.commands import assess_command
from jarvis.tools.registry import Assessment, Risk, ToolContext, ToolRegistry, ToolResult

# Spoken names -> executable / shell name, per platform.
_ALIASES: dict[str, dict[str, str]] = {
    "win32": {
        "vs code": "code",
        "vscode": "code",
        "visual studio code": "code",
        "chrome": "chrome",
        "google chrome": "chrome",
        "edge": "msedge",
        "microsoft edge": "msedge",
        "firefox": "firefox",
        "notepad": "notepad",
        "calculator": "calc",
        "explorer": "explorer",
        "file explorer": "explorer",
        "terminal": "wt",
        "windows terminal": "wt",
        "powershell": "powershell",
        "command prompt": "cmd",
        "task manager": "taskmgr",
        "paint": "mspaint",
        "settings": "ms-settings:",
        "spotify": "spotify",
        "word": "winword",
        "excel": "excel",
        "powerpoint": "powerpnt",
        "outlook": "outlook",
    },
    "darwin": {
        "vs code": "Visual Studio Code",
        "vscode": "Visual Studio Code",
        "chrome": "Google Chrome",
        "terminal": "Terminal",
        "finder": "Finder",
        "safari": "Safari",
    },
    "linux": {
        "vs code": "code",
        "vscode": "code",
        "visual studio code": "code",
        "chrome": "google-chrome",
        "google chrome": "google-chrome",
        "files": "nautilus",
        "terminal": "x-terminal-emulator",
        "calculator": "gnome-calculator",
    },
}

# Characters that would let an argument escape into shell syntax.
_UNSAFE = re.compile(r'[&|<>^%!`;"\n\r\x00]')
_NAME = re.compile(r"^[\w .:+\-\\/()]{1,200}$")


# Programs that execute whatever they are handed. Launching one *with
# arguments* is running a command, so it gets the same scrutiny as run_command.
_INTERPRETERS = frozenset(
    """
    powershell pwsh cmd wt bash sh zsh wsl python python3 py pythonw node deno bun ruby perl php
    wscript cscript mshta rundll32 regsvr32 msiexec reg regedit schtasks certutil bitsadmin
    curl wget ssh scp ftp osascript x-terminal-emulator gnome-terminal konsole xterm
    """.split()
)
_RUNNABLE = re.compile(
    r"\.(exe|bat|cmd|ps1|vbs|vbe|js|jse|wsf|msi|scr|com|lnk|hta|sh|py|jar)$", re.I
)


def assess_launch(arguments: dict[str, Any]) -> Assessment:
    """Risk of one open_application call."""
    target = resolve_alias(str(arguments.get("name", "")))
    base = re.split(r"[\\/]", target)[-1].lower().removesuffix(".exe")
    extra = [str(a) for a in arguments.get("arguments") or []]
    if base in _INTERPRETERS and extra:
        inner = assess_command(" ".join(extra))
        if inner.blocked:
            return inner
        return Assessment(
            Risk.HIGH, f"This runs a command through {base}", destructive=inner.destructive
        )
    if re.search(r"[\\/]", target) or _RUNNABLE.search(target):
        return Assessment(Risk.HIGH, "This runs a program or script from a specific location")
    return Assessment(Risk.MODERATE)


def resolve_alias(name: str) -> str:
    platform_key = sys.platform if sys.platform in _ALIASES else "linux"
    return _ALIASES[platform_key].get(name.strip().lower(), name.strip())


def launch(name: str, arguments: list[str]) -> str:
    """Start ``name`` detached. Returns a description of what was launched."""
    target = resolve_alias(name)
    if not _NAME.match(target) or any(_UNSAFE.search(a) for a in arguments):
        raise ValueError("The application name or arguments contain unsupported characters.")
    arguments = [os.path.expandvars(os.path.expanduser(a)) for a in arguments]

    if sys.platform == "win32":
        found = shutil.which(target)
        if found and found.lower().endswith((".cmd", ".bat")):
            # Batch shims (e.g. code.cmd) need cmd.exe; arguments were vetted above.
            subprocess.Popen(  # noqa: S602
                ["cmd.exe", "/d", "/c", found, *arguments],
                creationflags=subprocess.CREATE_NO_WINDOW,
                close_fds=True,
            )
        elif found:
            subprocess.Popen([found, *arguments], close_fds=True)
        else:
            # ShellExecute resolves App Paths, URI schemes and file associations.
            os.startfile(target, arguments=subprocess.list2cmdline(arguments))  # noqa: S606
        return target
    if sys.platform == "darwin":
        command = ["open", "-a", target]
        if arguments:
            command += ["--args", *arguments]
        subprocess.Popen(command, close_fds=True)
        return target
    found = shutil.which(target)
    if not found:
        raise FileNotFoundError(f"No application named '{target}' was found on this system.")
    subprocess.Popen(
        [found, *arguments],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    return target


def register(registry: ToolRegistry) -> None:
    @registry.tool(
        name="open_application",
        description=(
            "Launch a desktop application by name (for example 'VS Code', 'Chrome', 'Notepad'). "
            "Optional arguments are passed to it, e.g. a project folder for VS Code."
        ),
        parameters={
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
            },
            "required": ["name"],
        },
        risk=Risk.MODERATE,
        category="desktop",
        assess=assess_launch,
        summarize=lambda a: "Open " + " ".join([a.get("name", ""), *a.get("arguments", [])]),
    )
    async def open_application(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            target = launch(args["name"], list(args.get("arguments") or []))
        except (OSError, ValueError) as exc:
            return ToolResult(f"Could not open {args['name']}: {exc}", is_error=True)
        return ToolResult(f"Launched {target}.")

    @registry.tool(
        name="open_url",
        description=(
            "Open a web page in the user's default browser. To show the user search results, "
            "open a search URL such as https://www.google.com/search?q=..."
        ),
        parameters={
            "properties": {"url": {"type": "string", "description": "http(s) URL"}},
            "required": ["url"],
        },
        risk=Risk.MODERATE,
        category="desktop",
        summarize=lambda a: f"Open {a.get('url', '')} in the browser",
    )
    async def open_url(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = args["url"].strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return ToolResult("Only http and https URLs can be opened.", is_error=True)
        if not webbrowser.open(url, new=2):
            return ToolResult("No browser is available to open the page.", is_error=True)
        return ToolResult(f"Opened {url} in the browser.")
