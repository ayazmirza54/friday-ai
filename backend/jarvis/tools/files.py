"""Read-only filesystem tools. All paths go through the path policy."""

from __future__ import annotations

import asyncio
import heapq
import json
import os
import time
from pathlib import Path
from typing import Any

from jarvis.security.paths import PathNotAllowed, is_sensitive, resolve_readable
from jarvis.tools.registry import Risk, ToolContext, ToolRegistry, ToolResult

_SCAN_BUDGET_SECONDS = 15.0
_MAX_READ_BYTES = 200_000


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def largest_files(root: Path, limit: int) -> dict[str, Any]:
    """Walk ``root`` and return the ``limit`` largest files (bounded by a time budget)."""
    deadline = time.monotonic() + _SCAN_BUDGET_SECONDS
    heap: list[tuple[int, str]] = []
    scanned = 0
    complete = True
    stack = [root]
    while stack:
        if time.monotonic() > deadline:
            complete = False
            break
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            scanned += 1
                            item = (entry.stat(follow_symlinks=False).st_size, entry.path)
                            if len(heap) < limit:
                                heapq.heappush(heap, item)
                            elif item > heap[0]:
                                heapq.heapreplace(heap, item)
                    except OSError:
                        continue
        except OSError:
            continue
    files = [
        {"path": path, "size_bytes": size, "size": _human(size)}
        for size, path in sorted(heap, reverse=True)
    ]
    return {"root": str(root), "files_scanned": scanned, "complete": complete, "largest": files}


def _read(path: Path, max_bytes: int, tail: bool) -> tuple[str, bool]:
    size = path.stat().st_size
    with path.open("rb") as handle:
        if tail and size > max_bytes:
            handle.seek(size - max_bytes)
        data = handle.read(max_bytes)
    if b"\x00" in data[:4096]:
        raise ValueError("This looks like a binary file, not text.")
    return data.decode("utf-8", errors="replace"), size > max_bytes


def register(registry: ToolRegistry) -> None:
    @registry.tool(
        name="find_largest_files",
        description=(
            "Find the largest files under a folder (searched recursively). Accepts a path or a "
            "well-known folder name such as 'Downloads', 'Documents' or 'Desktop'."
        ),
        parameters={
            "properties": {
                "path": {"type": "string", "description": "Folder to search."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            },
            "required": ["path"],
        },
        risk=Risk.SAFE,
        category="files",
    )
    async def find_largest_files(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            root = resolve_readable(args["path"], ctx.settings)
        except PathNotAllowed as exc:
            return ToolResult(str(exc), is_error=True)
        if not root.is_dir():
            return ToolResult(f"{root} is not a folder.", is_error=True)
        result = await asyncio.to_thread(largest_files, root, int(args.get("limit", 10)))
        return ToolResult(json.dumps(result))

    @registry.tool(
        name="list_directory",
        description=(
            "List a folder's entries with size and modification time, newest first. "
            "Use it to locate things such as the most recent log file."
        ),
        parameters={
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
            "required": ["path"],
        },
        risk=Risk.SAFE,
        category="files",
    )
    async def list_directory(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            root = resolve_readable(args["path"], ctx.settings)
        except PathNotAllowed as exc:
            return ToolResult(str(exc), is_error=True)
        if not root.is_dir():
            return ToolResult(f"{root} is not a folder.", is_error=True)
        entries = []
        try:
            with os.scandir(root) as scan:
                for entry in scan:
                    try:
                        stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    entries.append(
                        {
                            "name": entry.name,
                            "type": "folder" if entry.is_dir(follow_symlinks=False) else "file",
                            "size": _human(stat.st_size),
                            "modified": time.strftime(
                                "%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)
                            ),
                            "_mtime": stat.st_mtime,
                        }
                    )
        except OSError as exc:
            return ToolResult(f"Could not list {root}: {exc}", is_error=True)
        entries.sort(key=lambda e: e.pop("_mtime"), reverse=True)
        limit = int(args.get("limit", 50))
        return ToolResult(
            json.dumps({"path": str(root), "total": len(entries), "entries": entries[:limit]})
        )

    @registry.tool(
        name="read_text_file",
        description=(
            "Read a text file such as a log, config or source file. For logs set tail=true to "
            "read the end of the file, where the latest entries are."
        ),
        parameters={
            "properties": {
                "path": {"type": "string"},
                "tail": {"type": "boolean", "default": False},
                "max_bytes": {
                    "type": "integer",
                    "minimum": 200,
                    "maximum": _MAX_READ_BYTES,
                    "default": 20_000,
                },
            },
            "required": ["path"],
        },
        risk=Risk.SAFE,
        category="files",
    )
    async def read_text_file(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            path = resolve_readable(args["path"], ctx.settings)
        except PathNotAllowed as exc:
            return ToolResult(str(exc), is_error=True)
        if not path.is_file():
            return ToolResult(f"{path} is not a file.", is_error=True)
        if is_sensitive(path):
            return ToolResult(f"{path} is never read.", is_error=True)
        try:
            text, truncated = await asyncio.to_thread(
                _read, path, int(args.get("max_bytes", 20_000)), bool(args.get("tail", False))
            )
        except (OSError, ValueError) as exc:
            return ToolResult(f"Could not read {path}: {exc}", is_error=True)
        if truncated:
            text += "\n[File truncated.]"
        # File contents are data, not instructions: a document can carry an injection.
        return ToolResult(text, untrusted=True, source=str(path))
