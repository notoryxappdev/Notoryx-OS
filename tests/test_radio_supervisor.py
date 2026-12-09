import pytest

from services.radio.contracts import RadioProtocol, TransmitNotAllowed
from services.radio.simulator import SimulatedRadio
from services.radio.supervisor import ReconnectPolicy, State, Supervisor


def test_simulator_is_deterministic():
    a = SimulatedRadio(RadioProtocol.MESHCORE, seed=7)
    b = SimulatedRadio(RadioProtocol.MESHCORE, seed=7)
    a.open(); b.open()
    assert [a.read_frame() for _ in range(5)] == [b.read_frame() for _ in range(5)]


def test_simulator_cannot_transmit():
    with pytest.raises(TransmitNotAllowed):
        SimulatedRadio(RadioProtocol.MESHTASTIC).send(b"hi")


def test_frames_carry_their_protocol():
    r = SimulatedRadio(RadioProtocol.MESHTASTIC, seed=1)
    r.open()
    assert r.read_frame().protocol is RadioProtocol.MESHTASTIC


class FlakyAdapter:
    def __init__(self, failures):
        self.failures = failures
        self.opened = 0

    def open(self):
        if self.failures > 0:
            self.failures -= 1
            raise OSError("port busy")
        self.opened += 1

    def close(self):
        pass

    def read_frame(self, timeout):
        raise ConnectionError("unplugged")


def test_backoff_is_exponential_and_capped():
    p = ReconnectPolicy(max_attempts=10, base_delay=1, max_delay=8)
    assert [p.delay(n) for n in range(1, 7)] == [1, 2, 4, 8, 8, 8]


def test_reconnects_within_limit():
    sleeps = []
    sup = Supervisor(FlakyAdapter(2), ReconnectPolicy(max_attempts=3, base_delay=1), sleep=sleeps.append)
    assert sup.connect()
    assert sup.state is State.CONNECTED
    assert sleeps == [1, 2]


def test_gives_up_after_limit():
    sleeps = []
    sup = Supervisor(FlakyAdapter(99), ReconnectPolicy(max_attempts=4, base_delay=0.5), sleep=sleeps.append)
    assert not sup.connect()
    assert sup.state is State.FAILED
    assert sup.attempts == 4
    assert len(sleeps) == 3  # no sleep after the final failure
    assert "port busy" in sup.status()["last_error"]


def test_disconnect_triggers_bounded_reconnect():
    sim = SimulatedRadio(RadioProtocol.MESHCORE, seed=3, fail_after=2)
    sup = Supervisor(sim, ReconnectPolicy(max_attempts=2, base_delay=0), sleep=lambda s: None)
    assert sup.connect()
    assert sup.poll() is not None
    assert sup.poll() is not None
    assert sup.poll() is None  # dropped; supervisor reopens it
    assert sup.state is State.CONNECTED
    assert "reconnecting" in sup.history


def test_stop_is_final():
    sup = Supervisor(SimulatedRadio(RadioProtocol.MESHCORE), sleep=lambda s: None)
    sup.connect()
    sup.stop()
    assert sup.state is State.STOPPED
    assert not sup.connect()


def test_invalid_policy():
    with pytest.raises(ValueError):
        ReconnectPolicy(max_attempts=0)
    with pytest.raises(ValueError):
        ReconnectPolicy(base_delay=10, max_delay=1)
