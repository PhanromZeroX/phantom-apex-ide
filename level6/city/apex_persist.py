"""Apex OS persistence — OS state survives a restart (2026-12-13).

Step 2 of Kaream's "both, one after the other". Save the ApexOS
runtime state to disk and load it into a FRESH ApexOS instance:

  * JSON file, atomic write (temp file in same dir + os.replace),
    sha256 checksum over the canonical payload stored in the file.
  * Saved: tenant, OS version, generation + all generations
    (manifest/hash/changelog), package registry, component
    registry + versions, custom-function registry metadata,
    capability-key registry METADATA (holder + capability, counts),
    every counter (gates, keys issued/refused, routed, syscalls,
    tool calls/denied, page-ins/outs, storage, fabric, functions,
    network), kernel balances/escrow/services/alerts, AIOS queue /
    contexts / pages / exact store / tool registry, and a Sparks
    ledger figures REFERENCE (entries + balances read live at save
    time — the ledger file itself stays the source of truth).
  * NOT saved, honestly: raw capability token values (secrets stay
    kernel-side; on boot each saved key is RE-ISSUED as a fresh
    token and old tokens are invalid), law functions, component
    entrypoint code, custom-function code. Metadata survives;
    code must be re-registered by the program that owns it. A
    restored custom function refuses with a named reason instead
    of pretending to run.
  * Corruption: checksum mismatch / unreadable JSON / wrong format
    -> load refuses, the target instance is left untouched.
  * Missing file -> clean first boot, no crash, nothing changed.
  * Rollback after restart works: generations are restored whole,
    so updater.rollback() still returns to the prior manifest
    hash-exact.

State path is parameterizable; demo/tests use a temp dir. Nothing
is written into the real city books. No training, no checkpoints.
"""

import hashlib
import json
import os
import secrets
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_display  # noqa: E402
import apex_os  # noqa: E402

FORMAT = "apex-os-state/1"


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, default=str).encode()


def _checksum(payload):
    return hashlib.sha256(_canonical(payload)).hexdigest()


def _jsonable(value):
    try:
        json.dumps(value)
        return value, True
    except (TypeError, ValueError):
        return None, False


