import os
import pty
import struct

import pytest

from services.radio import meshcore_codec as mc
from services.radio import meshtastic_codec as mt
from services.radio import protobuf_lite as pb
from services.radio.serial_port import SerialPort


def field_bytes(number, wire, value):
    key = pb.encode_varint((number << 3) | wire)
    if wire == 0:
        return key + pb.encode_varint(value)
    if wire == 2:
        return key + pb.encode_varint(len(value)) + value
    if wire == 5:
        return key + value
    raise AssertionError(wire)


def mesh_packet(rssi=-97, snr=6.25):
    data = field_bytes(1, 0, 1) + field_bytes(2, 2, b"hello")
    return (field_bytes(1, 5, struct.pack("<I", 0x11223344))
            + field_bytes(2, 5, struct.pack("<I", 0xFFFFFFFF))
            + field_bytes(4, 2, data)
            + field_bytes(6, 5, struct.pack("<I", 42))
            + field_bytes(8, 5, struct.pack("<f", snr))
            + field_bytes(9, 0, 3)
            + field_bytes(12, 0, rssi))


# protobuf_lite

@pytest.mark.parametrize("value", [0, 1, 127, 128, 300, 2**32 - 1, 2**63])
def test_varint_round_trip(value):
    encoded = pb.encode_varint(value)
    assert pb.read_varint(encoded, 0) == (value, len(encoded))


def test_negative_int32_round_trip():
    value, _ = pb.read_varint(pb.encode_varint(-97), 0)
    assert pb.as_int32(value) == -97


@pytest.mark.parametrize("bad", [b"\x80", b"\x0a\x05ab", b"\x0d\x01", b"\x00\x01", b"\x0b"])
def test_bad_protobuf_rejected(bad):
    with pytest.raises(pb.DecodeError):
        pb.fields(bad)


# Meshtastic

def test_want_config_frame():
    frame = mt.want_config(0x1234)
    assert frame[:2] == b"\x94\xc3"
    assert frame[4:] == b"\x18" + pb.encode_varint(0x1234)
    assert (frame[2] << 8 | frame[3]) == len(frame) - 4


@pytest.mark.parametrize("bad", [0, 2**32])
def test_want_config_bounds(bad):
    with pytest.raises(ValueError):
        mt.want_config(bad)


def test_meshtastic_stream_split_across_reads_with_log_text():
    payload = field_bytes(2, 2, mesh_packet())
    stream = b"INFO boot ok\n" + mt.encode_frame(payload) + b"DEBUG x\n" + mt.encode_frame(b"\x38\x07")
    dec = mt.StreamDecoder()
    frames = []
    for i in range(len(stream)):
        frames += dec.feed(stream[i:i + 1])
    assert frames == [payload, b"\x38\x07"]
    assert dec.take_log_lines() == ["INFO boot ok", "DEBUG x"]


def test_meshtastic_oversized_header_resyncs():
    dec = mt.StreamDecoder()
    frames = dec.feed(b"\x94\xc3\xff\xff" + mt.encode_frame(b"\x38\x01"))
    assert frames == [b"\x38\x01"]


def test_meshtastic_packet_decoded():
    decoded = mt.decode_from_radio(field_bytes(1, 0, 9) + field_bytes(2, 2, mesh_packet()))
    assert decoded.kind == "packet"
    assert decoded.rssi == -97
    assert decoded.snr == 6.25
    assert decoded.info["from"] == "!11223344"
    assert decoded.info["to"] == "!ffffffff"
    assert decoded.info["portnum"] == 1
    assert decoded.info["payload_bytes"] == 5
    assert decoded.info["hop_limit"] == 3


def test_meshtastic_other_variants():
    assert mt.decode_from_radio(field_bytes(7, 0, 77)).info == {"config_id": 77}
    assert mt.decode_from_radio(field_bytes(3, 2, field_bytes(1, 0, 0xABCDEF01))).info == {"my_node_num": "!abcdef01"}
    assert mt.decode_from_radio(field_bytes(10, 2, b"")).kind == "channel"
    assert mt.decode_from_radio(b"\xff").kind == "invalid"
    assert mt.decode_from_radio(b"").kind == "empty"


# MeshCore

def test_meshcore_host_commands():
    assert mc.device_query() == b"<\x02\x00\x16\x03"
    start = mc.app_start("test app")
    assert start[:1] == b"<"
    assert struct.unpack("<H", start[1:3])[0] == len(start) - 3
    assert start[3] == mc.CMD_APP_START
    assert start[5:11] == bytes(6)
    assert start[11:] == b"test app"
    with pytest.raises(ValueError):
        mc.encode_frame(b"")


def test_meshcore_stream_skips_noise_and_splits():
    p1 = bytes([0x88, (-24) & 0xFF, (-110) & 0xFF]) + b"\x01\x02\x03"
    p2 = bytes([0x83])
    stream = b"noise" + b">" + struct.pack("<H", len(p1)) + p1 + b">" + struct.pack("<H", 1) + p2
    dec = mc.StreamDecoder()
    frames = []
    for i in range(0, len(stream), 3):
        frames += dec.feed(stream[i:i + 3])
    assert frames == [p1, p2]
    assert dec.skipped == 5


def test_meshcore_rx_log_signal():
    decoded = mc.decode(bytes([0x88, (-24) & 0xFF, (-110) & 0xFF, 1, 2, 3]))
    assert decoded.kind == "log_rx_data"
    assert decoded.snr == -6.0
    assert decoded.rssi == -110
    assert decoded.info["packet_bytes"] == 3


def test_meshcore_device_info():
    body = bytes([3, 100, 8]) + bytes(4) + b"01-Jan-2026\x00" + b"Example Board".ljust(40, b"\x00") + b"v1.0.0".ljust(20, b"\x00")
    decoded = mc.decode(bytes([0x0D]) + body)
    assert decoded.kind == "device_info"
    assert decoded.info == {"firmware_protocol": 3, "build_date": "01-Jan-2026",
                            "model": "Example Board", "version": "v1.0.0"}


def test_meshcore_self_info():
    body = bytes([1, 20, 22]) + bytes(range(32)) + bytes(22) + b"test-node\x00"
    decoded = mc.decode(bytes([0x05]) + body)
    assert decoded.info["public_key_prefix"] == "000102030405"
    assert decoded.info["name"] == "test-node"


def test_meshcore_unknown_code():
    assert mc.decode(b"\x7f").kind == "code_0x7f"


# Serial port

def test_serial_port_rejects_non_dev_paths():
    with pytest.raises(ValueError):
        SerialPort("/tmp/x")
    with pytest.raises(ValueError):
        SerialPort("/dev/ttyACM0", baud=1234)


def test_serial_port_over_pty():
    controller, device = pty.openpty()
    name = os.ttyname(device)
    if not name.startswith("/dev/"):
        pytest.skip("pty not under /dev")
    port = SerialPort(name)
    try:
        port.open()
        assert port.is_open()
        assert port.read(0.05) == b""
        os.write(controller, b"\x94\xc3\x00\x00")
        got = b""
        for _ in range(20):
            got += port.read(0.1)
            if len(got) >= 4:
                break
        assert got == b"\x94\xc3\x00\x00"
        port.write(b"<\x01\x00\x16")
        assert os.read(controller, 16) == b"<\x01\x00\x16"
    finally:
        port.close()
        os.close(controller)
        os.close(device)
    assert not port.is_open()
    with pytest.raises(ConnectionError):
        port.read(0)
