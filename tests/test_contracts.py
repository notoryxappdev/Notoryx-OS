import json

import pytest

from services.radio.contracts import RadioProtocol, UnsupportedProtocol, forwarding_allowed
from services.radio.settings import AssignmentError, Assignments


def test_parse_known_protocols():
    assert RadioProtocol.parse("MeshCore") is RadioProtocol.MESHCORE
    assert RadioProtocol.parse(" meshtastic ") is RadioProtocol.MESHTASTIC


@pytest.mark.parametrize("bad", ["", "lora", "aprs", "reticulum", None])
def test_unsupported_protocols_rejected(bad):
    with pytest.raises(UnsupportedProtocol):
        RadioProtocol.parse(bad)


def test_no_cross_protocol_forwarding_by_default():
    mc, mt = RadioProtocol.MESHCORE, RadioProtocol.MESHTASTIC
    assert forwarding_allowed(mc, mc)
    assert not forwarding_allowed(mc, mt)
    assert not forwarding_allowed(mt, mc)
    assert forwarding_allowed(mc, mt, opt_in=True)


def test_assignments_round_trip(tmp_path):
    path = tmp_path / "state" / "assign.json"
    a = Assignments(path)
    a.assign("/dev/serial/by-id/radio-a", "meshcore")
    a.assign("/dev/ttyUSB0", RadioProtocol.MESHTASTIC)
    a.save()
    b = Assignments(path)
    assert b.as_dict() == {"/dev/serial/by-id/radio-a": "meshcore", "/dev/ttyUSB0": "meshtastic"}
    assert b.devices_for(RadioProtocol.MESHCORE) == ["/dev/serial/by-id/radio-a"]
    assert json.loads(path.read_text())["schema"] == 1


def test_device_cannot_hold_two_protocols(tmp_path):
    a = Assignments(tmp_path / "a.json")
    a.assign("/dev/ttyACM0", "meshcore")
    a.assign("/dev/ttyACM0", "meshcore")  # same protocol again is fine
    with pytest.raises(AssignmentError):
        a.assign("/dev/ttyACM0", "meshtastic")
    assert a.unassign("/dev/ttyACM0")
    a.assign("/dev/ttyACM0", "meshtastic")


def test_assignment_rules(tmp_path):
    a = Assignments(tmp_path / "a.json")
    with pytest.raises(AssignmentError):
        a.assign("ttyACM0", "meshcore")
    with pytest.raises(UnsupportedProtocol):
        a.assign("/dev/ttyACM0", "lora")


def test_unknown_schema_rejected(tmp_path):
    path = tmp_path / "a.json"
    path.write_text('{"schema": 99, "devices": {}}')
    with pytest.raises(AssignmentError):
        Assignments(path)