# ------------------------------------------------------------------ capture
def state_dict(osys):
    """Everything about the runtime that is safe + meaningful to save."""
    k, a, f, fn, u = (osys.kernel, osys.aios, osys.fabric,
                      osys.functions, osys.updater)
    store, store_omitted = {}, []
    for name, (value, digest) in a._store.items():
        value, ok = _jsonable(value)
        if ok:
            store[name] = {"value": value, "sha256": digest}
        else:
            store_omitted.append(name)
    queue, queue_omitted = [], 0
    for job in a._queue:
        job, ok = _jsonable(job)
        if ok:
            queue.append(job)
        else:
            queue_omitted += 1
    packages = {}
    for name, pkg in u.packages.items():
        packages[name] = {
            "name": pkg["name"], "version": pkg["version"],
            "requires_os": pkg["requires_os"],
            "dependencies": list(pkg["dependencies"]),
            # component code (fn) is not persisted, metadata is
            "components": [{kk: vv for kk, vv in comp.items()
                            if kk != "fn"}
                           for comp in pkg["components"]],
        }
    snap_city = osys.snapshot()["city"]
    sparks_ref = {"entries": snap_city["sparks_entries"],
                  "balances": {}, "escrow_open": {}}
    try:
        entries = json.load(open(os.path.join(
            osys.city_dir, "sparks_ledger.json")))["entries"]
        bal, escrow = {}, {}
        for e in entries:      # same replay rules as sparks.py
            kind, amt, who = e["kind"], int(e["amount"]), e["citizen"]
            if kind in ("mint", "escrow_release", "escrow_refund"):
                bal[who] = bal.get(who, 0) + amt
            elif kind in ("burn", "escrow_hold"):
                bal[who] = bal.get(who, 0) - amt
            elif kind == "transfer":
                bal[who] = bal.get(who, 0) - amt
                bal[e["counterparty"]] = \
                    bal.get(e["counterparty"], 0) + amt
            if kind == "escrow_hold":
                escrow[e["job_id"]] = escrow.get(e["job_id"], 0) + amt
            elif kind in ("escrow_release", "escrow_refund"):
                escrow[e["job_id"]] = escrow.get(e["job_id"], 0) - amt
        sparks_ref = {"entries": len(entries), "balances": bal,
                      "escrow_open": {j: v for j, v in escrow.items()
                                      if v > 0}}
    except Exception:
        pass
    return {
        "tenant": osys.tenant,
        "os_version": apex_os.OS_VERSION,
        "kernel": {
            "keys_issued": k.keys_issued,
            "keys_refused": k.keys_refused,
            "keys_revoked": k.keys_revoked,
            "keys_expired": k.keys_expired,
            "keys_rotated": k.keys_rotated,
            # revocation metadata (holder+capability, no tokens):
            # a revoked pair stays revoked across restart and is
            # never re-issued on boot until explicit reissue_key.
            "keys_revoked_pairs": sorted(
                ({"holder": h, "capability": c}
                 for h, c in k._revoked),
                key=lambda r: (r["holder"], r["capability"])),
            "gates_checked": k.gates_checked,
            # metadata only — raw tokens never touch disk
            "keys_active": sorted(
                ({"holder": r["holder"], "capability": r["capability"],
                  "expires_at": r.get("expires_at")}
                 for r in k._keys.values()),
                key=lambda r: (r["holder"], r["capability"])),
            "law_names": sorted(k._laws),
            "balances": dict(k.balances),
            "sparks_cap": k.sparks_cap,
            "sparks_minted": k.sparks_minted,
            "escrow": dict(k.escrow),
            "services": {n: dict(s) for n, s in k.services.items()},
            "alerts": list(k.alerts),
        },
        "aios": {
            "queue": queue, "queue_omitted": queue_omitted,
            "routed": a.routed,
            "context_slots": a.context_slots,
            "contexts": sorted(a._contexts),
            "context_overflow_refused": a.context_overflow_refused,
            "page_capacity": a.page_capacity,
            "pages": sorted(a._pages),
            "page_ins": a.page_ins, "page_outs": a.page_outs,
            "store": store, "store_omitted": store_omitted,
            "storage_reads": a.storage_reads,
            "storage_writes": a.storage_writes,
            "storage_exact": a.storage_exact,
            "tools": dict(a._tools),
            "tool_calls": a.tool_calls, "tool_denied": a.tool_denied,
            "syscalls": a.syscalls,
            "direct_reach_refused": a.direct_reach_refused,
            "daily_sparks_cap": a.daily_sparks_cap,
            "budget_day": a.budget_day,
            "budget_spent": dict(a.budget_spent),
            "budget_refused": a.budget_refused,
        },
        "fabric": {
            "components": f.manifest(),
            "runs": f.runs, "denied": f.denied,
            "fuel_stops": f.fuel_stops,
        },
        "functions": {
            "registered": fn.manifest(),
            "runs": fn.runs, "denied": fn.denied,
        },
        "updater": {
            "packages": packages,
            "generations": u.generations,
            "current": u.current,
            "staged": u._staged["name"] if u._staged else None,
        },
        "network": {"calls": osys.network_calls,
                    "refused": osys.network_refused},
        # reference only: the sparks ledger file is the truth
        "sparks_reference": sparks_ref,
    }


def save_state(osys, path):
    """Atomic save: temp file in the same directory, then rename."""
    path = Path(path)
    payload = state_dict(osys)
    doc = {"format": FORMAT, "checksum": _checksum(payload),
           "payload": payload}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                               prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(doc, fh, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)      # atomic on the same filesystem
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {"ok": True, "path": str(path),
            "checksum": doc["checksum"],
            "generation": payload["updater"]["current"],
            "bytes": path.stat().st_size}


# ------------------------------------------------------------------- restore
def _function_stub(name):
    def stub(*args, **kwargs):
        return {"ok": False,
                "reason": "function_code_not_persisted",
                "function": name,
                "hint": "re-register the function code after boot"}
    return stub


