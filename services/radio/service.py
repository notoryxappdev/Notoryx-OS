"""NOTORYX radio service: runs one receive-only adapter per assigned radio.

Reads /var/lib/notoryx/radio-assignments.json, connects to each assigned
device with a bounded reconnect policy and writes a status snapshot for the
dashboard. It never transmits, never forwards between protocols and sends
nothing off the device. Message contents are not stored.

Ships disabled: enable it with `systemctl enable --now notoryx-radio`.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import signal
import tempfile
import threading
import time
from pathlib import Path

from services.radio.adapters import make_adapter
from services.radio.settings import Assignments
from services.radio.supervisor import ReconnectPolicy, State, Supervisor

DEFAULT_STATUS = "/run/notoryx-radio/status.json"
RETRY_AFTER_FAILURE = 300.0
RECENT = 20


class RadioWorker:
    """Keeps one radio connected and counts what it hears."""

    def __init__(self, key: str, protocol, adapter, *, policy: ReconnectPolicy | None = None,
                 clock=time.time, retry_after_failure: float = RETRY_AFTER_FAILURE) -> None:
        self.key = key
        self.protocol = protocol
        self.adapter = adapter
        self.clock = clock
        self.retry_after_failure = retry_after_failure
        self.supervisor = Supervisor(adapter, policy or ReconnectPolicy())
        self.frames = 0
        self.kinds: collections.Counter = collections.Counter()
        self.recent: collections.deque = collections.deque(maxlen=RECENT)
        self.last_frame_at: float | None = None
        self.device: dict = {}
        self._failed_at: float | None = None
        self._lock = threading.Lock()

    def step(self, timeout: float = 0.5) -> None:
        sup = self.supervisor
        if sup.state in (State.IDLE, State.RECONNECTING):
            if not sup.connect():
                self._failed_at = self.clock()
            return
        if sup.state == State.FAILED:
            if self._failed_at is None:
                self._failed_at = self.clock()
            elif self.clock() - self._failed_at >= self.retry_after_failure:
                if not sup.connect():
                    self._failed_at = self.clock()
            return
        frame = sup.poll(timeout)
        if sup.state == State.FAILED:
            self._failed_at = self.clock()
        if frame is not None:
            self._record(frame)

    def _record(self, frame) -> None:
        meta = dict(frame.meta)
        kind = meta.pop("kind", "unknown")
        with self._lock:
            self.frames += 1
            self.kinds[kind] += 1
            self.last_frame_at = frame.received_at
            if kind in ("device_info", "self_info", "my_info", "metadata"):
                self.device.update({k: v for k, v in meta.items() if k != "error"})
            entry = {"at": frame.received_at, "kind": kind}
            if frame.rssi is not None:
                entry["rssi"] = frame.rssi
            if frame.snr is not None:
                entry["snr"] = frame.snr
            for name in ("from", "portnum", "hop_limit", "packet_bytes", "payload_bytes", "encrypted"):
                if name in meta:
                    entry[name] = meta[name]
            self.recent.append(entry)

    def status(self) -> dict:
        with self._lock:
            return {
                "key": self.key,
                "protocol": self.protocol.value,
                **self.supervisor.status(),
                "frames": self.frames,
                "kinds": dict(self.kinds),
                "last_frame_at": self.last_frame_at,
                "device": dict(self.device),
                "recent": list(self.recent),
            }

    def stop(self) -> None:
        try:
            self.supervisor.stop()
        except Exception:
            pass


def build_workers(assignments: Assignments, **adapter_kwargs) -> list[RadioWorker]:
    workers = []
    for key in sorted(assignments.as_dict()):
        protocol = assignments.protocol_for(key)
        if protocol is None:
            continue
        workers.append(RadioWorker(key, protocol, make_adapter(protocol, key, **adapter_kwargs)))
    return workers


def write_status(path: str | Path, workers: list[RadioWorker], started_at: float) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema": 1,
        "updated_at": time.time(),
        "started_at": started_at,
        "transmit": False,
        "forwarding": False,
        "radios": [w.status() for w in workers],
    }
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".status-")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def run(assignments_path: str, status_path: str, interval: float = 2.0) -> int:
    workers = build_workers(Assignments(assignments_path))
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    def loop(worker: RadioWorker) -> None:
        while not stop.is_set():
            worker.step(0.5)
            if worker.supervisor.state != State.CONNECTED:
                stop.wait(1.0)

    threads = [threading.Thread(target=loop, args=(w,), daemon=True, name=w.key) for w in workers]
    for t in threads:
        t.start()
    started = time.time()
    print(f"notoryx-radio: {len(workers)} radio(s) assigned, receive only", flush=True)
    try:
        while not stop.is_set():
            write_status(status_path, workers, started)
            stop.wait(interval)
    finally:
        for w in workers:
            w.stop()
        for t in threads:
            t.join(timeout=2)
        write_status(status_path, workers, started)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--assignments", default=os.environ.get(
        "NOTORYX_RADIO_ASSIGNMENTS", "/var/lib/notoryx/radio-assignments.json"))
    parser.add_argument("--status", default=os.environ.get("NOTORYX_RADIO_STATUS", DEFAULT_STATUS))
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args(argv)
    return run(args.assignments, args.status, args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
