import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from dashboard import app_status, auth, health
from dashboard.server import Handler

PASSWORD = "correct horse battery"
RECORD = auth.hash_password(PASSWORD)
SESSION = {}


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

    auth_file = tmp_path / "dashboard-auth.json"
    auth.write_record(auth_file, RECORD)

    class Cfg:
        proc_root = str(fake_proc)
        sys_root_ = None
        dev_root = str(fake_host[1])
        fs_root = str(tmp_path)
        assignments = str(assign)
        radio_status_file = str(tmp_path / "no-status.json")
    Cfg.sys_root = str(sys_root)
    Cfg.auth_file = str(auth_file)

    class H(Handler):
        config = Cfg
        sessions = auth.Sessions()
        limiter = auth.LoginLimiter()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    port = httpd.server_address[1]
    SESSION["cookie"] = login(port, PASSWORD)[0].getheader("Set-Cookie").split(";")[0]
    yield port
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path, host=None, cookie=True, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h = dict(headers or {})
    if host:
        h["Host"] = host
    if cookie is True and SESSION.get("cookie"):
        h["Cookie"] = SESSION["cookie"]
    elif isinstance(cookie, str):
        h["Cookie"] = cookie
    conn.request(method, path, body=body, headers=h)
    resp = conn.getresponse()
    data = resp.read()
    return resp, data


def login(port, password, origin=None):
    origin = origin or f"http://127.0.0.1:{port}"
    return request(port, "POST", "/login", cookie=False, body=f"password={password}".replace(" ", "+"),
                   headers={"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})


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
    assert request(server, "POST", "/health", headers={"Origin": f"http://127.0.0.1:{server}"})[0].status == 405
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


# Login

def test_signed_out_is_redirected_or_refused(server):
    resp, _ = request(server, "GET", "/", cookie=False)
    assert resp.status == 303 and resp.getheader("Location") == "/login"
    for path in ("/health", "/radios", "/apps"):
        assert request(server, "GET", path, cookie=False)[0].status == 401
    assert request(server, "GET", "/health", cookie="notoryx_session=forged")[0].status == 401
    resp, body = request(server, "GET", "/login", cookie=False)
    assert resp.status == 200 and b'name="password"' in body


def test_login_sets_strict_http_only_cookie(server):
    resp, _ = login(server, PASSWORD)
    assert resp.status == 303 and resp.getheader("Location") == "/"
    cookie = resp.getheader("Set-Cookie")
    assert cookie.startswith("notoryx_session=") and "HttpOnly" in cookie and "SameSite=Strict" in cookie
    token = cookie.split(";")[0]
    assert request(server, "GET", "/health", cookie=token)[0].status == 200


def test_wrong_password_then_lockout(server):
    for _ in range(4):
        assert login(server, "wrong password here")[0].status == 401
    assert login(server, "wrong password here")[0].status == 401   # fifth: locks
    resp, body = login(server, PASSWORD)
    assert resp.status == 429 and b"Too many wrong passwords" in body


def test_cross_origin_post_refused(server):
    assert login(server, PASSWORD, origin="http://evil.example")[0].status == 403
    resp, _ = request(server, "POST", "/login", cookie=False, body="password=x")
    assert resp.status == 403  # no Origin header
    cross = {"Origin": "null", "Sec-Fetch-Site": "cross-site"}
    assert request(server, "POST", "/login", cookie=False, body="password=x", headers=cross)[0].status == 403


def test_null_origin_with_same_origin_fetch_metadata_allowed(server):
    resp, _ = request(server, "POST", "/login", cookie=False, body=f"password={PASSWORD}".replace(" ", "+"),
                      headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
    assert resp.status == 303


def test_logout_ends_session(server):
    token = login(server, PASSWORD)[0].getheader("Set-Cookie").split(";")[0]
    resp, _ = request(server, "POST", "/logout", cookie=token, headers={"Origin": f"http://127.0.0.1:{server}"})
    assert resp.status == 303 and "Max-Age=0" in resp.getheader("Set-Cookie")
    assert request(server, "GET", "/health", cookie=token)[0].status == 401


def test_oversized_login_refused(server):
    resp, _ = request(server, "POST", "/login", cookie=False, body="password=" + "a" * 5000,
                      headers={"Origin": f"http://127.0.0.1:{server}"})
    assert resp.status == 413


def test_no_password_set_locks_dashboard(server, tmp_path):
    auth.write_record(tmp_path / "dashboard-auth.json", None)
    resp, body = request(server, "GET", "/login", cookie=False)
    assert b"No dashboard password is set" in body
    assert login(server, PASSWORD)[0].status == 401


def test_password_hashing():
    rec = auth.hash_password(PASSWORD)
    assert rec["algorithm"] == "scrypt" and PASSWORD not in str(rec)
    assert auth.verify_password(PASSWORD, rec)
    assert not auth.verify_password(PASSWORD + "x", rec)
    assert not auth.verify_password(PASSWORD, None)
    assert not auth.verify_password(PASSWORD, {"algorithm": "scrypt", "salt": "!!", "hash": "", "n": 1, "r": 1, "p": 1})
    with pytest.raises(ValueError):
        auth.hash_password("short")


def test_record_file_permissions_and_bad_files(tmp_path):
    f = tmp_path / "a.json"
    auth.write_record(f, auth.hash_password(PASSWORD))
    assert oct(f.stat().st_mode & 0o777) == "0o600"
    assert auth.load_record(f)["algorithm"] == "scrypt"
    f.write_text("nope")
    assert auth.load_record(f) is None
    assert auth.load_record(tmp_path / "missing.json") is None
    assert auth.load_record(None) is None


def test_sessions_expire():
    now = [0.0]
    s = auth.Sessions(idle=10, maximum=25, clock=lambda: now[0])
    t = s.create()
    now[0] = 9
    assert s.valid(t)
    now[0] = 18
    assert s.valid(t)        # idle timer was refreshed
    now[0] = 26
    assert not s.valid(t)    # hit the maximum
    t2 = s.create()
    now[0] = 37
    assert not s.valid(t2)   # idle too long
    assert not s.valid(None) and not s.valid("")


def test_limiter_backoff():
    now = [0.0]
    lim = auth.LoginLimiter(max_failures=2, base=60, cap=100, clock=lambda: now[0])
    lim.failed(); lim.failed()
    assert lim.retry_after() == 60
    now[0] = 61
    lim.failed(); lim.failed()
    assert lim.retry_after() == 100  # 120 capped at 100
    lim.succeeded()
    assert lim.retry_after() == 0


def test_passwd_cli(tmp_path):
    from dashboard import passwd
    f = str(tmp_path / "auth.json")
    answers = iter([PASSWORD, PASSWORD])
    assert passwd.main(["--file", f], prompt=lambda _p: next(answers)) == 0
    assert auth.verify_password(PASSWORD, auth.load_record(f))
    answers = iter([PASSWORD, "different password"])
    assert passwd.main(["--file", f], prompt=lambda _p: next(answers)) == 1
    answers = iter(["short", "short"])
    assert passwd.main(["--file", f], prompt=lambda _p: next(answers)) == 1
    assert passwd.main(["--file", f, "--clear"]) == 0
    assert auth.load_record(f) is None