def load_state(osys, path):
    """Load saved state into osys (a fresh instance, normally).

    Missing file = first boot (instance untouched). Corrupt file =
    refusal (instance untouched). Validation completes BEFORE any
    mutation, so a bad file can never half-restore the OS.
    """
    path = Path(path)
    if not path.exists():
        return {"ok": True, "first_boot": True, "path": str(path),
                "generation": osys.updater.current}
    try:
        doc = json.loads(path.read_text())
    except Exception as exc:
        return {"ok": False, "reason": "state_unreadable",
                "error": f"{type(exc).__name__}: {exc}"}
    if not isinstance(doc, dict) or doc.get("format") != FORMAT \
            or "payload" not in doc or "checksum" not in doc:
        return {"ok": False, "reason": "state_format_unknown"}
    payload = doc["payload"]
    if _checksum(payload) != doc["checksum"]:
        return {"ok": False, "reason": "checksum_mismatch",
                "hint": "state file was tampered with or torn; "
                        "refusing to load"}
    # structural validation before touching the instance
    try:
        k_p, a_p, f_p = payload["kernel"], payload["aios"], \
            payload["fabric"]
        fn_p, u_p, net_p = payload["functions"], payload["updater"], \
            payload["network"]
        generations = u_p["generations"]
        assert generations and u_p["current"] == generations[-1]["gen"]
        for gen in generations:
            assert _checksum(gen["manifest"]) == gen["hash"] or \
                apex_os._hash(gen["manifest"]) == gen["hash"]
    except Exception as exc:
        return {"ok": False, "reason": "state_invalid",
                "error": f"{type(exc).__name__}: {exc}"}

    k, a, f, fn, u = (osys.kernel, osys.aios, osys.fabric,
                      osys.functions, osys.updater)
    osys.tenant = payload["tenant"]

    # kernel: counters exact; keys re-issued fresh (old tokens dead)
    k.keys_issued = k_p["keys_issued"]
    k.keys_refused = k_p["keys_refused"]
    # backward compat: state saved before revocation existed
    k.keys_revoked = k_p.get("keys_revoked", 0)
    k.keys_expired = k_p.get("keys_expired", 0)
    k.keys_rotated = k_p.get("keys_rotated", 0)
    k._revoked = {(r["holder"], r["capability"])
                  for r in k_p.get("keys_revoked_pairs", [])}
    k.gates_checked = k_p["gates_checked"]
    k._keys = {}
    reissued = []
    for rec in k_p["keys_active"]:
        if (rec["holder"], rec["capability"]) in k._revoked:
            continue            # revoked pairs never re-issue
        if rec.get("expires_at") is not None \
                and time.time() >= rec["expires_at"]:
            k.keys_expired += 1   # expired keys stay dead
            continue
        token = "cap_" + secrets.token_hex(8)
        k._keys[token] = {"holder": rec["holder"],
                          "capability": rec["capability"],
                          "issued_at": time.time(),
                          "expires_at": rec.get("expires_at")
                          if rec.get("expires_at") is not None
                          else time.time() + k.default_key_ttl}
        reissued.append({"holder": rec["holder"],
                         "capability": rec["capability"],
                         "key": token})
    k.balances = dict(k_p["balances"])
    k.sparks_cap = k_p["sparks_cap"]
    k.sparks_minted = k_p["sparks_minted"]
    k.escrow = dict(k_p["escrow"])
    k.services = {n: dict(s) for n, s in k_p["services"].items()}
    k.alerts = deque(k_p["alerts"], maxlen=20)

    # AIOS
    a._queue = deque(a_p["queue"])
    a.routed = a_p["routed"]
    a.context_slots = a_p["context_slots"]
    a._contexts = set(a_p["contexts"])
    a.context_overflow_refused = a_p["context_overflow_refused"]
    a.page_capacity = a_p["page_capacity"]
    a._pages = set(a_p["pages"])
    a.page_ins = a_p["page_ins"]
    a.page_outs = a_p["page_outs"]
    a._store = {n: (rec["value"], rec["sha256"])
                for n, rec in a_p["store"].items()}
    a.storage_reads = a_p["storage_reads"]
    a.storage_writes = a_p["storage_writes"]
    a.storage_exact = a_p["storage_exact"]
    a._tools = dict(a_p["tools"])
    a.tool_calls = a_p["tool_calls"]
    a.tool_denied = a_p["tool_denied"]
    a.syscalls = a_p["syscalls"]
    a.direct_reach_refused = a_p["direct_reach_refused"]
    a.daily_sparks_cap = a_p.get("daily_sparks_cap",
                                 a.DAILY_SPARKS_CAP)
    a.budget_day = a_p.get("budget_day")
    a.budget_spent = dict(a_p.get("budget_spent", {}))
    a.budget_refused = a_p.get("budget_refused", 0)

    # fabric: metadata restored; entrypoint code is not persisted
    f.restore_manifest(f_p["components"])
    f.runs, f.denied, f.fuel_stops = (f_p["runs"], f_p["denied"],
                                      f_p["fuel_stops"])

    # functions: metadata restored, code stub refuses honestly
    fn._fns = {n: {"fn": _function_stub(n),
                   "capability": m["capability"],
                   "version": m["version"]}
               for n, m in fn_p["registered"].items()}
    fn.runs, fn.denied = fn_p["runs"], fn_p["denied"]

    # updater: generations whole, so rollback survives the restart
    u.packages = u_p["packages"]
    u.generations = generations
    u.current = u_p["current"]
    u._staged = u.packages.get(u_p["staged"]) if u_p["staged"] else None

    osys.network_calls = net_p["calls"]
    osys.network_refused = net_p["refused"]

    return {"ok": True, "first_boot": False, "path": str(path),
            "generation": u.current,
            "keys_reissued": reissued,
            "law_names_to_reregister": k_p["law_names"],
            "functions_to_reregister": sorted(fn_p["registered"]),
            "sparks_reference": payload["sparks_reference"]}


