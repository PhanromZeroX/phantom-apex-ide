"""Apex OS census wire — sixth ticket type: list_files (2026-12-13).

Kaream said "Proceed": install both update packages at the
permanent home, then wire a sixth tool. Registry inspection:
`list_files` is a real registered builtin (live, allowance
"sandbox directory only"). It takes a sandbox-relative `path`
("" = sandbox root) and returns the Land Registry census card:
numbered entries (name, type, size, mtime, hub descriptor,
NEW/CHANGED/GONE/SAME stamp vs the previous survey), the GONE
list, stamp counts, taken_at. hub._sandbox_path scopes it to
purple-phantom-model/sandbox/; this wire guards stricter,
BEFORE ticket/money/execution: "" or a sandbox-relative
existing directory only; no "..", no absolute paths, no "~",
no "file #n" references, resolved path inside the sandbox
(commonpath), a file path is refused (census is of a folder).

Verification is real and independent: at intake the wire takes
its own listing of the actual sandbox folder and predicts the
full card — entries with n/name/type/size/mtime/descriptor,
stamps predicted from the previous Land Registry survey on
disk, GONE list, counts. Escrow pays ONLY if the delivered
card matches that prediction exactly AND still matches a fresh
independent listing at verify time (names/types/sizes/mtimes/
descriptors). taken_at must parse and sit within 10 minutes
of the real clock. The note text is checked present; its
wording is hub prose, not cargo. Hashes: list_files does not
return content hashes, so none are claimed — size+mtime+
descriptor is everything the tool returns that can be checked,
and all of it is checked.

Honest side effect: a real list_files call updates
land_registry.json (the hub's own survey bookkeeping, as it
always does) and appends to the hub power log. Ticket money
runs on the tenant ledger only; real sparks_ledger.json is
never written. No training, no checkpoints.
"""

import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_citizen_wire  # noqa: E402,F401  (dispatch chain)
import apex_date_wire  # noqa: E402,F401  (dispatch chain)
import apex_file_wire  # noqa: E402,F401  (dispatch chain)
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402,F401  (dispatch chain)
import apex_write_wire  # noqa: E402
import hub  # noqa: E402
import landregistry  # noqa: E402
import sparks  # noqa: E402

LABEL_CENSUS = "list_files"
DEFAULT_PATH = ""           # sandbox root
TAKEN_AT_WINDOW_SECONDS = 600
counters = apex_hub_wire.counters

# Descriptor rules replicated from landregistry so the wire's
# independent listing predicts the card without calling it.
_DESCRIPTORS = {
    ".md": "markdown note", ".txt": "text file",
    ".json": "data file (JSON)", ".jsonl": "data file (JSON lines)",
    ".py": "python script", ".lua": "lua script",
    ".png": "image (PNG)", ".jpg": "image (JPEG)",
    ".jpeg": "image (JPEG)", ".wav": "audio (WAV)",
    ".mp3": "audio (MP3)", ".zip": "archive (ZIP)",
}


def _human_size(n):
    if n is None:
        return ""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return (f"{size:.0f} {unit}" if unit == "B"
                    else f"{size:.1f} {unit}")
        size /= 1024
    return f"{n} B"


def _describe(entry_path, is_dir, size):
    if is_dir:
        return "folder"
    kind = _DESCRIPTORS.get(entry_path.suffix.lower(), "file")
    return f"{kind}, {_human_size(size)}" if size is not None else kind


def _inside_sandbox(rel):
    sandbox = hub.SANDBOX.resolve()
    resolved = (sandbox / rel).resolve() if rel else sandbox
    if os.path.commonpath([str(sandbox), str(resolved)]) != str(sandbox):
        return None
    return resolved


