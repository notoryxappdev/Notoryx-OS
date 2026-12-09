"""Deterministic, receive-only radio simulator for tests and demo mode."""

from __future__ import annotations

import random

from services.radio.contracts import Frame, RadioProtocol, TransmitNotAllowed


class SimulatedRadio:
    """Produces the same frames for the same seed. It can never transmit."""

    def __init__(self, protocol: RadioProtocol, seed: int = 0, *, start_time: float = 0.0,
                 interval: float = 1.0, fail_after: int | None = None) -> None:
        self.protocol = protocol
        self._seed = seed
        self._start_time = start_time
        self._interval = interval
        self._fail_after = fail_after
        self._rng = random.Random(seed)
        self._count = 0
        self._open = False

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def is_open(self) -> bool:
        return self._open

    def read_frame(self, timeout: float = 0.0) -> Frame | None:
        if not self._open:
            raise ConnectionError("simulated radio is not open")
        if self._fail_after is not None and self._count >= self._fail_after:
            self._open = False
            raise ConnectionError("simulated radio disconnected")
        size = self._rng.randint(8, 32)
        payload = bytes(self._rng.getrandbits(8) for _ in range(size))
        frame = Frame(
            protocol=self.protocol,
            payload=payload,
            received_at=self._start_time + self._count * self._interval,
            rssi=-self._rng.randint(40, 125),
            snr=round(self._rng.uniform(-15.0, 12.0), 1),
            meta={"simulated": True, "sequence": self._count},
        )
        self._count += 1
        return frame

    def send(self, *_args, **_kwargs) -> None:
        raise TransmitNotAllowed("the simulator is receive-only")