# ---------------------------------------------------------------------- demo
def main():
    import apex_citizen_wire
    tmp = tempfile.TemporaryDirectory(prefix="apex-persist-")
    state_path = Path(tmp.name) / "apex_os_state.json"
    with apex_citizen_wire.CitizenWire() as wire:
        wire.seed("phantom", 25)
        wire.seed("checker", 5)
        # a custom function + an update, so the restart has
        # registry/generation state worth surviving
        wire.osys.functions.register(
            "shout", lambda text: str(text).upper(), version="1.2.0")
        wire.osys.updater.register_package(
            "display-pack", "1.1.0",
            components=[{"name": "display-pack", "version": "1.1.0",
                         "interface": {"in": "snapshot",
                                       "out": "text"},
                         "permissions": ["syscall"]}])
        wire.osys.updater.stage("display-pack")
        print("update:", wire.osys.updater.apply())

        result = wire.route_citizen_ticket()
        print(f"\nbefore restart: ticket ok={result['ok']} "
              f"result={result['result']} "
              f"balances={result['balances_after']}")
        snap_before = wire.osys.snapshot()
        print(f"counters: gates={snap_before['kernel']['gates_checked']}"
              f" keys={snap_before['kernel']['keys_issued']} "
              f"routed={snap_before['aios']['routed']} "
              f"gen={snap_before['generation']}")
        saved = save_state(wire.osys, state_path)
        print("saved:", saved)

        # ---- restart: a FRESH OS instance loads the state
        fresh = apex_os.ApexOS(city_dir=str(wire.workdir))
        print(f"\nfresh instance before load: "
              f"gates={fresh.kernel.gates_checked} "
              f"gen={fresh.updater.current}")
        loaded = load_state(fresh, state_path)
        print(f"loaded: ok={loaded['ok']} gen={loaded['generation']} "
              f"keys re-issued={len(loaded['keys_reissued'])} "
              f"functions to re-register="
              f"{loaded['functions_to_reregister']}")
        snap_after = fresh.snapshot()
        print(f"counters survived: "
              f"gates={snap_after['kernel']['gates_checked']} "
              f"keys={snap_after['kernel']['keys_issued']} "
              f"routed={snap_after['aios']['routed']} "
              f"gen={snap_after['generation']} "
              f"snapshot identical: {snap_after == snap_before}")
        print("\n== CENTRAL from restored state ==")
        print(apex_display.render_central(snap_after, color=False))

        # ---- one more real event on the restored instance
        wire.osys = fresh
        again = wire.route_citizen_ticket()
        print(f"\nafter restart ticket: ok={again['ok']} "
              f"result={again['result']} "
              f"balances={again['balances_after']}")
        print(f"counters continued: gates "
              f"{again['before']['gates_checked']} -> "
              f"{again['after']['gates_checked']} (not from zero)")

        # ---- rollback after restart (separate fresh instance)
        third = apex_os.ApexOS(city_dir=str(wire.workdir))
        load_state(third, state_path)
        rolled = third.updater.rollback()
        print(f"\nrollback after restart: {rolled}")
        ok = (result["ok"] and again["ok"] and rolled["ok"]
              and snap_after == snap_before)
    tmp.cleanup()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
