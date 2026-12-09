"""Bounded reconnect supervisor for one radio adapter."""

from __future__ import annotations

import enum
import time
from dataclasses import dataclass, field
from typing import Callable


class State(str, enum.Enum):
    IDLE = "idle"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    FAILED = "failed"
    STOPPED = "stopped"


@dataclass
class ReconnectPolicy:
    max_attempts: int = 5
    base_delay: float = 1.0
    max_delay: float = 60.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay < 0 or self.max_delay < self.base_delay:
            raise ValueError("delays must satisfy 0 <= base_delay <= max_delay")

    def delay(self, attempt: int) -> float:
        """Exponential backoff for attempt 1, 2, 3 ... capped at max_delay."""
        return min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))


@dataclass
class Supervisor:
    adapter: object
    policy: ReconnectPolicy = field(default_factory=ReconnectPolicy)
    sleep: Callable[[float], None] = time.sleep
    state: State = State.IDLE
    attempts: int = 0
    last_error: str | None = None
    history: list = field(default_factory=list)

    def _set(self, state: State) -> None:
        self.state = state
        self.history.append(state.value)

    def connect(self) -> bool:
        """Open the adapter, retrying with backoff. Returns False once the limit is hit."""
        if self.state == State.STOPPED:
            return False
        self.attempts = 0
        while True:
            self.attempts += 1
            try:
                self.adapter.open()
            except Exception as exc:  # adapters raise many kinds of I/O errors
                self.last_error = f"{type(exc).__name__}: {exc}"
                if self.attempts >= self.policy.max_attempts:
                    self._set(State.FAILED)
                    return False
                self._set(State.RECONNECTING)
                self.sleep(self.policy.delay(self.attempts))
                continue
            self.last_error = None
            self._set(State.CONNECTED)
            return True

    def poll(self, timeout: float = 1.0):
        """Read one frame. On a dropped link, reconnect within the policy limit."""
        if self.state != State.CONNECTED:
            return None
        try:
            return self.adapter.read_frame(timeout)
        except (ConnectionError, OSError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            try:
                self.adapter.close()
            except Exception:
                pass
            self._set(State.RECONNECTING)
            self.connect()
            return None

    def stop(self) -> None:
        try:
            self.adapter.close()
        finally:
            self._set(State.STOPPED)

    def status(self) -> dict:
        return {"state": self.state.value, "attempts": self.attempts, "last_error": self.last_error}
