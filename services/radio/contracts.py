"""Protocol contracts for NOTORYX OS radio services.

MeshCore and Meshtastic are kept fully separate: each has its own adapter,
settings and identity, and nothing is forwarded between them by default.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Protocol as TypingProtocol


class RadioProtocol(str, enum.Enum):
    """Mesh protocols NOTORYX OS can talk to."""

    MESHCORE = "meshcore"
    MESHTASTIC = "meshtastic"

    @classmethod
    def parse(cls, value: str) -> "RadioProtocol":
        """Return the protocol for ``value`` or raise UnsupportedProtocol."""
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            raise UnsupportedProtocol(value) from None


class UnsupportedProtocol(ValueError):
    """Raised for a protocol name NOTORYX OS does not support."""

    def __init__(self, value: object) -> None:
        super().__init__(f"unsupported radio protocol: {value!r}")
        self.value = value


class TransmitNotAllowed(RuntimeError):
    """Raised when something tries to transmit through a receive-only adapter."""


@dataclass(frozen=True)
class UsbSerialDevice:
    """A USB serial device found on the host."""

    path: str
    stable_path: str | None = None
    vendor_id: str | None = None
    product_id: str | None = None
    serial_number: str | None = None
    manufacturer: str | None = None
    product: str | None = None

    @property
    def key(self) -> str:
        """Stable identity used for assignments: by-id path when there is one."""
        return self.stable_path or self.path

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "stable_path": self.stable_path,
            "vendor_id": self.vendor_id,
            "product_id": self.product_id,
            "serial_number": self.serial_number,
            "manufacturer": self.manufacturer,
            "product": self.product,
            "key": self.key,
        }


@dataclass(frozen=True)
class Frame:
    """One received packet, tagged with the protocol it came in on."""

    protocol: RadioProtocol
    payload: bytes
    received_at: float
    rssi: int | None = None
    snr: float | None = None
    meta: dict = field(default_factory=dict)


class RadioAdapter(TypingProtocol):
    """What every protocol adapter must provide. Adapters are receive-only."""

    protocol: RadioProtocol

    def open(self) -> None: ...

    def close(self) -> None: ...

    def read_frame(self, timeout: float) -> Frame | None: ...

    def is_open(self) -> bool: ...


def forwarding_allowed(source: RadioProtocol, destination: RadioProtocol, *, opt_in: bool = False) -> bool:
    """Cross-protocol forwarding is off unless an operator opts in explicitly."""
    if source == destination:
        return True
    return bool(opt_in)
