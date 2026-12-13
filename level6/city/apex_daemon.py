#!/usr/bin/env python3
"""Apex OS daemon — the city, live and running constantly on a host.

Stdlib HTTP server, no external dependencies. First version is
READ-ONLY by design: it serves live state, it never moves Sparks.
POST /ticket is refused (405) until a capability-key-gated write
path is designed and proven — tickets still go through apex_cli.

Endpoints:
  GET /health            {"ok": true, "online": true, uptime...}
  GET /status            JSON counters / balances / generation
  GET /display/central   neon central display (text)
  GET /display/left      citizens display (text)
  GET /display/right     network & systems display (text)

Auth, honestly: /health is public (host health checks need it).
/status and /display/* require header X-Apex-Key matching env
APEX_DAEMON_KEY when that env var is set — set it on any public
host (Render). Without it, reads are open: fine on localhost /
Codespaces port-forwarding, NOT fine on a public URL. No secret
is ever in code; the key comes from the host environment.

Bind: APEX_DAEMON_HOST (default 0.0.0.0 for hosts) and PORT
(Render convention) or APEX_DAEMON_PORT (default 8765).
State: APEX_OS_STATE or --state, default apex_state.json here.
The daemon boots through apex_cli's auto-load (corrupt state =
refuse to start, never overwrite) and then disables saving:
read-only means the state file is never rewritten by serving.

Heartbeat: writes <state-stem>_heartbeat.json beside the state
file every 2 seconds {pid, started_at, heartbeat_at, port,
generation}. apex_os.snapshot() reads it: fresh (<10s) = ONLINE,
stale/absent = OFFLINE, honestly. On graceful shutdown the
heartbeat is removed, so status flips offline right away; a hard
kill leaves a stale file that ages out in 10 seconds.
"""
import argparse
import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import apex_cli
import apex_display
import apex_persist

HEARTBEAT_FRESH_SECONDS = 10


def heartbeat_path(state_path):
    state_path = Path(state_path)
    return state_path.with_name(state_path.stem + "_heartbeat.json")


def daemon_status(state_path, now=None):
    """Online iff a fresh heartbeat file sits beside the state."""
    now = time.time() if now is None else now
    path = heartbeat_path(state_path)
    try:
        data = json.loads(path.read_text())
        age = now - float(data["heartbeat_at"])
    except Exception:
        return {"online": False, "reason": "no_heartbeat"}
    if age > HEARTBEAT_FRESH_SECONDS:
        return {"online": False, "reason": "stale_heartbeat",
                "heartbeat_age_seconds": round(age, 1),
                "pid": data.get("pid"), "port": data.get("port")}
    return {"online": True, "pid": data.get("pid"),
            "port": data.get("port"),
            "generation": data.get("generation"),
            "started_at": data.get("started_at"),
            "heartbeat_age_seconds": round(age, 1),
            "uptime_seconds": round(now - float(
                data.get("started_at", now)), 1)}