def validate_census_path(path=DEFAULT_PATH):
    """Strict pre-money guard. (ok, detail)."""
    if path is None:
        path = DEFAULT_PATH
    if not isinstance(path, str):
        return False, {"reason": "bad_path", "path": path}
    if path.strip() != path or "\x00" in path:
        return False, {"reason": "bad_path", "path": path}
    if path:
        p = Path(path)
        if p.is_absolute() or path.startswith("~"):
            return False, {"reason": "absolute_path_refused",
                           "path": path}
        if ".." in p.parts:
            return False, {"reason": "path_traversal_refused",
                           "path": path}
        if path.lower().startswith("file #") or path.startswith("#"):
            return False, {"reason": "registry_reference_refused",
                           "path": path}
    resolved = _inside_sandbox(path)
    if resolved is None:
        return False, {"reason": "outside_sandbox_refused",
                       "path": path}
    if not resolved.exists():
        return False, {"reason": "no_such_sandbox_folder",
                       "path": path}
    if not resolved.is_dir():
        return False, {"reason": "not_a_folder_refused",
                       "path": path}
    return True, {"path": path, "resolved": str(resolved)}


def _previous_entries(path):
    """Previous Land Registry survey entries for this folder,
    read from disk (the stamp baseline). [] if none/corrupt."""
    try:
        data = json.loads(landregistry.STATE_PATH.read_text())
        return data.get("surveys", {}).get(path, {}).get(
            "entries", [])
    except Exception:
        return []


def independent_census(path=DEFAULT_PATH, previous=None):
    """The wire's own listing of the actual sandbox folder,
    predicting the full Land Registry card (minus taken_at)."""
    resolved = _inside_sandbox(path)
    if previous is None:
        previous = _previous_entries(path)
    before = {e["name"]: e for e in previous}
    entries = []
    for child in sorted(resolved.iterdir(), key=lambda p: p.name):
        stat = child.stat()
        is_dir = child.is_dir()
        size = None if is_dir else stat.st_size
        mtime = datetime.fromtimestamp(
            stat.st_mtime).isoformat(timespec="seconds")
        old = before.get(child.name)
        if old is None:
            stamp = "NEW"
        elif old.get("size") != size or old.get("mtime") != mtime:
            stamp = "CHANGED"
        else:
            stamp = "SAME"
        entries.append({
            "n": len(entries) + 1,
            "name": child.name,
            "type": "dir" if is_dir else (
                child.suffix.lower().lstrip(".") or "file"),
            "size": size,
            "mtime": mtime,
            "descriptor": _describe(child, is_dir, size),
            "stamp": stamp,
        })
    now_names = {e["name"] for e in entries}
    gone = [{"name": e["name"], "was_n": e["n"], "stamp": "GONE"}
            for e in previous if e["name"] not in now_names]
    counts = {"NEW": 0, "CHANGED": 0, "SAME": 0, "GONE": len(gone)}
    for e in entries:
        counts[e["stamp"]] += 1
    return {"path": path, "entries": entries, "gone": gone,
            "counts": counts}


def census_digest(card):
    """Stable sha256 over the checkable card fields."""
    payload = {k: card.get(k)
               for k in ("path", "entries", "gone", "counts")}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True).encode()).hexdigest()


def verify_census(card, expected):
    """Delivered card vs intake prediction + fresh listing.
    Returns (ok, detail). Everything list_files returns that
    can be checked is checked; taken_at window-checked."""
    if not isinstance(card, dict):
        return False, {"reason": "card_not_a_dict"}
    problems = []
    if card.get("path") != expected["path"]:
        problems.append("path")
    if card.get("entries") != expected["entries"]:
        problems.append("entries")
    if card.get("gone") != expected["gone"]:
        problems.append("gone")
    if card.get("counts") != expected["counts"]:
        problems.append("counts")
    # Fresh independent listing at verify time: the folder must
    # still be exactly what the card claims (stamps aside, since
    # this very survey just became the new baseline).
    fresh = independent_census(expected["path"], previous=[])
    strip = lambda es: [{k: e[k] for k in
                         ("n", "name", "type", "size", "mtime",
                          "descriptor")} for e in es]
    if strip(card.get("entries") or []) != strip(fresh["entries"]):
        problems.append("fresh_listing")
    taken_at = card.get("taken_at")
    try:
        taken = datetime.fromisoformat(taken_at)
        if abs((datetime.now() - taken).total_seconds()) \
                > TAKEN_AT_WINDOW_SECONDS:
            problems.append("taken_at_stale")
    except Exception:
        problems.append("taken_at_unparseable")
    if not card.get("note"):
        problems.append("note_missing")
    return (not problems), {"problems": problems,
                            "digest": census_digest(card),
                            "expected_digest":
                                census_digest(expected)}


