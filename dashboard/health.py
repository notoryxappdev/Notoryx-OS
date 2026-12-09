"""System health readings from /proc and /sys. All read-only."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def load_average(proc: Path) -> list[float] | None:
    raw = _read(proc / "loadavg")
    if not raw:
        return None
    try:
        return [float(x) for x in raw.split()[:3]]
    except ValueError:
        return None


def memory(proc: Path) -> dict | None:
    raw = _read(proc / "meminfo")
    if not raw:
        return None
    values = {}
    for line in raw.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0]) * 1024
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if total is None or available is None:
        return None
    return {"total_bytes": total, "available_bytes": available, "used_percent": round(100 * (total - available) / total, 1)}


def uptime_seconds(proc: Path) -> float | None:
    raw = _read(proc / "uptime")
    try:
        return float(raw.split()[0]) if raw else None
    except ValueError:
        return None


def cpu_temperature(sys_root: Path) -> float | None:
    raw = _read(sys_root / "class" / "thermal" / "thermal_zone0" / "temp")
    try:
        return round(int(raw) / 1000, 1) if raw else None
    except ValueError:
        return None


def disk(path: str) -> dict | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {"total_bytes": usage.total, "free_bytes": usage.free, "used_percent": round(100 * usage.used / usage.total, 1)}


def snapshot(proc_root: str | Path = "/proc", sys_root: str | Path = "/sys", disk_path: str = "/") -> dict:
    proc = Path(proc_root)
    return {
        "hostname": os.uname().nodename,
        "uptime_seconds": uptime_seconds(proc),
        "load_average": load_average(proc),
        "cpu_count": os.cpu_count(),
        "memory": memory(proc),
        "disk": disk(disk_path),
        "cpu_temperature_c": cpu_temperature(Path(sys_root)),
    }
