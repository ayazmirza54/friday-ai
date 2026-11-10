"""Shell execution: PowerShell, cmd, WSL and bash.

Every command is classified by :func:`jarvis.security.commands.assess_command`
before the permission policy decides whether it runs, asks or is refused.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from jarvis.security.commands import assess_command
from jarvis.security.paths import expand_path
from jarvis.tools.registry import Risk, ToolContext, ToolRegistry, ToolResult

_MAX_OUTPUT_CHARS = 12_000
_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")


def default_shell() -> str:
    return "powershell" if sys.platform == "win32" else "bash"


def build_argv(command: str, shell: str) -> list[str]:
    if shell == "powershell":
        exe = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
        return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
    if shell == "cmd":
        return ["cmd.exe", "/d", "/s", "/c", command]
    if shell == "wsl":
        return ["wsl.exe", "--", "bash", "-lc", command]
    if shell == "bash":
        return [shutil.which("bash") or "/bin/bash", "-lc", command]
    raise ValueError(f"Unknown shell: {shell}")


def child_environment() -> dict[str, str]:
    """The parent environment minus anything that looks like a credential."""
    return {
        k: v
        for k, v in os.environ.items()
        if not any(marker in k.upper() for marker in _SECRET_MARKERS)
    }


def _clip(text: str) -> str:
    if len(text) <= _MAX_OUTPUT_CHARS:
        return text
    half = _MAX_OUTPUT_CHARS // 2
    omitted = len(text) - _MAX_OUTPUT_CHARS
    return f"{text[:half]}\n... [{omitted} characters omitted] ...\n{text[-half:]}"


async def run(command: str, shell: str, cwd: Path | None, timeout: float) -> ToolResult:
    try:
        argv = build_argv(command, shell)
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
            env=child_environment(),
        )
    except NotImplementedError:
        # Event loops without subprocess support (Windows selector loop).
        return await asyncio.to_thread(_run_blocking, command, shell, cwd, timeout)
    except (OSError, ValueError) as exc:
        return ToolResult(f"Could not start {shell}: {exc}", is_error=True)
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError:
        process.kill()
        await process.wait()
        return ToolResult(f"Command timed out after {timeout:.0f} seconds.", is_error=True)
    except asyncio.CancelledError:
        process.kill()
        raise
    return _format(process.returncode, stdout, stderr)


def _format(returncode: int | None, stdout: bytes, stderr: bytes) -> ToolResult:
    out = stdout.decode("utf-8", errors="replace").strip()
    err = stderr.decode("utf-8", errors="replace").strip()
    parts = [f"exit code: {returncode}"]
    if out:
        parts.append(f"stdout:\n{_clip(out)}")
    if err:
        parts.append(f"stderr:\n{_clip(err)}")
    return ToolResult("\n".join(parts), is_error=returncode != 0)


def _run_blocking(command: str, shell: str, cwd: Path | None, timeout: float) -> ToolResult:
    try:
        done = subprocess.run(
            build_argv(command, shell),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            cwd=str(cwd) if cwd else None,
            env=child_environment(),
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(f"Command timed out after {timeout:.0f} seconds.", is_error=True)
    except (OSError, ValueError) as exc:
        return ToolResult(f"Could not start {shell}: {exc}", is_error=True)
    return _format(done.returncode, done.stdout, done.stderr)


def register(registry: ToolRegistry) -> None:
    @registry.tool(
        name="run_command",
        description=(
            "Run a shell command on the user's computer and return its output. Shells: "
            "'powershell' (Windows default), 'cmd', 'wsl' (Linux commands inside WSL2) or 'bash'. "
            "Prefer a dedicated tool when one exists. Commands that change anything are shown "
            "to the user for approval first, so send one clear command at a time."
        ),
        parameters={
            "properties": {
                "command": {"type": "string", "minLength": 1},
                "shell": {"type": "string", "enum": ["powershell", "cmd", "wsl", "bash"]},
                "cwd": {"type": "string", "description": "Working directory."},
                "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600},
            },
            "required": ["command"],
        },
        risk=Risk.HIGH,
        category="shell",
        assess=lambda a: assess_command(str(a.get("command", ""))),
        summarize=lambda a: f"[{a.get('shell') or default_shell()}] {a.get('command', '')}",
    )
    async def run_command(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        cwd = None
        if args.get("cwd"):
            cwd = expand_path(args["cwd"])
            if not cwd.is_dir():
                return ToolResult(f"Working directory {cwd} does not exist.", is_error=True)
        timeout = float(args.get("timeout_seconds") or ctx.settings.command_timeout_seconds)
        return await run(args["command"], args.get("shell") or default_shell(), cwd, timeout)