class CensusWire(apex_write_wire.WriteWire):
    """WriteWire plus list_files (all six tools)."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_CENSUS, self._worker)
        self.pipe.register_verifier(LABEL_CENSUS,
                                    self._census_verifier)
        self.osys.aios.register_tool(LABEL_CENSUS, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_CENSUS:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        worker = cargo.get("worker", "checker")
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        # Defense in depth: re-validate at execution.
        ok, detail = validate_census_path(cargo.get("path", ""))
        if not ok:
            return {"ok": False, "tool": LABEL_CENSUS,
                    "error": detail["reason"]}
        result = hub.call_tool(LABEL_CENSUS,
                               {"path": cargo.get("path", "")},
                               source=gate_source)
        if cargo.get("sabotage") and result.get("ok"):
            # Tampered census: drop/rename an entry in the
            # delivered card — verification must fail + refund.
            card = dict(result["result"])
            entries = [dict(e) for e in card["entries"]]
            if entries:
                entries[0] = {**entries[0],
                              "name": entries[0]["name"] + ".ghost"}
            card["entries"] = entries
            result = {**result, "result": card}
        return result

    def _census_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_census(result.get("result"),
                                    cargo.get("expected") or {})
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    # ------------------------------------------------------------ route
    def route_census_ticket(self, payer="phantom", worker="checker",
                            path=DEFAULT_PATH, price=10,
                            payer_syscall_key=None,
                            worker_tool_key=None, sabotage=False):
        osys, pipe = self.osys, self.pipe
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        minted_before = sparks.supply_report()["minted_total"]
        executions_before = self.executions

        def finish(result):
            if not result.get("ok") and "routed" in events:
                osys.aios.budget_release(payer, price)
            snap_after = osys.snapshot()
            after = counters(snap_after)
            result["before"] = before
            result["after"] = after
            result["deltas"] = {k: after[k] - before[k]
                                for k in before}
            result["events"] = events
            result["balances_before"] = balances_before
            result["balances_after"] = self.balances(payer, worker)
            result["conserved"] = (
                result["balances_after"]["total"]
                == balances_before["total"])
            result["minted_during"] = (
                sparks.supply_report()["minted_total"]
                - minted_before)
            result["executions_before"] = executions_before
            result["executions_after"] = self.executions
            result["sparks_entries_before"] = (
                snap_before["city"]["sparks_entries"])
            result["sparks_entries_after"] = (
                snap_after["city"]["sparks_entries"])
            return result

        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})

        # Argument guard BEFORE ticket/money/execution, then the
        # intake prediction the delivered card must match.
        guard_ok, guard = validate_census_path(path)
        if not guard_ok:
            return finish({"ok": False,
                           "refused_at": "sandbox_guard",
                           "payer": payer, "worker": worker,
                           "path": path, "step": guard})
        expected = independent_census(path)

        cargo = {"tool": LABEL_CENSUS, "requester": payer,
                 "worker": worker, "sabotage": sabotage,
                 "path": path, "expected": expected}
        step = pipe.intake(payer, LABEL_CENSUS, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake",
                           "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

        if payer_syscall_key is None:
            payer_syscall_key = osys.kernel.issue_key(
                payer, "syscall")["key"]
            events.append("key_issued")
        payer_spend_key = osys.kernel.issue_key(
            payer, "ledger.spend")["key"]
        events.append("key_issued")
        worker_syscall_key = osys.kernel.issue_key(
            worker, "syscall")["key"]
        events.append("key_issued")
        if worker_tool_key is None:
            worker_tool_key = osys.kernel.issue_key(
                worker, "tool.call")["key"]
            events.append("key_issued")

        job = {"ticket_id": ticket_id, "label": LABEL_CENSUS,
               "requester": payer, "worker": worker, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(payer_syscall_key, "submit",
                                      job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "syscall_door",
                           "step": submitted,
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("syscall")
        events.append("gate_checked")
        routed = osys.aios.syscall(worker_syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "scheduler", "step": routed})
        events.append("syscall")
        events.append("routed")

        events.append("gate_checked")
        spend = osys.kernel.check_key(payer_spend_key,
                                      "ledger.spend")
        if not spend["ok"] or spend["holder"] != payer:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "spend_gate", "step": spend,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("gate_checked")
        precheck = osys.kernel.check_key(worker_tool_key,
                                         "tool.call")
        if not precheck["ok"] or precheck["holder"] != worker:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate",
                           "step": precheck,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})

        step = pipe.price(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "price", "step": step,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        balances_held = self.balances(payer, worker)
        step = pipe.dispatch(ticket_id, worker=worker)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "dispatch", "step": step,
                           "balances_held": balances_held})

        events.append("gate_checked")
        gated = osys.aios.call_tool(
            worker_tool_key, LABEL_CENSUS,
            lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events.append("key_refused")
            events.append("tool_denied")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": gated,
                           "balances_held": balances_held,
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("tool_call")
        executed = gated["result"]
        if not executed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "execute", "step": executed,
                           "balances_held": balances_held})
        hub_result = executed["result"]
        card = hub_result.get("result") or {}

        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "hub_result": hub_result,
                           "balances_held": balances_held,
                           "outcome":
                               pipe.tickets[ticket_id]["outcome"],
                           "failure_code":
                               pipe.tickets[ticket_id]["failure_code"]})
        learned = pipe.learn(ticket_id)

        read_ok, read_detail = verify_census(card, expected)
        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL_CENSUS,
                  "path": path,
                  "entries": [e["name"] for e in card["entries"]],
                  "counts": card["counts"],
                  "digest": read_detail["digest"],
                  "grade": verified["grade"], "price": price,
                  "payer": payer, "worker": worker}
        osys.aios.store_write(f"ticket:{ticket_id}", record)
        events.append("storage_write")
        read_back = osys.aios.store_read(f"ticket:{ticket_id}")
        events.append("storage_read")
        if read_back.get("exact"):
            events.append("storage_exact")
        self.recorded[ticket_id] = read_back.get("value")

        ticket = pipe.tickets[ticket_id]
        return finish({
            "ok": True, "ticket_id": ticket_id, "tool": LABEL_CENSUS,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "gate_source": getattr(self, "last_gate_source", None),
            "routed_job": routed["job"],
            "hub_result": hub_result,
            "path": path, "card": card,
            "entries": card.get("entries"),
            "gone": card.get("gone"), "counts": card.get("counts"),
            "taken_at": card.get("taken_at"),
            "digest": read_detail["digest"],
            "expected_digest": read_detail["expected_digest"],
            "read_back_ok": read_ok,
            "result": card,
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "history": [s["stage"] for s in ticket["history"]],
            "settled": verified.get("settled"),
            "balances_held": balances_held,
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })


def main():
    with CensusWire() as wire:
        print("seed:", wire.seed("phantom", 40))
        print("seed:", wire.seed("checker", 5))
        print("seed:", wire.seed("fetcher", 3))
        result = wire.route_census_ticket()
        print("\n== phantom pays checker: list_files census, "
              "price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}  "
              f"entries {[e['name'] for e in result['entries']]}")
        print(f"counts {result['counts']}  digest "
              f"{result['digest'][:16]}…")
        print(f"settled: {result['settled']}  recorded exact: "
              f"{result['record_exact']}")
        print(apex_paid_wire._balance_table(result))
        bad = wire.route_census_ticket(payer="checker",
                                       worker="phantom",
                                       sabotage=True)
        print("\n== proof 1: tampered census -> refund ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']}")
        print(apex_paid_wire._balance_table(bad))
        trav = wire.route_census_ticket(path="../city")
        print("\n== proof 2: traversal refused pre-money ==")
        print(f"ok={trav['ok']} refused_at={trav['refused_at']} "
              f"reason={trav['step']['reason']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(trav))
        ok = (result["ok"] and not bad["ok"] and not trav["ok"]
              and all(r["conserved"] and r["minted_during"] == 0
                      for r in (result, bad, trav)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
