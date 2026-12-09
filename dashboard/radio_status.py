"""Read-only radio inventory: discovered USB devices joined with assignments."""

from __future__ import annotations

from pathlib import Path

from services.radio.discover import discover
from services.radio.settings import AssignmentError, Assignments


def inventory(sys_root: str | Path = "/sys", dev_root: str | Path = "/dev",
              assignments_path: str | Path = "/var/lib/notoryx/radio-assignments.json") -> dict:
    error = None
    try:
        assigned = Assignments(assignments_path).as_dict()
    except (AssignmentError, ValueError, OSError) as exc:
        assigned, error = {}, f"could not read assignments: {exc}"
    devices = []
    seen = set()
    for dev in discover(sys_root, dev_root):
        item = dev.to_dict()
        item["protocol"] = assigned.get(dev.key) or assigned.get(dev.path)
        item["connected"] = True
        seen.update({dev.key, dev.path})
        devices.append(item)
    missing = [{"key": key, "protocol": proto, "connected": False} for key, proto in assigned.items() if key not in seen]
    return {"devices": devices, "assigned_but_missing": missing, "error": error}
