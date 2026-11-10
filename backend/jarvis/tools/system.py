"""System telemetry and process inspection (psutil)."""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from typing import Any

import psutil

from jarvis.tools.registry import Risk, ToolContext, ToolRegistry

_GB = 1024**3


class TelemetrySampler:
    """Computes rates (network, CPU) between successive samples."""

    def __init__(self) -> None:
        psutil.cpu_percent(interval=None)  # prime: the first reading is meaningless
        self._last_net = psutil.net_io_counters()
        self._last_time = time.monotonic()

    def sample(self) -> dict[str, Any]:
        now = time.monotonic()
        net = psutil.net_io_counters()
        elapsed = max(now - self._last_time, 1e-3)
        up = max(net.bytes_sent - self._last_net.bytes_sent, 0) / elapsed
        down = max(net.bytes_recv - self._last_net.bytes_recv, 0) / elapsed
        self._last_net, self._last_time = net, now

        memory = psutil.virtual_memory()
        root = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
        disk = psutil.disk_usage(root)
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        return {
            "timestamp": time.time(),
            "cpu": {
                "percent": psutil.cpu_percent(interval=None),
                "per_core": psutil.cpu_percent(interval=None, percpu=True),
                "cores": psutil.cpu_count(logical=True),
            },
            "memory": {
                "percent": memory.percent,
                "used_gb": round(memory.used / _GB, 2),
                "total_gb": round(memory.total / _GB, 2),
            },
            "disk": {
                "mount": root,
                "percent": disk.percent,
                "used_gb": round(disk.used / _GB, 1),
                "total_gb": round(disk.total / _GB, 1),
            },
            "network": {"up_bps": round(up), "down_bps": round(down)},
            "battery": (
                {"percent": round(battery.percent), "plugged": bool(battery.power_plugged)}
                if battery
                else None
            ),
            "uptime_seconds": round(time.time() - psutil.boot_time()),
            "process_count": len(psutil.pids()),
        }


def top_processes(sort_by: str = "cpu", limit: int = 8) -> list[dict[str, Any]]:
    rows = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        info = proc.info
        mem = info.get("memory_info")
        rows.append(
            {
                "pid": info["pid"],
                "name": info.get("name") or "?",
                "cpu_percent": round(info.get("cpu_percent") or 0.0, 1),
                "memory_mb": round(mem.rss / 1024**2, 1) if mem else 0.0,
            }
        )
    key = "memory_mb" if sort_by == "memory" else "cpu_percent"
    rows.sort(key=lambda r: r[key], reverse=True)
    return rows[:limit]


def register(registry: ToolRegistry, sampler: TelemetrySampler | None = None) -> None:
    sampler = sampler or TelemetrySampler()

    @registry.tool(
        name="system_stats",
        description=(
            "Current CPU, memory, disk, network, battery and uptime readings for this computer."
        ),
        parameters={"properties": {}},
        risk=Risk.SAFE,
        category="system",
    )
    async def system_stats(args: dict[str, Any], ctx: ToolContext) -> str:
        data = sampler.sample()
        data["platform"] = f"{platform.system()} {platform.release()}"
        data["cpu"].pop("per_core", None)
        return json.dumps(data)

    @registry.tool(
        name="list_processes",
        description="The processes using the most CPU or memory right now.",
        parameters={
            "properties": {
                "sort_by": {"type": "string", "enum": ["cpu", "memory"], "default": "cpu"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 8},
            }
        },
        risk=Risk.SAFE,
        category="system",
    )
    async def list_processes(args: dict[str, Any], ctx: ToolContext) -> str:
        return json.dumps(top_processes(args.get("sort_by", "cpu"), int(args.get("limit", 8))))
