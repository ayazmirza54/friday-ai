"""Assembles the built-in tools.

Each tool module exposes ``register(registry)``; plugins follow the same shape.
"""

from __future__ import annotations

from jarvis.tools import apps, files, memory_tools, shell, system, web
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.system import TelemetrySampler


def build_registry(sampler: TelemetrySampler | None = None) -> ToolRegistry:
    registry = ToolRegistry()
    system.register(registry, sampler)
    files.register(registry)
    apps.register(registry)
    shell.register(registry)
    web.register(registry)
    memory_tools.register(registry)
    return registry
