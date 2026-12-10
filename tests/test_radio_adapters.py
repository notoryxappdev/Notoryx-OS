import json
import struct

import pytest

from services.radio import meshcore_codec as mc
from services.radio import meshtastic_codec as mt
from services.radio import assign
from services.radio.adapters import MeshCoreSerialAdapter, MeshtasticSerialAdapter, make_adapter
from services.radio.contracts import RadioProtocol, TransmitNotAllowed
from services.radio.service import RadioWorker, build_workers, write_status
from services.radio.settings import Assignments
from services.radio.supervisor import ReconnectPolicy, State


class FakePort:
    """Stands in for SerialPort: replays chunks, records writes."""

    instances = []

    def __init__(self, path, chunks=(), fail_open=0, unplug_after=None):
        self.path = path
        self.chunks = list(chunks)
        self.fail_open = fail_open
        self.unplug_after = unplug_after
        self.reads = 0
        self.written = []
        self.opened = False
        FakePort.instances.append(self)

    def open(self):
        if self.fail_open:
            self.fail_open -= 1
            raise FileNotFoundError(self.path)
        self.opened = True

    def is_open(self):
        return self.opened

    def read(self, timeout):
        if not self.opened:
            raise ConnectionError("closed")
        self.reads += 1
        if self.unplug_after is not None and self.reads > self.unplug_after:
            raise ConnectionError("unplugged")
        return self.chunks.pop(0) if self.chunks else b""

    def write(self, data):
        self.written.append(bytes(data))

    def close(self):
        self.opened = False


def factory(**kw):
    return lambda path: FakePort(path, **kw)


def mc_frame(payload):
    return b">" + struct.pack("<H", len(payload)) + payload


def rx_log(snr4=-20, rssi=-100):
    return bytes([0x88, snr4 & 0xFF, rssi & 0xFF, 9, 9, 9, 9])


def test_meshtastic_open_sends_only_want_config():
    ports = []
    adapter = MeshtasticSerialAdapter("/dev/ttyACM0", config_id=99,
                                      port_factory=lambda p: ports.append(FakePort(p)) or ports[-1])
    adapter.open()
    assert ports[0].written == [mt.want_config(99)]
    assert adapter.is_open()


def test_meshtastic_frames_and_log_lines():
    payload = b"\x38\x63"  # config_complete_id = 99
    chunks = [b"INFO hello\n" + mt.encode_frame(payload)[:3], mt.encode_frame(payload)[3:]]
    adapter = MeshtasticSerialAdapter("/dev/ttyACM0", config_id=99, port_factory=factory(chunks=chunks),
                                      clock=lambda: 123.0)
    adapter.open()
    assert adapter.read_frame(0) is None
    frame = adapter.read_frame(0)
    assert frame.protocol is RadioProtocol.MESHTASTIC
    assert frame.received_at == 123.0
    assert frame.meta == {"kind": "config_complete_id", "config_id": 99}
    assert list(adapter.log_lines) == ["INFO hello"]


def test_meshcore_open_sends_local_queries_only():
    ports = []
    adapter = MeshCoreSerialAdapter("/dev/ttyUSB0", port_factory=lambda p: ports.append(FakePort(p)) or ports[-1])
    adapter.open()
    assert ports[0].written == [mc.device_query(), mc.app_start("NOTORYX OS")]
    codes = {w[3] for w in ports[0].written}
    assert codes == {mc.CMD_DEVICE_QUERY, mc.CMD_APP_START}


def test_meshcore_queues_several_frames_from_one_read():
    chunk = mc_frame(rx_log()) + mc_frame(b"\x83")
    adapter = MeshCoreSerialAdapter("/dev/ttyUSB0", port_factory=factory(chunks=[chunk]))
    adapter.open()
    first = adapter.read_frame(0)
    second = adapter.read_frame(0)
    assert (first.meta["kind"], first.rssi, first.snr) == ("log_rx_data", -100, -5.0)
    assert second.meta["kind"] == "msg_waiting"
    assert adapter.read_frame(0) is None


@pytest.mark.parametrize("cls", [MeshCoreSerialAdapter, MeshtasticSerialAdapter])
def test_adapters_cannot_transmit(cls):
    adapter = cls("/dev/ttyACM0", port_factory=factory())
    adapter.open()
    with pytest.raises(TransmitNotAllowed):
        adapter.send(b"hi")
    assert not hasattr(adapter, "transmit")


def test_read_when_closed_is_connection_error():
    adapter = MeshCoreSerialAdapter("/dev/ttyACM0", port_factory=factory())
    with pytest.raises(ConnectionError):
        adapter.read_frame(0)


