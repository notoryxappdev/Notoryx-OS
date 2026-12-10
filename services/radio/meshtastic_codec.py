"""Meshtastic serial framing and a small read-only FromRadio decoder.

Stream format: 0x94 0xC3, a 16-bit big-endian length, then a protobuf message
(ToRadio from the host, FromRadio from the device). Bytes outside frames are
the device's debug log.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from services.radio import protobuf_lite as pb

START1, START2 = 0x94, 0xC3
MAX_PAYLOAD = 512

FROM_RADIO_KINDS = {
    2: "packet",
    3: "my_info",
    4: "node_info",
    5: "config",
    6: "log_record",
    7: "config_complete_id",
    8: "rebooted",
    9: "module_config",
    10: "channel",
    11: "queue_status",
    12: "xmodem_packet",
    13: "metadata",
    14: "mqtt_client_proxy_message",
    15: "file_info",
    16: "client_notification",
    17: "deviceui_config",
}


def encode_frame(payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too large for a Meshtastic frame")
    return bytes([START1, START2, len(payload) >> 8, len(payload) & 0xFF]) + payload


def want_config(config_id: int) -> bytes:
    """ToRadio{want_config_id}: asks the device for its local config. Nothing goes on air."""
    if not 0 < config_id < 2**32:
        raise ValueError("config_id must be a positive 32-bit value")
    return encode_frame(b"\x18" + pb.encode_varint(config_id))


class StreamDecoder:
    """Splits a byte stream into Meshtastic frames and debug log text."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._log = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self._buf.extend(data)
        frames = []
        while True:
            start = self._find_start()
            if start < 0:
                # Keep a trailing 0x94 that may begin the next frame.
                keep = 1 if self._buf[-1:] == bytes([START1]) else 0
                self._log.extend(self._buf[:len(self._buf) - keep])
                del self._buf[:len(self._buf) - keep]
                break
            self._log.extend(self._buf[:start])
            del self._buf[:start]
            if len(self._buf) < 4:
                break
            length = (self._buf[2] << 8) | self._buf[3]
            if length > MAX_PAYLOAD:
                # Not a real header: treat the first byte as log text and resync.
                self._log.append(self._buf[0])
                del self._buf[:1]
                continue
            if len(self._buf) < 4 + length:
                break
            frames.append(bytes(self._buf[4:4 + length]))
            del self._buf[:4 + length]
        return frames

    def _find_start(self) -> int:
        i = self._buf.find(bytes([START1, START2]))
        return i

    def take_log_lines(self) -> list[str]:
        """Return complete debug log lines received outside frames."""
        if b"\n" not in self._log:
            if len(self._log) > 4096:
                del self._log[:-1024]
            return []
        *lines, rest = bytes(self._log).split(b"\n")
        self._log = bytearray(rest)
        return [ln.decode("utf-8", "replace").rstrip("\r") for ln in lines if ln.strip()]


@dataclass
class Decoded:
    kind: str
    rssi: int | None = None
    snr: float | None = None
    info: dict = field(default_factory=dict)


def _mesh_packet(buf: bytes) -> Decoded:
    out = Decoded("packet")
    for number, wire, value in pb.fields(buf):
        if number == 1 and wire == 5:
            out.info["from"] = f"!{pb.fixed32(value):08x}"
        elif number == 2 and wire == 5:
            out.info["to"] = f"!{pb.fixed32(value):08x}"
        elif number == 3 and wire == 0:
            out.info["channel"] = value
        elif number == 4 and wire == 2:
            for n2, w2, v2 in pb.fields(value):
                if n2 == 1 and w2 == 0:
                    out.info["portnum"] = v2
                elif n2 == 2 and w2 == 2:
                    out.info["payload_bytes"] = len(v2)
        elif number == 5 and wire == 2:
            out.info["encrypted"] = True
            out.info["payload_bytes"] = len(value)
        elif number == 6 and wire == 5:
            out.info["id"] = pb.fixed32(value)
        elif number == 8 and wire == 5:
            out.snr = round(pb.float32(value), 2)
        elif number == 9 and wire == 0:
            out.info["hop_limit"] = value
        elif number == 12 and wire == 0:
            out.rssi = pb.as_int32(value)
    return out


def decode_from_radio(payload: bytes) -> Decoded:
    """Name the FromRadio variant and pull out signal fields from packets."""
    try:
        items = pb.fields(payload)
    except pb.DecodeError as exc:
        return Decoded("invalid", info={"error": str(exc)})
    for number, wire, value in items:
        if number == 1:
            continue
        kind = FROM_RADIO_KINDS.get(number, f"field_{number}")
        if kind == "packet" and wire == 2:
            try:
                return _mesh_packet(value)
            except pb.DecodeError as exc:
                return Decoded("packet", info={"error": str(exc)})
        if kind == "config_complete_id" and wire == 0:
            return Decoded(kind, info={"config_id": value})
        if kind == "my_info" and wire == 2:
            info = {}
            for n2, w2, v2 in pb.fields(value):
                if n2 == 1 and w2 == 0:
                    info["my_node_num"] = f"!{v2:08x}"
            return Decoded(kind, info=info)
        return Decoded(kind)
    return Decoded("empty")
