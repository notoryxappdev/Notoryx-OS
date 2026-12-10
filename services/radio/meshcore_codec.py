"""MeshCore companion serial framing and a small read-only decoder.

Host to device frames start with '<' (0x3C), device to host frames with '>'
(0x3E); both carry a 16-bit little-endian length and then the payload, whose
first byte is a command, response or push code.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

TO_DEVICE = 0x3C
FROM_DEVICE = 0x3E
MAX_PAYLOAD = 300

CMD_APP_START = 0x01
CMD_DEVICE_QUERY = 0x16

RESPONSE_KINDS = {
    0x00: "ok",
    0x01: "error",
    0x02: "contacts_start",
    0x03: "contact",
    0x04: "end_of_contacts",
    0x05: "self_info",
    0x06: "sent",
    0x07: "contact_msg",
    0x08: "channel_msg",
    0x09: "current_time",
    0x0A: "no_more_messages",
    0x0C: "battery_and_storage",
    0x0D: "device_info",
    0x10: "contact_msg_v3",
    0x11: "channel_msg_v3",
    0x12: "channel_info",
    0x80: "advert",
    0x81: "path_updated",
    0x82: "send_confirmed",
    0x83: "msg_waiting",
    0x84: "raw_data",
    0x85: "login_success",
    0x86: "login_fail",
    0x87: "status_response",
    0x88: "log_rx_data",
    0x89: "trace_data",
    0x8A: "new_advert",
    0x8B: "telemetry_response",
}


def encode_frame(payload: bytes) -> bytes:
    if not payload or len(payload) > MAX_PAYLOAD:
        raise ValueError("MeshCore payload must be 1 to 300 bytes")
    return bytes([TO_DEVICE]) + struct.pack("<H", len(payload)) + payload


def device_query(app_target_version: int = 3) -> bytes:
    """Ask the companion for its firmware details. Nothing goes on air."""
    return encode_frame(bytes([CMD_DEVICE_QUERY, app_target_version & 0xFF]))


def app_start(app_name: str = "NOTORYX OS", app_version: int = 1) -> bytes:
    """Register this host as the companion's app. Nothing goes on air."""
    name = app_name.encode("utf-8")[:32]
    return encode_frame(bytes([CMD_APP_START, app_version & 0xFF]) + bytes(6) + name)


class StreamDecoder:
    """Splits the device's byte stream into payloads, skipping noise."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.skipped = 0

    def feed(self, data: bytes) -> list[bytes]:
        self._buf.extend(data)
        frames = []
        while True:
            start = self._buf.find(bytes([FROM_DEVICE]))
            if start < 0:
                self.skipped += len(self._buf)
                self._buf.clear()
                break
            self.skipped += start
            del self._buf[:start]
            if len(self._buf) < 3:
                break
            length = struct.unpack_from("<H", self._buf, 1)[0]
            if length == 0 or length > MAX_PAYLOAD:
                self.skipped += 1
                del self._buf[:1]
                continue
            if len(self._buf) < 3 + length:
                break
            frames.append(bytes(self._buf[3:3 + length]))
            del self._buf[:3 + length]
        return frames


@dataclass
class Decoded:
    kind: str
    rssi: int | None = None
    snr: float | None = None
    info: dict = field(default_factory=dict)


def _text(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()


def decode(payload: bytes) -> Decoded:
    code = payload[0]
    kind = RESPONSE_KINDS.get(code, f"code_0x{code:02x}")
    out = Decoded(kind)
    body = payload[1:]
    if code == 0x88 and len(body) >= 2:
        # log_rx_data: SNR x4 (signed), RSSI (signed), then the raw packet.
        out.snr = struct.unpack_from("<b", body, 0)[0] / 4
        out.rssi = struct.unpack_from("<b", body, 1)[0]
        out.info["packet_bytes"] = len(body) - 2
    elif code == 0x0D and len(body) >= 1:
        out.info["firmware_protocol"] = body[0]
        if len(body) >= 79:
            out.info["build_date"] = _text(body[7:19])
            out.info["model"] = _text(body[19:59])
            out.info["version"] = _text(body[59:79])
    elif code == 0x05 and len(body) >= 35:
        out.info["public_key_prefix"] = body[3:9].hex()
        if len(body) > 57:
            out.info["name"] = _text(body[57:])
    elif code == 0x01 and body:
        out.info["error_code"] = body[0]
    return out
