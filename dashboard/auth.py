"""Dashboard login: scrypt password hash, in-memory sessions, login lockout.

The password record lives in /etc/notoryx/dashboard-auth.json (root only)
and reaches the unprivileged dashboard through a systemd credential. With no
password set, the dashboard shows only setup instructions.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

SCHEMA = 1
MIN_LENGTH = 12
SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str, *, salt: bytes | None = None) -> dict:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"password must be at least {MIN_LENGTH} characters")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **SCRYPT)
    return {"algorithm": "scrypt", **SCRYPT, "salt": _b64(salt), "hash": _b64(digest)}


def verify_password(password: str, record: dict | None) -> bool:
    if not record or record.get("algorithm") != "scrypt":
        return False
    try:
        salt = base64.b64decode(record["salt"])
        expected = base64.b64decode(record["hash"])
        digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=int(record["n"]), r=int(record["r"]),
                                p=int(record["p"]), dklen=len(expected), maxmem=64 * 1024 * 1024)
    except (KeyError, ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def load_record(path: str | Path | None) -> dict | None:
    """Return the password record, or None when no password is set or the file is unreadable."""
    if not path:
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return None
    record = doc.get("password")
    return record if isinstance(record, dict) else None


def write_record(path: str | Path, record: dict | None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".auth-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"schema": SCHEMA, "password": record}, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class Sessions:
    """Random session tokens held in memory. A restart signs everyone out."""

    def __init__(self, idle: float = 3600, maximum: float = 12 * 3600,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.idle = idle
        self.maximum = maximum
        self.clock = clock
        self._items: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self._lock:
            self._expire(now)
            self._items[token] = (now, now)
        return token

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        now = self.clock()
        with self._lock:
            self._expire(now)
            item = self._items.get(token)
            if item is None:
                return False
            self._items[token] = (item[0], now)
            return True

    def end(self, token: str | None) -> None:
        with self._lock:
            self._items.pop(token or "", None)

    def _expire(self, now: float) -> None:
        dead = [t for t, (made, used) in self._items.items()
                if now - used > self.idle or now - made > self.maximum]
        for t in dead:
            del self._items[t]


class LoginLimiter:
    """After 5 wrong passwords, lock logins for 1 minute, doubling up to 15 minutes."""

    def __init__(self, max_failures: int = 5, base: float = 60, cap: float = 900,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.max_failures = max_failures
        self.base = base
        self.cap = cap
        self.clock = clock
        self.failures = 0
        self.lockouts = 0
        self.locked_until = 0.0
        self._lock = threading.Lock()

    def retry_after(self) -> float:
        with self._lock:
            return max(0.0, self.locked_until - self.clock())

    def failed(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.max_failures:
                self.locked_until = self.clock() + min(self.cap, self.base * 2 ** self.lockouts)
                self.lockouts += 1
                self.failures = 0

    def succeeded(self) -> None:
        with self._lock:
            self.failures = 0
            self.lockouts = 0
            self.locked_until = 0.0
