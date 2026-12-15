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
  POST /state/import     adopt signed state bundle (operator +
                         APEX_SYNC_KEY signature; rollback refused;
                         body {"bundle": {...}} or bundle itself)
  POST /state/import-url fetch signed bundle JSON from an https
                         URL (operator; 4MiB cap; same signature /
                         rollback verification; body {"url": "..."})
  GET /state/export      signed bundle (operator only)
  POST /ticket           paid citizen ticket (write mode only);
                         body tool: calculate (default) | get_time |
                         get_date | read_text_file | list_files | scale_image |
                         run_diagnostics | word_stats | seal_record
                         (function tools also need X-Function-Key:
                         function.run / function.admin),
                         optional sandbox-relative path for the
                         file/census tools. Same two-key gating,
                         sandbox guards run pre-money inside the
                         wires, verification failure refunds.

Auth, honestly: /health is public (host health checks need it).
/status and /display/* require header X-Apex-Key matching env
APEX_DAEMON_KEY when that env var is set — set it on any public
host (Render). Without it, reads are open: fine on localhost /
Codespaces port-forwarding, NOT fine on a public URL. No secret
is ever in code; the key comes from the host environment.

Bind: APEX_DAEMON_HOST (default 0.0.0.0 for hosts) and PORT
(Render convention) or APEX_DAEMON_PORT (default 8765).
State: APEX_OS_STATE or --state, default apex_state.json here.
Boot re-import (self-heal): if APEX_BUNDLE_URL is set, the daemon
fetches that signed bundle at boot through the exact
/state/import-url guards (https only, 4MiB cap, no redirects,
APEX_SYNC_KEY signature, generation must be HIGHER — equal /
rollback refused) and adopts it before serving. Any failure
(fetch, signature, rollback, missing sync key) is logged and
the daemon still serves its current state; no env = no-op.
Outcome is in /status as boot_import + audit counters. The
bundle URL itself is never logged or served (host only).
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
import ipaddress
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import apex_cli
import apex_display
import apex_persist
import apex_state_sync

HEARTBEAT_FRESH_SECONDS = 10
_UNSET = object()  # arg not passed -> read env; None/"" = off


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
MAX_BUNDLE_BYTES = 4 * 1024 * 1024  # signed state bundle cap
MAX_IMPORT_URL_CHARS = 2048


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # 3xx surfaces as HTTPError; never follow


def fetch_bundle_url(url):
    """Fetch bundle JSON bytes from an https URL only.

    Refuses non-https, credentialed URLs, and literal
    private/loopback/link-local/reserved IPs before any network
    I/O. Redirects are never followed (an https URL must not
    bounce the daemon to http or an internal address). Body is
    capped at MAX_BUNDLE_BYTES (read cap+1, then refuse).
    Raises ValueError(reason) for refusals, OSError/URLError
    for transport failures."""
    if not isinstance(url, str) or not url \
            or len(url) > MAX_IMPORT_URL_CHARS:
        raise ValueError("bad_url")
    parts = urllib.parse.urlparse(url)
    if parts.scheme != "https":
        raise ValueError("https_required")
    if not parts.hostname or parts.username or parts.password:
        raise ValueError("bad_url")
    try:
        ip = ipaddress.ip_address(parts.hostname)
    except ValueError:
        ip = None
    if ip is not None and (ip.is_private or ip.is_loopback
                           or ip.is_link_local or ip.is_reserved
                           or ip.is_multicast or ip.is_unspecified):
        raise ValueError("private_address_refused")
    req = urllib.request.Request(
        url, headers={"Accept": "application/json",
                      "User-Agent": "apex-daemon/state-import"})
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(req, timeout=15) as resp:
        declared = resp.headers.get("Content-Length")
        if declared is not None:
            try:
                if int(declared) > MAX_BUNDLE_BYTES:
                    raise ValueError("bundle_too_large")
            except ValueError as exc:
                if str(exc) == "bundle_too_large":
                    raise
        raw = resp.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("bundle_too_large")
    return raw


class ApexDaemon:
    TICKET_TOOLS = ("calculate", "get_time", "get_date",
                    "read_text_file", "list_files", "scale_image",
                    "run_diagnostics", "word_stats", "seal_record")
    FUNCTION_CAPS = {"word_stats": "function.run",
                     "seal_record": "function.admin"}
    MAX_FILE_BYTES = 65536
    MAX_CENSUS_ENTRIES = 200

    def __init__(self, state_path, host="0.0.0.0", port=8765,
                 api_key=None, write_enabled=False,
                 rate_limit_per_minute=10,
                 allow_test_sabotage=False, sync_key=_UNSET,
                 fetch_bundle=None, bundle_url=_UNSET):
        # allow_test_sabotage: local tests only, never set by main();
        # lets a test prove verification-failure refund over HTTP.
        # fetch_bundle: test seam for /state/import-url (callable
        # url -> bytes); main() always uses fetch_bundle_url.
        # sync_key / bundle_url: _UNSET reads APEX_SYNC_KEY /
        # APEX_BUNDLE_URL from env (boot self-heal); explicit
        # None/"" disables. main() passes env values explicitly.
        self.allow_test_sabotage = allow_test_sabotage
        self.fetch_bundle = fetch_bundle or fetch_bundle_url
        self.state_path = Path(state_path)
        self.host, self.port = host, port
        self.api_key = api_key or None
        if sync_key is _UNSET:
            sync_key = os.environ.get("APEX_SYNC_KEY")
        self.sync_key = sync_key or None
        if bundle_url is _UNSET:
            bundle_url = os.environ.get("APEX_BUNDLE_URL")
        self.bundle_url = (str(bundle_url).strip()
                           if bundle_url else None) or None
        self.write_enabled = bool(write_enabled)
        self.rate_limit = rate_limit_per_minute
        self._rate = {}          # ip -> [timestamps]
        self._lock = threading.Lock()
        self.audit = {"ticket_requests": 0, "tickets_accepted": 0,
                      "tickets_refused": 0, "keys_provisioned": 0,
                      "rate_limited": 0, "oversize_refused": 0,
                      "auth_refused": 0, "state_imports": 0,
                      "state_import_refused": 0,
                      "state_import_url_requests": 0,
                      "state_import_url_refused": 0,
                      "state_exports": 0,
                      "boot_import_attempts": 0,
                      "boot_imports": 0,
                      "boot_import_refused": 0}
        self.cli = apex_cli.ApexCLI(self.state_path)
        self.cli.boot()                      # corrupt = refuse
        # read-only unless write mode explicitly enabled
        self.cli._save_disabled = not self.write_enabled
        self.osys = self.cli.osys
        self.osys.state_path = str(self.state_path)
        self.started_at = time.time()
        self._stop = threading.Event()
        self.httpd = None
        self.boot_import = {"attempted": False, "ok": False,
                            "reason": "no_bundle_url",
                            "generation": self.osys.updater.current}
        if self.bundle_url:
            self._boot_reimport()

    def _boot_reimport(self):
        """Boot self-heal: APEX_BUNDLE_URL set -> fetch + adopt
        via the exact /state/import-url path (guards, signature,
        higher-generation-only). Never raises: any failure logs
        honestly and the daemon serves its current state."""
        before = self.osys.updater.current
        host = urllib.parse.urlparse(self.bundle_url).hostname
        self.audit["boot_import_attempts"] += 1
        # Latest-pointer: APEX_BUNDLE_URL in a dashboard can go
        # stale (pinned to an old generation file). If it names a
        # .json bundle, try the sibling apex-bundle-latest.json
        # first; signature + higher-generation guards still decide,
        # and the configured URL remains the fallback.
        candidates = [self.bundle_url]
        parts = urllib.parse.urlparse(self.bundle_url)
        if parts.path.endswith(".json") and not parts.path.endswith(
                "apex-bundle-latest.json"):
            latest = urllib.parse.urlunparse(parts._replace(
                path=parts.path.rsplit("/", 1)[0]
                + "/apex-bundle-latest.json"))
            candidates = [latest, self.bundle_url]
        code, out = 0, {"ok": False, "reason": "no_candidate"}
        for candidate in candidates:
            try:
                code, out = self.import_state_url(
                    {"url": candidate})
            except Exception as exc:  # fetcher/import blew up
                code, out = 0, {"ok": False,
                                "reason": "boot_import_failed",
                                "error": f"{type(exc).__name__}: {exc}"}
                try:
                    self._reload()  # serve whatever state holds
                except Exception:
                    pass  # keep prior in-memory OS
            if out.get("ok") and code == 200:
                break
        error = out.get("error")
        if error and self.bundle_url in str(error):
            error = str(error).replace(self.bundle_url,
                                       "<bundle-url>")
        adopted = bool(out.get("ok")) and code == 200
        self.boot_import = {
            "attempted": True, "ok": adopted,
            "adopted": adopted,
            "reason": None if adopted else out.get("reason"),
            "error": error,
            "source": "boot-bundle-url", "url_host": host,
            "generation_before": before,
            "generation": self.osys.updater.current,
            "bundle_generation": out.get("bundle_generation",
                                         out.get("generation")
                                         if adopted else None),
            "fetched_bytes": out.get("fetched_bytes")}
        if adopted:
            self.audit["boot_imports"] += 1
            print(f"apex daemon boot re-import: adopted "
                  f"generation {before} -> "
                  f"{self.osys.updater.current} from {host}",
                  flush=True)
        else:
            self.audit["boot_import_refused"] += 1
            print(f"apex daemon boot re-import FAILED "
                  f"({self.boot_import['reason']}"
                  f"{': ' + str(error) if error else ''}); "
                  f"serving current generation "
                  f"{self.osys.updater.current}", flush=True)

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
            "boot_import": dict(self.boot_import),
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

    def run_ticket(self, body, capability_token, function_token=None):
        """Two-key paid ticket. Capability precheck BEFORE money;
        execution through the existing citizen wires (calculate /
        get_time / get_date / read_text_file / list_files), each
        with its own verification + refund path and sandbox guards
        pre-money; atomic save on settle/refund."""
        payer = str(body.get("payer", "phantom"))
        worker = str(body.get("worker", "checker"))
        tool = str(body.get("tool", "calculate"))
        expression = str(body.get("expression", "12 * 8 + 6"))
        path = body.get("path")
        output = body.get("output")
        target = body.get("target")
        scope = body.get("scope")
        text = body.get("text")
        price = body.get("price", 10)
        sabotage = bool(body.get("sabotage")) \
            and self.allow_test_sabotage
        if tool not in self.TICKET_TOOLS \
                or not isinstance(price, int) \
                or isinstance(price, bool) \
                or price <= 0 or price > 1000 \
                or len(expression) > 200 or payer == worker \
                or (path is not None and (not isinstance(path, str)
                                          or len(path) > 300)) \
                or (output is not None and
                    (not isinstance(output, str)
                     or len(output) > 300)) \
                or (target is not None and
                    (not isinstance(target, str)
                     or len(target) > 20)) \
                or (scope is not None and
                    (not isinstance(scope, str) or len(scope) > 50)) \
                or (text is not None and
                    (not isinstance(text, str) or len(text) > 2000)):
            self.audit["tickets_refused"] += 1
            return 400, {"ok": False, "reason": "bad_ticket",
                         "tools": list(self.TICKET_TOOLS)}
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
            if tool in self.FUNCTION_CAPS:
                # Per-function permission: payer presents own key
                # for exactly this function's capability
                # (function.run word_stats / function.admin
                # seal_record), checked pre-money.
                if not function_token:
                    self.audit["tickets_refused"] += 1
                    return 401, {"ok": False,
                                 "reason":
                                     "function_key_required",
                                 "capability":
                                     self.FUNCTION_CAPS[tool],
                                 "hint": "send X-Function-Key "
                                         "header"}
                fgate = self.osys.kernel.check_key(
                    function_token, self.FUNCTION_CAPS[tool])
                if not fgate.get("ok") or \
                        fgate.get("holder") != payer:
                    self.audit["tickets_refused"] += 1
                    return 403, {"ok": False,
                                 "reason": fgate.get(
                                     "reason", "key_refused"),
                                 "refused_at": "function_gate",
                                 "capability":
                                     self.FUNCTION_CAPS[tool],
                                 "holder": fgate.get("holder")}
            wire = self.cli._citizen_wire()
            self.osys = self.cli.osys
            import sparks
            if not sparks.supply_report()["minted_total"]:
                wire.seed("phantom", 25)
                wire.seed("checker", 5)
            # Daemon-side size cap for file reads, pre-money (the
            # wire's own sandbox guard also runs pre-money).
            if tool == "read_text_file":
                import apex_file_wire
                ok, detail = apex_file_wire.validate_sandbox_path(
                    path or apex_file_wire.DEFAULT_PATH)
                if ok and detail["bytes"] > self.MAX_FILE_BYTES:
                    self.audit["tickets_refused"] += 1
                    return 413, {"ok": False,
                                 "reason": "file_too_large",
                                 "refused_at": "sandbox_guard",
                                 "bytes": detail["bytes"],
                                 "max_bytes": self.MAX_FILE_BYTES}
            if tool == "get_time":
                result = wire.route_time_ticket(
                    payer=payer, worker=worker, price=price,
                    sabotage=sabotage)
            elif tool == "get_date":
                result = wire.route_date_ticket(
                    payer=payer, worker=worker, price=price,
                    sabotage=sabotage)
            elif tool == "read_text_file":
                import apex_file_wire
                result = wire.route_file_ticket(
                    payer=payer, worker=worker,
                    path=path or apex_file_wire.DEFAULT_PATH,
                    price=price, sabotage=sabotage)
            elif tool == "list_files":
                result = wire.route_census_ticket(
                    payer=payer, worker=worker,
                    path=path or "", price=price,
                    sabotage=sabotage)
            elif tool == "scale_image":
                import apex_write_wire
                result = wire.route_write_ticket(
                    payer=payer, worker=worker,
                    path=path or apex_write_wire.DEFAULT_PATH,
                    output=output or
                    apex_write_wire.DEFAULT_OUTPUT,
                    target=target or apex_write_wire.DEFAULT_TARGET,
                    price=price, sabotage=sabotage)
            elif tool == "run_diagnostics":
                import apex_diag_wire
                result = wire.route_diag_ticket(
                    payer=payer, worker=worker,
                    scope=scope or apex_diag_wire.DEFAULT_SCOPE,
                    price=price, sabotage=sabotage)
            elif tool in ("word_stats", "seal_record"):
                import apex_admin_wire
                import apex_function_wire
                wire.ensure_all_functions()
                if tool == "seal_record":
                    result = wire.route_admin_ticket(
                        payer=payer, worker=worker,
                        text=text or
                        apex_admin_wire.DEFAULT_SEAL_TEXT,
                        price=price, sabotage=sabotage)
                else:
                    result = wire.route_function_ticket(
                        payer=payer, worker=worker,
                        text=text or apex_function_wire.DEFAULT_TEXT,
                        price=price, sabotage=sabotage)
            else:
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
            out = {
                "ok": result.get("ok"),
                "ticket_id": result.get("ticket_id"),
                "tool": tool,
                "payer": payer, "worker": worker,
                "expression": expression if tool == "calculate"
                else None,
                "path": result.get("path", path),
                "result": result.get("result"),
                "price": price, "grade": result.get("grade"),
                "settled": result.get("settled"),
                "balances_before": result.get("balances_before"),
                "balances_after": result.get("balances_after"),
                "conserved": result.get("conserved"),
                "refused_at": result.get("refused_at"),
                "step": result.get("step"),
                "generation": self.osys.updater.current,
                "state_saved": bool(saved),
                "audit": dict(self.audit)}
            for extra in ("sha256", "digest", "counts", "entries",
                          "gone", "output", "output_size", "scope",
                          "checks", "verdict", "function"):
                if result.get(extra) is not None:
                    out[extra] = result[extra]
            if isinstance(out.get("entries"), list) \
                    and len(out["entries"]) > \
                    self.MAX_CENSUS_ENTRIES:
                out["entries"] = out["entries"][
                    :self.MAX_CENSUS_ENTRIES]
                out["entries_truncated"] = True
            return (200 if result.get("ok") else 422), out

    def _reload(self):
        """Reboot OS in-process from state file (after import)."""
        try:
            self.cli.close()
        except Exception:
            pass
        self.cli = apex_cli.ApexCLI(self.state_path)
        self.cli.boot()
        self.cli._save_disabled = not self.write_enabled
        self.osys = self.cli.osys
        self.osys.state_path = str(self.state_path)

    def import_state(self, body):
        """POST /state/import: operator-gated in handler; here the
        signature + generation rollback checks run inside
        apex_state_sync before anything writes. RSA bundles
        verify against the pinned public key (no shared secret
        on the host); legacy HMAC bundles need APEX_SYNC_KEY.
        On adopt, OS reloads in-process so status/tickets
        continue at the imported generation without a restart."""
        bundle = body.get("bundle", body)
        if not isinstance(bundle, dict):
            self.audit["state_import_refused"] += 1
            return 400, {"ok": False, "reason": "bad_bundle"}
        with self._lock:
            # Old in-memory OS must never auto-save over the
            # imported state at process exit.
            self.cli._save_disabled = True
            try:
                self.cli.close()
            except Exception:
                pass
            result = apex_state_sync.import_bundle_dict(
                bundle, self.state_path, self.sync_key)
            self._reload()
            if not result.get("ok"):
                self.audit["state_import_refused"] += 1
                return 422, {**result,
                             "generation":
                                 self.osys.updater.current,
                             "audit": dict(self.audit)}
            self.audit["state_imports"] += 1
            snap = self.status()
            return 200, {**result, "adopted": True,
                         "counters": snap["counters"],
                         "balances": snap["balances"],
                         "sparks_entries": snap["sparks_entries"],
                         "audit": dict(self.audit)}

    def import_state_url(self, body):
        """POST /state/import-url {"url": "https://..."}:
        operator-gated in handler. Fetches signed bundle JSON
        (https only, 4MiB cap, no redirects), then the exact
        /state/import path runs APEX_SYNC_KEY signature +
        generation-rollback verification before anything writes;
        on adopt the OS reloads in-process. Accepts the bundle
        itself or the GET /state/export envelope {"bundle": ...}.
        Audit: state_import_url_requests/refused here, plus
        state_imports/state_import_refused from import_state."""
        self.audit["state_import_url_requests"] += 1

        def refuse(code, reason, **extra):
            self.audit["state_import_url_refused"] += 1
            return code, {"ok": False, "reason": reason,
                          "generation": self.osys.updater.current,
                          "audit": dict(self.audit), **extra}

        # No sync-key gate here: RSA bundles need none, and
        # apex_state_sync refuses legacy HMAC bundles without it.
        url = body.get("url")
        # Scheme/shape check here too, so a monkeypatched/test
        # fetcher can never smuggle http past the door.
        if not isinstance(url, str) or not url \
                or len(url) > MAX_IMPORT_URL_CHARS:
            return refuse(400, "bad_url")
        if urllib.parse.urlparse(url).scheme != "https":
            return refuse(400, "https_required",
                          hint="bundle URL must be https")
        try:
            raw = self.fetch_bundle(url)
        except ValueError as exc:
            reason = str(exc) or "fetch_refused"
            return refuse(413 if reason == "bundle_too_large"
                          else 400, reason,
                          max_bytes=MAX_BUNDLE_BYTES)
        except Exception as exc:
            return refuse(502, "bundle_fetch_failed",
                          error=f"{type(exc).__name__}: {exc}")
        if isinstance(raw, str):
            raw = raw.encode()
        if not isinstance(raw, (bytes, bytearray)):
            return refuse(502, "bundle_fetch_failed",
                          error="fetcher returned non-bytes")
        if len(raw) > MAX_BUNDLE_BYTES:
            return refuse(413, "bundle_too_large",
                          max_bytes=MAX_BUNDLE_BYTES,
                          bytes=len(raw))
        try:
            fetched = json.loads(raw)
            assert isinstance(fetched, dict)
        except Exception as exc:
            return refuse(422, "bundle_unreadable",
                          error=f"{type(exc).__name__}: {exc}")
        bundle = fetched.get("bundle", fetched)
        if not isinstance(bundle, dict):
            return refuse(422, "bad_bundle")
        code, out = self.import_state({"bundle": bundle})
        if code != 200:
            self.audit["state_import_url_refused"] += 1
            out = {**out, "audit": dict(self.audit)}
        return code, {**out, "source": "import-url",
                      "fetched_bytes": len(raw)}

    def export_state(self):
        """GET /state/export (operator only in handler)."""
        if not self.sync_key:
            return 503, {"ok": False,
                         "reason": "sync_key_required",
                         "hint": "set APEX_SYNC_KEY on host"}
        with self._lock:
            if self.write_enabled:
                self.cli._saved = False
                self.cli.save_if_changed()
                if not self.state_path.exists():
                    apex_persist.save_state(
                        self.osys, self.state_path)
            made = apex_state_sync.export_bundle_dict(
                self.state_path, self.sync_key)
            if not made.get("ok"):
                return 422, made
            self.audit["state_exports"] += 1
            return 200, {"ok": True,
                         "generation": made["generation"],
                         "sha256": made["sha256"],
                         "tenant_files": made["tenant_files"],
                         "bundle": made["bundle"]}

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
                if self.path == "/state/export":
                    if not daemon.api_key:
                        return self._send(503, json.dumps(
                            {"ok": False, "reason":
                             "export_requires_daemon_key"}))
                    code, out = daemon.export_state()
                    return self._send(code, json.dumps(out))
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
                if self.path not in ("/ticket", "/keys",
                                     "/state/import",
                                     "/state/import-url"):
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
                cap_bytes = MAX_BUNDLE_BYTES \
                    if self.path == "/state/import" \
                    else MAX_BODY_BYTES
                if length > cap_bytes:
                    daemon.audit["oversize_refused"] += 1
                    return self._send(413, json.dumps(
                        {"ok": False, "reason": "body_too_large",
                         "max_bytes": cap_bytes}))
                try:
                    body = json.loads(
                        self.rfile.read(length) or b"{}")
                    assert isinstance(body, dict)
                except Exception:
                    return self._send(400, json.dumps(
                        {"ok": False, "reason": "bad_json"}))
                if self.path == "/state/import":
                    code, out = daemon.import_state(body)
                    return self._send(code, json.dumps(out))
                if self.path == "/state/import-url":
                    code, out = daemon.import_state_url(body)
                    return self._send(code, json.dumps(out))
                if self.path == "/keys":
                    code, out = daemon.provision_key(body)
                    return self._send(code, json.dumps(out))
                daemon.audit["ticket_requests"] += 1
                code, out = daemon.run_ticket(
                    body, self.headers.get("X-Capability-Key"),
                    function_token=self.headers.get(
                        "X-Function-Key"))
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
                        write_enabled=args.write,
                        sync_key=os.environ.get("APEX_SYNC_KEY"),
                        bundle_url=os.environ.get(
                            "APEX_BUNDLE_URL"))

    def _sigterm(_sig, _frame):
        threading.Thread(target=daemon.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _sigterm)
    signal.signal(signal.SIGINT, _sigterm)
    daemon.serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
