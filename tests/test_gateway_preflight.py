import json
import os
from pathlib import Path

import pytest

from services.gateway import preflight

REPO = Path(__file__).resolve().parents[1]


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def assignments(tmp_path: Path, devices: dict[str, str]) -> Path:
    return write(tmp_path / "assign.json", json.dumps({"schema": 1, "devices": devices}))


def settings(tmp_path: Path, adapters: str) -> Path:
    return write(tmp_path / "gateway.toml", "[gateway]\nallowed_protocols = [\"meshcore\"]\n" + adapters)


SERIAL = '[adapters.meshcore]\ntransport = "serial"\nport = "{port}"\nnode_id = "g"\n'


def test_shipped_settings_have_no_radios(tmp_path):
    problems = preflight.check(REPO / "config" / "gateway.toml", tmp_path / "none.json")
    assert len(problems) == 1 and "no radios configured" in problems[0]


def test_free_serial_port_passes(tmp_path):
    cfg = settings(tmp_path, SERIAL.format(port="/dev/ttyUSB0"))
    assert preflight.check(cfg, assignments(tmp_path, {"/dev/ttyACM0": "meshtastic"})) == []


def test_missing_assignments_file_is_fine(tmp_path):
    cfg = settings(tmp_path, SERIAL.format(port="/dev/ttyUSB0"))
    assert preflight.check(cfg, tmp_path / "missing.json") == []


def test_port_assigned_to_radio_service_is_refused(tmp_path):
    cfg = settings(tmp_path, SERIAL.format(port="/dev/ttyUSB0"))
    problems = preflight.check(cfg, assignments(tmp_path, {"/dev/ttyUSB0": "meshcore"}))
    assert len(problems) == 1
    assert "assigned to notoryx-radio" in problems[0]
    assert "notoryx-radio-assign clear /dev/ttyUSB0" in problems[0]


def test_by_id_link_and_plain_name_are_the_same_radio(tmp_path):
    dev = tmp_path / "dev"
    (dev / "serial" / "by-id").mkdir(parents=True)
    (dev / "ttyACM0").write_text("")
    link = dev / "serial" / "by-id" / "usb-Example-if00"
    os.symlink("../../ttyACM0", link)
    cfg = settings(tmp_path, SERIAL.format(port="/dev/serial/by-id/usb-Example-if00"))
    fake = {"/dev/serial/by-id/usb-Example-if00": str(link), "/dev/ttyACM0": str(dev / "ttyACM0")}
    problems = preflight.check(cfg, assignments(tmp_path, {"/dev/ttyACM0": "meshtastic"}),
                               resolve=lambda p: os.path.realpath(fake.get(p, p)))
    assert len(problems) == 1 and "/dev/ttyACM0" in problems[0]


def test_two_adapters_on_one_port_are_refused(tmp_path):
    two = SERIAL.format(port="/dev/ttyUSB0") + (
        '[adapters.meshtastic]\ntransport = "serial"\nport = "/dev/ttyUSB0"\nnode_id = "g"\n')
    problems = preflight.check(settings(tmp_path, two), tmp_path / "none.json")
    assert len(problems) == 1 and "same radio" in problems[0]


def test_bluetooth_is_refused(tmp_path):
    cfg = settings(tmp_path, '[adapters.meshcore]\ntransport = "ble"\naddress = "AA:BB"\nnode_id = "g"\n')
    problems = preflight.check(cfg, tmp_path / "none.json")
    assert len(problems) == 1 and "Bluetooth" in problems[0]


def test_tcp_radio_needs_no_port_check(tmp_path):
    cfg = settings(tmp_path, '[adapters.meshtastic]\ntransport = "tcp"\nhost = "192.168.1.50"\nnode_id = "g"\n')
    assert preflight.check(cfg, tmp_path / "none.json") == []


@pytest.mark.parametrize("text, expect", [
    ("not toml [", "cannot be read"),
    ("adapters = 3\n", "must be a table"),
    ('[adapters.meshcore]\ntransport = "serial"\nport = "COM3"\nnode_id = "g"\n', "must be a /dev path"),
])
def test_bad_settings(tmp_path, text, expect):
    problems = preflight.check(write(tmp_path / "g.toml", text), tmp_path / "none.json")
    assert problems and expect in problems[0]


def test_missing_settings_file(tmp_path):
    assert "does not exist" in preflight.check(tmp_path / "nope.toml", tmp_path / "none.json")[0]


def test_unreadable_assignments_are_reported(tmp_path):
    cfg = settings(tmp_path, SERIAL.format(port="/dev/ttyUSB0"))
    bad = write(tmp_path / "assign.json", json.dumps({"schema": 99, "devices": {}}))
    assert "cannot read radio assignments" in preflight.check(cfg, bad)[0]


def test_main_exit_codes(tmp_path, capsys):
    good = settings(tmp_path, SERIAL.format(port="/dev/ttyUSB0"))
    assert preflight.main([str(good), "--assignments", str(tmp_path / "none.json")]) == 0
    assert "preflight ok" in capsys.readouterr().out
    assert preflight.main([str(REPO / "config" / "gateway.toml"), "--assignments", str(tmp_path / "none.json")]) == 2
    assert "no radios configured" in capsys.readouterr().err
