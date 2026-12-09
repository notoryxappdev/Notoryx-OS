import os
from pathlib import Path

import pytest


@pytest.fixture
def fake_host(tmp_path: Path):
    """Build a fake /sys and /dev tree with two USB radios and one non-USB tty."""
    sys_root = tmp_path / "sys"
    dev_root = tmp_path / "dev"
    tty = sys_root / "class" / "tty"
    tty.mkdir(parents=True)
    (dev_root / "serial" / "by-id").mkdir(parents=True)

    def usb_radio(name, vid, pid, serial, product, by_id):
        usb = sys_root / "devices" / "usb1" / f"1-{name}"
        iface = usb / f"1-{name}:1.0"
        iface.mkdir(parents=True)
        (usb / "idVendor").write_text(vid + "\n")
        (usb / "idProduct").write_text(pid + "\n")
        (usb / "serial").write_text(serial + "\n")
        (usb / "manufacturer").write_text("Example\n")
        (usb / "product").write_text(product + "\n")
        node = tty / name
        node.mkdir()
        os.symlink(iface, node / "device")
        if by_id:
            os.symlink(f"../../{name}", dev_root / "serial" / "by-id" / by_id)

    usb_radio("ttyACM0", "239a", "8029", "AAAA0001", "Test Board A", "usb-Example_Test_Board_A_AAAA0001-if00")
    usb_radio("ttyUSB0", "10c4", "ea60", "BBBB0002", "Test Board B", None)
    (tty / "ttyS0").mkdir()  # built-in UART, must be ignored
    return sys_root, dev_root
