"""BLACKOUT management dashboard for NOTORYX OS.

Standard library only. Read-only JSON API plus one HTML page.
Listens on 127.0.0.1 by default; reach it over an SSH tunnel.
"""

from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from dashboard import app_status, health, radio_status

VERSION = "0.1.0-dev"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
}

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NOTORYX OS</title>
<style>
:root{--black:#080808;--charcoal:#242424;--gunmetal:#484848;--steel:#888888;--frost:#E8E8E8}
*{box-sizing:border-box}body{margin:0;background:var(--black);color:var(--frost);font:15px/1.5 system-ui,sans-serif}
header{padding:20px 28px;border-bottom:1px solid var(--charcoal)}h1{margin:0;font-size:20px;letter-spacing:.2em}
header p{margin:2px 0 0;color:var(--steel)}main{display:grid;gap:16px;padding:24px 28px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
section{background:var(--charcoal);border:1px solid var(--gunmetal);border-radius:8px;padding:16px 18px}
h2{margin:0 0 10px;font-size:13px;letter-spacing:.15em;text-transform:uppercase;color:var(--steel)}
dl{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin:0}dt{color:var(--steel)}dd{margin:0}
ul{list-style:none;margin:0;padding:0}li{padding:8px 0;border-top:1px solid var(--gunmetal);overflow-wrap:anywhere}li:first-child{border-top:0}
.tag{display:inline-block;padding:0 8px;border:1px solid var(--steel);border-radius:10px;font-size:12px;margin-left:6px}
.muted{color:var(--steel)}#radio-service{margin:0 0 8px;font-size:13px}
</style></head><body>
<header><h1>NOTORYX OS</h1><p>Raspberry Pi operations</p></header>
<main>
<section aria-labelledby="h-health"><h2 id="h-health">System health</h2><dl id="health"><dt>Loading</dt><dd></dd></dl></section>
<section aria-labelledby="h-radios"><h2 id="h-radios">Radios</h2><p id="radio-service" class="muted"></p><ul id="radios"><li class="muted">Loading</li></ul></section>
<section aria-labelledby="h-apps"><h2 id="h-apps">Applications</h2><ul id="apps"><li class="muted">Loading</li></ul></section>
</main>
<script>
const el=(t,txt,c)=>{const e=document.createElement(t);if(txt!==undefined)e.textContent=txt;if(c)e.className=c;return e};
const gb=b=>b==null?"n/a":(b/1073741824).toFixed(1)+" GB";
function ago(t){if(t==null)return "never";const s=Math.max(0,Math.round(Date.now()/1000-t));return s<90?s+" s ago":Math.round(s/60)+" min ago"}
function live(li,l){if(!l)return;const parts=[l.frames+" packets","last heard "+ago(l.last_frame_at)];
 if(l.last_rssi!=null)parts.push("RSSI "+l.last_rssi+" dBm");if(l.last_snr!=null)parts.push("SNR "+l.last_snr+" dB");
 const dv=l.device||{};const fw=dv.version||dv.model;if(fw)parts.push(fw);li.append(el("div",parts.join(" · "),"muted"));
 if(l.last_error)li.append(el("div",l.last_error,"muted"))}
async function get(p){const r=await fetch(p,{cache:"no-store"});if(!r.ok)throw new Error(p+" "+r.status);return r.json()}
async function refresh(){
 try{const h=await get("/health");const d=document.getElementById("health");d.replaceChildren();
  const rows=[["Host",h.hostname],["Uptime",h.uptime_seconds==null?"n/a":Math.floor(h.uptime_seconds/3600)+" h"],
   ["Load",(h.load_average||[]).join("  ")||"n/a"],["Memory",h.memory?h.memory.used_percent+"% of "+gb(h.memory.total_bytes):"n/a"],
   ["Disk",h.disk?h.disk.used_percent+"% of "+gb(h.disk.total_bytes):"n/a"],["CPU temp",h.cpu_temperature_c==null?"n/a":h.cpu_temperature_c+" °C"]];
  for(const [k,v] of rows){d.append(el("dt",k),el("dd",String(v)))}}catch(e){}
 try{const r=await get("/radios");const u=document.getElementById("radios");u.replaceChildren();
  if(!r.devices.length&&!r.assigned_but_missing.length)u.append(el("li","No USB radios found","muted"));
  const s=r.service||{};document.getElementById("radio-service").textContent=s.running?"Radio service running, receive only":(s.stale?"Radio service stopped":"Radio service off");
  for(const d of r.devices){const li=el("li",d.product||d.path);li.append(el("span",d.protocol||"unassigned","tag"));if(d.live)li.append(el("span",d.live.state,"tag"));li.append(el("div",d.key,"muted"));live(li,d.live);u.append(li)}
  for(const d of r.assigned_but_missing){const li=el("li",d.key);li.append(el("span",d.protocol+" (not connected)","tag"));u.append(li)}}catch(e){}
 try{const a=await get("/apps");const u=document.getElementById("apps");u.replaceChildren();
  for(const x of a.apps){const li=el("li",x.name);li.append(el("span",x.status.replace("_"," "),"tag"));u.append(li)}}catch(e){}
}
refresh();setInterval(refresh,5000);
</script></body></html>
"""


class Config:
    proc_root = os.environ.get("NOTORYX_PROC_ROOT", "/proc")
    sys_root = os.environ.get("NOTORYX_SYS_ROOT", "/sys")
    dev_root = os.environ.get("NOTORYX_DEV_ROOT", "/dev")
    fs_root = os.environ.get("NOTORYX_FS_ROOT", "/")
    assignments = os.environ.get("NOTORYX_ASSIGNMENTS", "/var/lib/notoryx/radio-assignments.json")
    radio_status_file = os.environ.get("NOTORYX_RADIO_STATUS", "/run/notoryx-radio/status.json")


class Handler(BaseHTTPRequestHandler):
    server_version = "NOTORYX-Dashboard"
    sys_version = ""
    config = Config

    def log_message(self, fmt, *args):  # quieter journal
        pass

    def _allowed_host(self) -> bool:
        """Block DNS rebinding: only accept loopback host names."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, indent=2).encode(), "application/json")

    def do_GET(self):
        if not self._allowed_host():
            return self._json(403, {"error": "forbidden host"})
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        c = self.config
        if path == "/":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/health":
            data = health.snapshot(c.proc_root, c.sys_root, c.fs_root)
            data["version"] = VERSION
            return self._json(200, data)
        if path == "/radios":
            return self._json(200, radio_status.inventory(c.sys_root, c.dev_root, c.assignments,
                                                            getattr(c, "radio_status_file", "/nonexistent")))
        if path == "/apps":
            return self._json(200, {"apps": app_status.app_status(c.fs_root)})
        return self._json(404, {"error": "not found"})

    do_HEAD = do_GET

    def _refuse(self):
        self._json(405, {"error": "method not allowed"})

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="NOTORYX OS BLACKOUT dashboard")
    parser.add_argument("--bind", default=os.environ.get("NOTORYX_DASHBOARD_BIND", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("NOTORYX_DASHBOARD_PORT", "8788")))
    args = parser.parse_args(argv)
    httpd = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"NOTORYX dashboard on http://{args.bind}:{args.port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