class ApexDaemon:
    def __init__(self, state_path, host="0.0.0.0", port=8765,
                 api_key=None):
        self.state_path = Path(state_path)
        self.host, self.port = host, port
        self.api_key = api_key or None
        self.cli = apex_cli.ApexCLI(self.state_path)
        self.cli.boot()                      # corrupt = refuse
        self.cli._save_disabled = True       # read-only serving
        self.osys = self.cli.osys
        self.osys.state_path = str(self.state_path)
        self.started_at = time.time()
        self._stop = threading.Event()
        self.httpd = None

    # ------------------------------------------------------------ data
    def status(self):
        snap = self.osys.snapshot()
        k, a = snap["kernel"], snap["aios"]
        ref = apex_persist.state_dict(self.osys)["sparks_reference"]
        return {
            "ok": True, "online": True,
            "generation": snap["generation"],
            "os_version": snap["os_version"],
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "counters": {
                "gates": k["gates_checked"],
                "keys_issued": k["keys_issued"],
                "keys_refused": k["keys_refused"],
                "routed": a["routed"], "syscalls": a["syscalls"],
                "tool_calls": a["tool_calls"]},
            "balances": ref["balances"],
            "escrow_open": sum(ref["escrow_open"].values()),
            "sparks_entries": ref["entries"],
            "components": len(snap["fabric"]["components"]),
            "network": snap["network"],
            "daemon": daemon_status(self.state_path),
        }

    def display(self, which):
        render = {"central": apex_display.render_central,
                  "left": apex_display.render_left,
                  "right": apex_display.render_right}[which]
        return render(self.osys.snapshot(), color=False)

    # ------------------------------------------------------- heartbeat
    def _beat(self):
        data = {"pid": os.getpid(), "started_at": self.started_at,
                "heartbeat_at": time.time(), "port": self.port,
                "generation": self.osys.updater.current}
        path = heartbeat_path(self.state_path)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)

    def _heartbeat_loop(self):
        while not self._stop.is_set():
            try:
                self._beat()
            except Exception:
                pass
            self._stop.wait(2)

    # ------------------------------------------------------------ http
    def handler_class(self):
        daemon = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype="application/json"):
                raw = body.encode() if isinstance(body, str) else body
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authed(self):
                if not daemon.api_key:
                    return True
                return self.headers.get("X-Apex-Key") == daemon.api_key

            def do_GET(self):
                if self.path == "/health":
                    return self._send(200, json.dumps({
                        "ok": True, "online": True,
                        "generation": daemon.osys.updater.current,
                        "uptime_seconds": round(
                            time.time() - daemon.started_at, 1)}))
                if not self._authed():
                    return self._send(401, json.dumps(
                        {"ok": False, "reason": "key_required",
                         "hint": "send X-Apex-Key header"}))
                if self.path == "/status":
                    return self._send(200, json.dumps(daemon.status()))
                if self.path.startswith("/display/"):
                    which = self.path.split("/", 2)[2]
                    if which in ("central", "left", "right"):
                        return self._send(200, daemon.display(which),
                                          "text/plain; charset=utf-8")
                return self._send(404, json.dumps(
                    {"ok": False, "reason": "not_found",
                     "routes": ["/health", "/status",
                                "/display/central", "/display/left",
                                "/display/right"]}))

            def do_POST(self):
                return self._send(405, json.dumps(
                    {"ok": False, "reason": "read_only_daemon",
                     "hint": "tickets go through apex_cli until a "
                             "capability-key-gated write path lands"}))

        return Handler

    def serve(self):
        self.httpd = ThreadingHTTPServer(
            (self.host, self.port), self.handler_class())
        self.port = self.httpd.server_address[1]
        self._beat()
        threading.Thread(target=self._heartbeat_loop,
                         daemon=True).start()
        print(f"apex daemon ONLINE http://{self.host}:{self.port} "
              f"gen={self.osys.updater.current} "
              f"state={self.state_path} "
              f"auth={'key' if self.api_key else 'OPEN (localhost only)'}",
              flush=True)
        try:
            self.httpd.serve_forever()
        finally:
            self.shutdown()

    def shutdown(self):
        self._stop.set()
        try:
            heartbeat_path(self.state_path).unlink()
        except FileNotFoundError:
            pass
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd = None


def main(argv=None):
    p = argparse.ArgumentParser(description="Apex OS daemon (read-only)")
    p.add_argument("--state", default=os.environ.get(
        "APEX_OS_STATE", str(HERE / "apex_state.json")))
    p.add_argument("--host", default=os.environ.get(
        "APEX_DAEMON_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(
        os.environ.get("PORT",
                       os.environ.get("APEX_DAEMON_PORT", "8765"))))
    args = p.parse_args(argv)
    daemon = ApexDaemon(args.state, host=args.host, port=args.port,
                        api_key=os.environ.get("APEX_DAEMON_KEY"))

    def _sigterm(_sig, _frame):
        threading.Thread(target=daemon.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _sigterm)
    signal.signal(signal.SIGINT, _sigterm)
    daemon.serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
