"""Live, receive-only USB adapters for MeshCore and Meshtastic radios.

Each adapter opens the serial port, sends only local host queries (nothing
goes on air) and turns what the radio reports into Frame objects. There is
no way to transmit through them.
"""

from __future__ import annotations

import collections
import secrets
import time
from typing import Callable

from services.radio import meshcore_codec, meshtastic_codec
from services.radio.contracts import Frame, RadioProtocol, TransmitNotAllowed
from services.radio.serial_port import SerialPort


class _SerialAdapter:
    protocol: RadioProtocol

    def __init__(self, path: str, *, port_factory: Callable[[str], object] = SerialPort,
                 clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self._port_factory = port_factory
        self._clock = clock
        self._port = None
        self._pending: collections.deque[Frame] = collections.deque()

    def is_open(self) -> bool:
        return self._port is not None and self._port.is_open()

    def open(self) -> None:
        if self.is_open():
            return
        port = self._port_factory(self.path)
        port.open()
        self._port = port
        self._reset()
        try:
            for command in self._startup_commands():
                port.write(command)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        port, self._port = self._port, None
        self._pending.clear()
        if port is not None:
            port.close()

    def read_frame(self, timeout: float) -> Frame | None:
        if self._pending:
            return self._pending.popleft()
        if self._port is None:
            raise ConnectionError(f"{self.path} is not open")
        data = self._port.read(timeout)
        if data:
            now = self._clock()
            for frame in self._decode(data, now):
                self._pending.append(frame)
        return self._pending.popleft() if self._pending else None

    def send(self, *_args, **_kwargs) -> None:
        raise TransmitNotAllowed(f"{self.protocol.value} adapter is receive-only")

    # Subclasses fill these in.
    def _reset(self) -> None:
        raise NotImplementedError

    def _startup_commands(self) -> list[bytes]:
        raise NotImplementedError

    def _decode(self, data: bytes, now: float) -> list[Frame]:
        raise NotImplementedError


class MeshtasticSerialAdapter(_SerialAdapter):
    protocol = RadioProtocol.MESHTASTIC

    def __init__(self, path: str, *, config_id: int | None = None, **kwargs) -> None:
        super().__init__(path, **kwargs)
        self._config_id = config_id
        self.log_lines: collections.deque[str] = collections.deque(maxlen=50)

    def _reset(self) -> None:
        self._decoder = meshtastic_codec.StreamDecoder()

    def _startup_commands(self) -> list[bytes]:
        config_id = self._config_id or (secrets.randbits(31) + 1)
        return [meshtastic_codec.want_config(config_id)]

    def _decode(self, data: bytes, now: float) -> list[Frame]:
        frames = []
        for payload in self._decoder.feed(data):
            decoded = meshtastic_codec.decode_from_radio(payload)
            frames.append(Frame(self.protocol, payload, now, decoded.rssi, decoded.snr,
                                {"kind": decoded.kind, **decoded.info}))
        self.log_lines.extend(self._decoder.take_log_lines())
        return frames


class MeshCoreSerialAdapter(_SerialAdapter):
    protocol = RadioProtocol.MESHCORE

    def __init__(self, path: str, *, app_name: str = "NOTORYX OS", **kwargs) -> None:
        super().__init__(path, **kwargs)
        self._app_name = app_name

    def _reset(self) -> None:
        self._decoder = meshcore_codec.StreamDecoder()

    def _startup_commands(self) -> list[bytes]:
        return [meshcore_codec.device_query(), meshcore_codec.app_start(self._app_name)]

    def _decode(self, data: bytes, now: float) -> list[Frame]:
        frames = []
        for payload in self._decoder.feed(data):
            decoded = meshcore_codec.decode(payload)
            frames.append(Frame(self.protocol, payload, now, decoded.rssi, decoded.snr,
                                {"kind": decoded.kind, **decoded.info}))
        return frames


def make_adapter(protocol: RadioProtocol, path: str, **kwargs):
    if protocol is RadioProtocol.MESHTASTIC:
        return MeshtasticSerialAdapter(path, **kwargs)
    if protocol is RadioProtocol.MESHCORE:
        return MeshCoreSerialAdapter(path, **kwargs)
    raise ValueError(f"no adapter for {protocol!r}")
