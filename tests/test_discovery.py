from services.radio.discover import discover


def test_finds_usb_serial_devices_only(fake_host):
    sys_root, dev_root = fake_host
    devices = discover(sys_root, dev_root)
    assert [d.path for d in devices] == ["/dev/ttyACM0", "/dev/ttyUSB0"]


def test_reads_usb_attributes_and_stable_path(fake_host):
    sys_root, dev_root = fake_host
    acm, usb = discover(sys_root, dev_root)
    assert acm.vendor_id == "239a" and acm.product_id == "8029"
    assert acm.serial_number == "AAAA0001"
    assert acm.stable_path == "/dev/serial/by-id/usb-Example_Test_Board_A_AAAA0001-if00"
    assert acm.key == acm.stable_path
    assert usb.stable_path is None and usb.key == "/dev/ttyUSB0"


def test_missing_sysfs_returns_empty(tmp_path):
    assert discover(tmp_path / "nope", tmp_path / "dev") == []


def test_to_dict_is_json_ready(fake_host):
    import json

    sys_root, dev_root = fake_host
    json.dumps([d.to_dict() for d in discover(sys_root, dev_root)])
