"""USB serial radio discovery from sysfs and /dev/serial/by-id."""

from __future__ import annotations

import os
from pathlib import Path

from services.radio.contracts import UsbSerialDevice

TTY_PREFIXES = ("ttyACM", "ttyUSB")


def _read(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    return value or None


def _usb_attrs(sys_tty: Path) -> dict[str, str | None]:
    """Walk up from /sys/class/tty/<name>/device to the USB device directory."""
    try:
        node = (sys_tty / "device").resolve()
    except OSError:
        return {}
    for candidate in (node, *node.parents):
        if (candidate / "idVendor").exists():
            return {
                "vendor_id": _read(candidate / "idVendor"),
                "product_id": _read(candidate / "idProduct"),
                "serial_number": _read(candidate / "serial"),
                "manufacturer": _read(candidate / "manufacturer"),
                "product": _read(candidate / "product"),
            }
        if candidate == candidate.parent:
            break
    return {}


def _by_id_map(dev_root: Path) -> dict[str, str]:
    """Map tty name to its stable /dev/serial/by-id path."""
    by_id = dev_root / "serial" / "by-id"
    result: dict[str, str] = {}
    if not by_id.is_dir():
        return result
    for link in sorted(by_id.iterdir()):
        try:
            target = os.readlink(link)
        except OSError:
            continue
        result[Path(target).name] = str(Path("/dev/serial/by-id") / link.name)
    return result


def discover(sys_root: str | Path = "/sys", dev_root: str | Path = "/dev") -> list[UsbSerialDevice]:
    """Return USB serial devices, sorted by path. Read-only; opens nothing."""
    sys_root = Path(sys_root)
    dev_root = Path(dev_root)
    tty_dir = sys_root / "class" / "tty"
    if not tty_dir.is_dir():
        return []
    by_id = _by_id_map(dev_root)
    devices = []
    for entry in sorted(tty_dir.iterdir()):
        if not entry.name.startswith(TTY_PREFIXES):
            continue
        attrs = _usb_attrs(entry)
        devices.append(
            UsbSerialDevice(
                path=f"/dev/{entry.name}",
                stable_path=by_id.get(entry.name),
                **attrs,
            )
        )
    return devices
