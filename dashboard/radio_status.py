"""Read-only radio inventory: discovered USB devices joined with assignments."""

from __future__ import annotations

import json
import time
from pathlib import Path

from services.radio.discover import discover
from services.radio.settings import AssignmentError, Assignments


STALE_AFTER = 15.0


def _summary(radio: dict) -> dict:
    recent = radio.get("recent") or []
    signal = next((r for r in reversed(recent) if "rssi" in r or "snr" in r), {})
    return {
        "state": radio.get("state"),
        "frames": radio.get("frames", 0),
        "last_frame_at": radio.get("last_frame_at"),
        "last_rssi": signal.get("rssi"),
        "last_snr": signal.get("snr"),
        "kinds": radio.get("kinds") or {},
        "device": radio.get("device") or {},
        "last_error": radio.get("last_error"),
    }


def live_status(path: str | Path = "/run/notoryx-radio/status.json", now: float | None = None) -> dict:
    """Read the radio service snapshot. Stale when the service stopped writing it."""
    now = time.time() if now is None else now
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"running": False, "stale": False, "updated_at": None, "radios": {}, "error": None}
    except (OSError, ValueError) as exc:
        return {"running": False, "stale": False, "updated_at": None, "radios": {},
                "error": f"could not read radio status: {exc}"}
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        return {"running": False, "stale": False, "updated_at": None, "radios": {},
                "error": "unknown radio status schema"}
    updated = doc.get("updated_at")
    stale = not isinstance(updated, (int, float)) or now - updated > STALE_AFTER
    radios = {r["key"]: _summary(r) for r in doc.get("radios", []) if isinstance(r, dict) and r.get("key")}
    return {"running": not stale, "stale": stale, "updated_at": updated, "radios": radios, "error": None}


def inventory(sys_root: str | Path = "/sys", dev_root: str | Path = "/dev",
              assignments_path: str | Path = "/var/lib/notoryx/radio-assignments.json",
              status_path: str | Path = "/run/notoryx-radio/status.json", now: float | None = None) -> dict:
    error = None
    try:
        assigned = Assignments(assignments_path).as_dict()
    except (AssignmentError, ValueError, OSError) as exc:
        assigned, error = {}, f"could not read assignments: {exc}"
    live = live_status(status_path, now)
    by_key = live["radios"] if live["running"] else {}
    devices = []
    seen = set()
    for dev in discover(sys_root, dev_root):
        item = dev.to_dict()
        item["protocol"] = assigned.get(dev.key) or assigned.get(dev.path)
        item["connected"] = True
        item["live"] = by_key.get(dev.key) or by_key.get(dev.path)
        seen.update({dev.key, dev.path})
        devices.append(item)
    missing = [{"key": key, "protocol": proto, "connected": False, "live": by_key.get(key)}
               for key, proto in assigned.items() if key not in seen]
    service = {k: live[k] for k in ("running", "stale", "updated_at", "error")}
    return {"devices": devices, "assigned_but_missing": missing, "service": service, "error": error}
