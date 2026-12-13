#!/usr/bin/env python3
"""Apex OS daemon — the city, live and running constantly on a host.

Stdlib HTTP server, no external dependencies. Read endpoints
always serve live state. The WRITE path (POST /ticket) is OFF
unless explicitly enabled (--write / APEX_DAEMON_WRITE=1) AND a
daemon key is set — fail closed on a public host. A ticket needs
BOTH keys: X-Apex-Key (host operator) and X-Capability-Key (the
payer's own ledger.spend capability key, checked pre-money;
bogus / wrong-permission / expired / revoked all refuse before
escrow). Operator provisions capability keys via POST /keys
(X-Apex-Key only, token returned once, TTL expiry applies).
Rate limit + request-size cap + audit counters on every write
attempt. Settled tickets save state atomically (apex_persist).

Endpoints:
  GET /health            {"ok": true, "online": true, uptime...}
  GET /status            JSON counters / balances / generation
  GET /display/central   neon central display (text)
  GET /display/left      citizens display (text)
  GET /display/right     network & systems display (text)
  POST /keys             provision capability key (operator)
  POST /ticket           paid citizen ticket (write mode only)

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
import hmac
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


MAX_BODY_BYTES = 8192


class ApexDaemon:
    def __init__(self, state_path, host="0.0.0.0", port=8765,
                 api_key=None, write_enabled=False,
                 rate_limit_per_minute=10):
        self.state_path = Path(state_path)
        self.host, self.port = host, port
        self.api_key = api_key or None
        self.write_enabled = bool(write_enabled)
        self.rate_limit = rate_limit_per_minute
        self._rate = {}          # ip -> [timestamps]
        self._lock = threading.Lock()
        self.audit = {"ticket_requests": 0, "tickets_accepted": 0,
                      "tickets_refused": 0, "keys_provisioned": 0,
                      "rate_limited": 0, "oversize_refused": 0,
                      "auth_refused": 0}
        self.cli = apex_cli.ApexCLI(self.state_path)
        self.cli.boot()                      # corrupt = refuse
        # read-only unless write mode explicitly enabled
        self.cli._save_disabled = not self.write_enabled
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
            "write_enabled": self.write_enabled,
            "audit": dict(self.audit),
            "keys": {"expired": self.osys.kernel.keys_expired,
                     "rotated": self.osys.kernel.keys_rotated},
        }

    # ------------------------------------------------------------ write
    def _rate_ok(self, ip):
        now = time.time()
        hits = [t for t in self._rate.get(ip, [])
                if now - t < 60]
        if len(hits) >= self.rate_limit:
            self._rate[ip] = hits
            return False
        hits.append(now)
        self._rate[ip] = hits
        return True

    def provision_key(self, body):
        holder = str(body.get("holder", ""))
        capability = str(body.get("capability", ""))
        ttl = body.get("ttl_seconds")
        if ttl is not None and (not isinstance(ttl, (int, float))
                                or ttl <= 0 or ttl > 86400):
            return 400, {"ok": False, "reason": "bad_ttl"}
        issued = self.osys.kernel.issue_key(
            holder, capability, ttl_seconds=ttl)
        if not issued.get("ok"):
            return 403, issued
        self.audit["keys_provisioned"] += 1
        return 200, issued

    def run_ticket(self, body, capability_token):
        """Two-key paid ticket. Capability precheck BEFORE money;
        execution through the existing citizen wire; atomic save."""
        payer = str(body.get("payer", "phantom"))
        worker = str(body.get("worker", "checker"))
        expression = str(body.get("expression", "12 * 8 + 6"))
        price = body.get("price", 10)
        if not isinstance(price, int) or isinstance(price, bool) \
                or price <= 0 or price > 1000 \
                or len(expression) > 200 or payer == worker:
            self.audit["tickets_refused"] += 1
            return 400, {"ok": False, "reason": "bad_ticket"}
        if not capability_token:
            self.audit["tickets_refused"] += 1
            return 401, {"ok": False,
                         "reason": "capability_key_required",
                         "hint": "send X-Capability-Key header"}
        with self._lock:
            gate = self.osys.kernel.check_key(
                capability_token, "ledger.spend")
            if not gate.get("ok") or gate.get("holder") != payer:
                self.audit["tickets_refused"] += 1
                return 403, {"ok": False,
                             "reason": gate.get(
                                 "reason", "key_refused"),
                             "refused_at": "capability_gate",
                             "holder": gate.get("holder")}
            wire = self.cli._citizen_wire()
            self.osys = self.cli.osys
            import sparks
            if not sparks.supply_report()["minted_total"]:
                wire.seed("phantom", 25)
                wire.seed("checker", 5)
            result = wire.route_citizen_ticket(
                payer=payer, worker=worker,
                expression=expression, price=price)
            self.osys = self.cli.osys
            self.cli._saved = False
            saved = self.cli.save_if_changed()
            if result.get("ok"):
                self.audit["tickets_accepted"] += 1
            else:
                self.audit["tickets_refused"] += 1
            return (200 if result.get("ok") else 422), {
                "ok": result.get("ok"),
                "ticket_id": result.get("ticket_id"),
                "payer": payer, "worker": worker,
                "expression": expression,
                "result": result.get("result"),
                "price": price, "grade": result.get("grade"),
                "settled": result.get("settled"),
                "balances_before": result.get("balances_before"),
                "balances_after": result.get("balances_after"),
                "conserved": result.get("conserved"),
                "refused_at": result.get("refused_at"),
                "generation": self.osys.updater.current,
                "state_saved": bool(saved),
                "audit": dict(self.audit)}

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
                return hmac.compare_digest(
                    self.headers.get("X-Apex-Key") or "",
                    daemon.api_key)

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
                if self.path not in ("/ticket", "/keys"):
                    return self._send(404, json.dumps(
                        {"ok": False, "reason": "not_found"}))
                if not daemon.write_enabled:
                    return self._send(405, json.dumps(
                        {"ok": False, "reason": "read_only_daemon",
                         "hint": "enable --write / "
                                 "APEX_DAEMON_WRITE=1"}))
                if not daemon.api_key:
                    return self._send(503, json.dumps(
                        {"ok": False,
                         "reason": "write_requires_daemon_key"}))
                if not self._authed():
                    daemon.audit["auth_refused"] += 1
                    return self._send(401, json.dumps(
                        {"ok": False, "reason": "key_required"}))
                if not daemon._rate_ok(self.client_address[0]):
                    daemon.audit["rate_limited"] += 1
                    return self._send(429, json.dumps(
                        {"ok": False, "reason": "rate_limited",
                         "limit_per_minute": daemon.rate_limit}))
                length = int(self.headers.get(
                    "Content-Length") or 0)
                if length > MAX_BODY_BYTES:
                    daemon.audit["oversize_refused"] += 1
                    return self._send(413, json.dumps(
                        {"ok": False, "reason": "body_too_large",
                         "max_bytes": MAX_BODY_BYTES}))
                try:
                    body = json.loads(
                        self.rfile.read(length) or b"{}")
                    assert isinstance(body, dict)
                except Exception:
                    return self._send(400, json.dumps(
                        {"ok": False, "reason": "bad_json"}))
                if self.path == "/keys":
                    code, out = daemon.provision_key(body)
                    return self._send(code, json.dumps(out))
                daemon.audit["ticket_requests"] += 1
                code, out = daemon.run_ticket(
                    body, self.headers.get("X-Capability-Key"))
                return self._send(code, json.dumps(out))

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
              f"auth={'key' if self.api_key else 'OPEN (localhost only)'} "
              f"write={'ON' if self.write_enabled else 'off'}",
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
    p = argparse.ArgumentParser(
        description="Apex OS daemon (read + gated write)")
    p.add_argument("--write", action="store_true",
                   default=os.environ.get(
                       "APEX_DAEMON_WRITE") == "1",
                   help="enable POST /ticket + /keys "
                        "(requires APEX_DAEMON_KEY)")
    p.add_argument("--state", default=os.environ.get(
        "APEX_OS_STATE", str(HERE / "apex_state.json")))
    p.add_argument("--host", default=os.environ.get(
        "APEX_DAEMON_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(
        os.environ.get("PORT",
                       os.environ.get("APEX_DAEMON_PORT", "8765"))))
    args = p.parse_args(argv)
    daemon = ApexDaemon(args.state, host=args.host, port=args.port,
                        api_key=os.environ.get("APEX_DAEMON_KEY"),
                        write_enabled=args.write)

    def _sigterm(_sig, _frame):
        threading.Thread(target=daemon.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _sigterm)
    signal.signal(signal.SIGINT, _sigterm)
    daemon.serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
