"""Explicit protocol-to-device assignments, persisted as JSON.

A device is never given a protocol by guessing. The operator assigns it,
and each device can carry only one protocol.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from services.radio.contracts import RadioProtocol

DEFAULT_PATH = Path("/var/lib/notoryx/radio-assignments.json")
SCHEMA_VERSION = 1


class AssignmentError(ValueError):
    """Raised for an assignment that would break the rules."""


class Assignments:
    def __init__(self, path: str | Path = DEFAULT_PATH) -> None:
        self.path = Path(path)
        self._items: dict[str, RadioProtocol] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self._items = {}
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data.get("schema") != SCHEMA_VERSION:
            raise AssignmentError(f"unknown assignment schema: {data.get('schema')!r}")
        self._items = {key: RadioProtocol.parse(proto) for key, proto in data.get("devices", {}).items()}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": SCHEMA_VERSION,
            "devices": {key: proto.value for key, proto in sorted(self._items.items())},
        }
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".assign-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            # Not secret, and the unprivileged radio service and dashboard must read it.
            os.chmod(tmp, 0o644)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def assign(self, device_key: str, protocol: str | RadioProtocol) -> None:
        if not device_key or not device_key.startswith("/dev/"):
            raise AssignmentError(f"device key must be a /dev path: {device_key!r}")
        proto = protocol if isinstance(protocol, RadioProtocol) else RadioProtocol.parse(protocol)
        current = self._items.get(device_key)
        if current is not None and current != proto:
            raise AssignmentError(
                f"{device_key} is already assigned to {current.value}; unassign it first"
            )
        self._items[device_key] = proto

    def unassign(self, device_key: str) -> bool:
        return self._items.pop(device_key, None) is not None

    def protocol_for(self, device_key: str) -> RadioProtocol | None:
        return self._items.get(device_key)

    def devices_for(self, protocol: RadioProtocol) -> list[str]:
        return sorted(k for k, v in self._items.items() if v == protocol)

    def as_dict(self) -> dict[str, str]:
        return {k: v.value for k, v in sorted(self._items.items())}
