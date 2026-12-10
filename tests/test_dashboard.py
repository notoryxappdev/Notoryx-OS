import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from dashboard import app_status, health
from dashboard.server import Handler


@pytest.fixture
def fake_proc(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "loadavg").write_text("0.10 0.20 0.30 1/100 1234\n")
    (proc / "uptime").write_text("7200.5 100.0\n")
    (proc / "meminfo").write_text("MemTotal:  4000000 kB\nMemFree: 100 kB\nMemAvailable:  3000000 kB\n")
    return proc


@pytest.fixture
def server(fake_host, fake_proc, tmp_path):
    sys_root, dev_root = fake_host
    therm = sys_root / "class" / "thermal" / "thermal_zone0"
    therm.mkdir(parents=True)
    (therm / "temp").write_text("48234\n")
    assign = tmp_path / "assign.json"
    assign.write_text(json.dumps({"schema": 1, "devices": {
        "/dev/serial/by-id/usb-Example_Test_Board_A_AAAA0001-if00": "meshcore",
        "/dev/serial/by-id/unplugged-radio": "meshtastic"}}))

    class Cfg:
        proc_root = str(fake_proc)
        sys_root_ = None
        dev_root = str(fake_host[1])
        fs_root = str(tmp_path)
        assignments = str(assign)
    Cfg.sys_root = str(sys_root)

    class H(Handler):
        config = Cfg

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Host": host} if host else {}
    conn.request(method, path, headers=headers)
    resp = conn.getresponse()
    body = resp.read()
    return resp, body


def test_index_page(server):
    resp, body = request(server, "GET", "/")
    assert resp.status == 200
    assert b"NOTORYX OS" in body and b"#080808" in body
    assert resp.getheader("X-Frame-Options") == "DENY"


def test_health(server):
    resp, body = request(server, "GET", "/health")
    data = json.loads(body)
    assert resp.status == 200
    assert data["load_average"] == [0.1, 0.2, 0.3]
    assert data["memory"]["used_percent"] == 25.0
    assert data["cpu_temperature_c"] == 48.2
    assert data["uptime_seconds"] == 7200.5


def test_radios_join_assignments(server):
    data = json.loads(request(server, "GET", "/radios")[1])
    by_path = {d["path"]: d for d in data["devices"]}
    assert by_path["/dev/ttyACM0"]["protocol"] == "meshcore"
    assert by_path["/dev/ttyUSB0"]["protocol"] is None
    assert data["assigned_but_missing"] == [
        {"key": "/dev/serial/by-id/unplugged-radio", "protocol": "meshtastic", "connected": False, "live": None}]
    assert data["service"]["running"] is False


def test_apps_endpoint(server):
    data = json.loads(request(server, "GET", "/apps")[1])
    assert {a["id"]: a["status"] for a in data["apps"]} == {"ops": "not_installed", "gateway": "not_installed"}


def test_unknown_path_and_methods(server):
    assert request(server, "GET", "/nope")[0].status == 404
    assert request(server, "POST", "/health")[0].status == 405
    assert request(server, "DELETE", "/")[0].status == 405


def test_rejects_foreign_host_header(server):
    assert request(server, "GET", "/health", host="evil.example:8788")[0].status == 403
    assert request(server, "GET", "/health", host="localhost:8788")[0].status == 200


def test_app_status_states(tmp_path):
    (tmp_path / "opt/notoryx/ops/venv").mkdir(parents=True)
    (tmp_path / "etc/systemd/system").mkdir(parents=True)
    (tmp_path / "etc/systemd/system/notoryx-ops-demo.service").write_text("[Unit]\n")
    states = {"notoryx-ops-demo.service": {"enabled": "disabled", "active": "inactive"}}
    apps = {a["id"]: a for a in app_status.app_status(tmp_path, unit_state=states.__getitem__)}
    assert apps["ops"]["status"] == "installed"
    assert apps["ops"]["unit_file"] == "/etc/systemd/system/notoryx-ops-demo.service"
    states["notoryx-ops-demo.service"] = {"enabled": "enabled", "active": "active"}
    apps = {a["id"]: a for a in app_status.app_status(tmp_path, unit_state=states.__getitem__)}
    assert apps["ops"]["status"] == "running"
    assert apps["gateway"]["status"] == "not_installed"


def test_health_handles_missing_files(tmp_path):
    snap = health.snapshot(tmp_path / "proc", tmp_path / "sys", str(tmp_path))
    assert snap["memory"] is None and snap["load_average"] is None and snap["cpu_temperature_c"] is None
    assert snap["disk"]["total_bytes"] > 0


BOARD_A = "/dev/serial/by-id/usb-Example_Test_Board_A_AAAA0001-if00"


def write_live(path, updated_at):
    path.write_text(json.dumps({"schema": 1, "updated_at": updated_at, "transmit": False, "radios": [{
        "key": BOARD_A, "protocol": "meshcore", "state": "connected", "attempts": 1, "last_error": None,
        "frames": 3, "kinds": {"log_rx_data": 2, "device_info": 1}, "last_frame_at": updated_at - 4,
        "device": {"version": "v1.0.0"},
        "recent": [{"at": 1, "kind": "log_rx_data", "rssi": -101, "snr": -4.5}, {"at": 2, "kind": "msg_waiting"}],
    }]}))


def test_live_status_joined_into_inventory(fake_host, tmp_path):
    from dashboard import radio_status
    sys_root, dev_root = fake_host
    assign = tmp_path / "a.json"
    assign.write_text(json.dumps({"schema": 1, "devices": {BOARD_A: "meshcore"}}))
    status = tmp_path / "status.json"
    write_live(status, 1000.0)
    data = radio_status.inventory(sys_root, dev_root, assign, status, now=1005.0)
    live = {d["key"]: d["live"] for d in data["devices"]}[BOARD_A]
    assert data["service"]["running"] is True
    assert live == {"state": "connected", "frames": 3, "last_frame_at": 996.0, "last_rssi": -101,
                    "last_snr": -4.5, "kinds": {"log_rx_data": 2, "device_info": 1},
                    "device": {"version": "v1.0.0"}, "last_error": None}
    # The service stopped writing: report it stopped and do not show old numbers.
    stale = radio_status.inventory(sys_root, dev_root, assign, status, now=1100.0)
    assert stale["service"] == {"running": False, "stale": True, "updated_at": 1000.0, "error": None}
    assert all(d["live"] is None for d in stale["devices"])


@pytest.mark.parametrize("content", ["not json", json.dumps({"schema": 9}), json.dumps([1])])
def test_live_status_bad_file(tmp_path, content):
    from dashboard import radio_status
    f = tmp_path / "status.json"
    f.write_text(content)
    out = radio_status.live_status(f, now=0)
    assert out["running"] is False and out["error"]


def test_page_shows_radio_service_line(server):
    body = request(server, "GET", "/")[1]
    assert b'id="radio-service"' in body and b"receive only" in body