def test_make_adapter():
    assert isinstance(make_adapter(RadioProtocol.MESHCORE, "/dev/x"), MeshCoreSerialAdapter)
    assert isinstance(make_adapter(RadioProtocol.MESHTASTIC, "/dev/x"), MeshtasticSerialAdapter)


def no_sleep_policy(n=3):
    return ReconnectPolicy(max_attempts=n, base_delay=0, max_delay=0)


def test_worker_records_signal_without_message_content():
    chunk = mc_frame(rx_log()) + mc_frame(bytes([0x07]) + b"secret text")
    adapter = MeshCoreSerialAdapter("/dev/ttyUSB0", port_factory=factory(chunks=[chunk]), clock=lambda: 5.0)
    worker = RadioWorker("/dev/ttyUSB0", RadioProtocol.MESHCORE, adapter, policy=no_sleep_policy())
    worker.supervisor.sleep = lambda _s: None
    for _ in range(4):
        worker.step(0)
    status = worker.status()
    assert status["state"] == "connected"
    assert status["frames"] == 2
    assert status["kinds"] == {"log_rx_data": 1, "contact_msg": 1}
    assert status["recent"][0] == {"at": 5.0, "kind": "log_rx_data", "rssi": -100, "snr": -5.0, "packet_bytes": 4}
    assert "secret" not in json.dumps(status)


def test_worker_reconnects_after_unplug_then_waits_after_failure():
    now = [0.0]
    opens = []

    def port_factory(path):
        # First port unplugs after one read; later ports cannot be opened.
        port = FakePort(path, unplug_after=1) if not opens else FakePort(path, fail_open=99)
        opens.append(port)
        return port

    adapter = MeshCoreSerialAdapter("/dev/ttyUSB0", port_factory=port_factory)
    worker = RadioWorker("/dev/ttyUSB0", RadioProtocol.MESHCORE, adapter, policy=no_sleep_policy(2),
                         clock=lambda: now[0], retry_after_failure=300)
    worker.supervisor.sleep = lambda _s: None
    worker.step(0)          # connect
    worker.step(0)          # read ok
    worker.step(0)          # unplug -> reconnect fails twice -> failed
    assert worker.supervisor.state == State.FAILED
    tries = len(opens)
    now[0] = 100
    worker.step(0)
    assert len(opens) == tries  # still cooling down
    now[0] = 301
    worker.step(0)
    assert len(opens) > tries   # retried after the cooldown


def test_build_workers_and_status_file(tmp_path):
    store = Assignments(tmp_path / "a.json")
    store.assign("/dev/serial/by-id/usb-mc", "meshcore")
    store.assign("/dev/serial/by-id/usb-mt", "meshtastic")
    store.save()
    assert oct((tmp_path / "a.json").stat().st_mode & 0o777) == "0o644"
    workers = build_workers(Assignments(tmp_path / "a.json"))
    assert [(w.key, w.protocol.value) for w in workers] == [
        ("/dev/serial/by-id/usb-mc", "meshcore"), ("/dev/serial/by-id/usb-mt", "meshtastic")]
    out = tmp_path / "run" / "status.json"
    write_status(out, workers, 1.0)
    doc = json.loads(out.read_text())
    assert doc["schema"] == 1 and doc["transmit"] is False and doc["forwarding"] is False
    assert [r["state"] for r in doc["radios"]] == ["idle", "idle"]
    assert oct(out.stat().st_mode & 0o777) == "0o644"


def test_assign_cli(tmp_path, fake_host, capsys):
    sys_root, dev_root = fake_host
    f = str(tmp_path / "a.json")
    base = ["--file", f, "--sys-root", str(sys_root), "--dev-root", str(dev_root)]
    assert assign.main(base + ["set", "/dev/ttyUSB0", "meshtastic"]) == 0
    assert assign.main(base + ["set", "/dev/ttyUSB0", "meshcore"]) == 1
    assert assign.main(base + ["set", "/dev/ttyUSB1", "meshcore"]) == 0
    capsys.readouterr()
    assert assign.main(base + ["list"]) == 0
    out = capsys.readouterr().out
    assert "/dev/ttyUSB0  meshtastic" in out
    assert "/dev/ttyUSB1  meshcore  (not connected)" in out
    assert "unassigned" in out
    assert assign.main(base + ["clear", "/dev/ttyUSB1"]) == 0
    assert Assignments(f).as_dict() == {"/dev/ttyUSB0": "meshtastic"}
