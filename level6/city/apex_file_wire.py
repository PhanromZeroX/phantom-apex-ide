"""Apex OS file wire — fourth ticket type: read_text_file (2026-12-13).

Kaream said "Go ahead" on fixing the stale CLI test assertion and
wiring a fourth tool with real arguments. Chosen tool:
`read_text_file` — a real registered hub tool (registry.json:
live, builtin, allowance "sandbox directory only", no network,
no secrets). It takes a real argument (path), and hub.py already
scopes it to MODEL_ROOT/sandbox via _sandbox_path. This wire adds
a stricter guard BEFORE ticket/money/execution: relative path
only, no "..", no absolute paths, no "file #n" references, and
the resolved path must sit inside the sandbox (commonpath check)
and be an existing file. Traversal is refused pre-money and the
work never runs; the worker re-validates at execution too.

Same OS road as calculate/get_time/get_date: capability keys for
BOTH citizens -> payer submits via syscall door -> worker picks
up via syscall door -> spend/tool prechecks BEFORE money ->
pipeline Price escrow_hold -> Dispatch to named worker -> AIOS
tool gate (worker's key) -> pipeline Execute (hub.call_tool
"read_text_file" through the hub doorway) -> Verify pays the
worker ONLY if sha256(delivered content) equals the actual
sandbox file's sha256 taken at intake; mismatch refunds ->
Learn -> result recorded exact through the door.

New file only. FileWire subclasses DateWire, so calculate,
get_time and get_date keep routing through inherited paths
(worker dispatch is by cargo tool). Money: real sparks.py logic
on the tenant ledger; real sparks_ledger.json never written.
Ticket cargo is a sandbox file created for the job — never real
city books or secrets. No training, no checkpoints.
"""

import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_citizen_wire  # noqa: E402,F401  (dispatch chain)
import apex_date_wire  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402,F401  (dispatch chain)
import hub  # noqa: E402
import sparks  # noqa: E402

LABEL_FILE = "read_text_file"
DEFAULT_PATH = "apex_ticket_note.txt"
counters = apex_hub_wire.counters


def validate_sandbox_path(rel):
    """Strict argument guard. Returns (ok, detail); on success
    detail carries the file's actual sha256 + byte count."""
    if not isinstance(rel, str) or not rel.strip():
        return False, {"reason": "empty_path", "path": rel}
    if rel.strip() != rel or "\x00" in rel:
        return False, {"reason": "bad_path", "path": rel}
    p = Path(rel)
    if p.is_absolute() or rel.startswith("~"):
        return False, {"reason": "absolute_path_refused", "path": rel}
    if ".." in p.parts:
        return False, {"reason": "path_traversal_refused", "path": rel}
    if rel.lower().startswith("file #") or rel.startswith("#"):
        return False, {"reason": "registry_reference_refused",
                       "path": rel}
    sandbox = hub.SANDBOX.resolve()
    resolved = (sandbox / rel).resolve()
    if os.path.commonpath([str(sandbox), str(resolved)]) != str(sandbox):
        return False, {"reason": "outside_sandbox_refused", "path": rel}
    if not resolved.is_file():
        return False, {"reason": "no_such_sandbox_file", "path": rel}
    data = resolved.read_bytes()
    return True, {"path": rel, "bytes": len(data),
                  "sha256": hashlib.sha256(data).hexdigest()}


def verify_file_content(content, expected_sha256):
    """Real check: sha256 of delivered content must equal the
    sandbox file's actual sha256 from intake. Returns (ok, detail)."""
    if not isinstance(content, str) or not expected_sha256:
        return False, {"reason": "no_content_or_expected_hash"}
    got = hashlib.sha256(content.encode()).hexdigest()
    return got == expected_sha256, {"sha256": got,
                                    "expected_sha256": expected_sha256}


class FileWire(apex_date_wire.DateWire):
    """DateWire plus read_text_file (all four tools)."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_FILE, self._worker)
        self.pipe.register_verifier(LABEL_FILE, self._file_verifier)
        self.osys.aios.register_tool(LABEL_FILE, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        # Dispatch by cargo tool; calculate keeps the inherited
        # behavior (its cargo carries no "tool" key).
        if cargo.get("tool") != LABEL_FILE:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        worker = cargo.get("worker", "checker")
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        # Defense in depth: re-validate the argument at execution.
        ok, detail = validate_sandbox_path(cargo.get("path", ""))
        if not ok:
            return {"ok": False, "tool": LABEL_FILE,
                    "error": detail["reason"]}
        if cargo.get("sabotage"):
            # Tampered content: hash verification must fail + refund.
            return {"ok": True, "tool": LABEL_FILE,
                    "result": "tampered content\n"}
        return hub.call_tool(LABEL_FILE, {"path": cargo["path"]},
                             source=gate_source)

    def _file_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_file_content(
            result.get("result"), cargo.get("expected_sha256"))
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    # ------------------------------------------------------------ route
    def route_file_ticket(self, payer="phantom", worker="checker",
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
            result["deltas"] = {k: after[k] - before[k] for k in before}
            result["events"] = events
            result["balances_before"] = balances_before
            result["balances_after"] = self.balances(payer, worker)
            result["conserved"] = (
                result["balances_after"]["total"]
                == balances_before["total"])
            result["minted_during"] = (
                sparks.supply_report()["minted_total"] - minted_before)
            result["executions_before"] = executions_before
            result["executions_after"] = self.executions
            result["sparks_entries_before"] = (
                snap_before["city"]["sparks_entries"])
            result["sparks_entries_after"] = (
                snap_after["city"]["sparks_entries"])
            return result

        # 0. Both ends must be named citizens in the registry.
        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})

        # 0b. Argument guard BEFORE ticket/money/execution: the
        # path must stay inside the hub sandbox (no traversal, no
        # absolute paths, no Land Registry "file #n" references).
        path_ok, path_detail = validate_sandbox_path(path)
        if not path_ok:
            return finish({"ok": False, "refused_at": "sandbox_guard",
                           "payer": payer, "worker": worker,
                           "path": path, "step": path_detail})

        # 1. Real ticket through the pipeline's own API. Expected
        # hash is taken from the actual sandbox file bytes now.
        cargo = {"tool": LABEL_FILE, "requester": payer,
                 "worker": worker, "sabotage": sabotage,
                 "path": path,
                 "expected_sha256": path_detail["sha256"]}
        step = pipe.intake(payer, LABEL_FILE, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake", "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

        # 2. Capability keys for BOTH citizens.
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

        # 3. Payer submits through the door; worker picks it up.
        job = {"ticket_id": ticket_id, "label": LABEL_FILE,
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

        # 4. Prechecks BEFORE money.
        events.append("gate_checked")
        spend = osys.kernel.check_key(payer_spend_key, "ledger.spend")
        if not spend["ok"] or spend["holder"] != payer:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "spend_gate", "step": spend,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("gate_checked")
        precheck = osys.kernel.check_key(worker_tool_key, "tool.call")
        if not precheck["ok"] or precheck["holder"] != worker:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": precheck,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})

        # 5. Price: escrow_hold. Insufficient Sparks refuses here.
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

        # 6. Tool gate under the WORKER's key, then the real work.
        events.append("gate_checked")
        gated = osys.aios.call_tool(
            worker_tool_key, LABEL_FILE,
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

        # 7. Verify settles: exact content hash or refund (A3).
        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "hub_result": hub_result,
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]["outcome"],
                           "failure_code":
                               pipe.tickets[ticket_id]["failure_code"]})
        learned = pipe.learn(ticket_id)

        # 8. Record exact, back through the worker's door.
        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL_FILE,
                  "path": path,
                  "sha256": hashlib.sha256(
                      str(hub_result.get("result", ""))
                      .encode()).hexdigest(),
                  "result": hub_result.get("result"),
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
            "ok": True, "ticket_id": ticket_id, "tool": LABEL_FILE,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "gate_source": getattr(self, "last_gate_source", None),
            "routed_job": routed["job"],
            "hub_result": hub_result,
            "path": path,
            "sha256": record["sha256"],
            "expected_sha256": path_detail["sha256"],
            "result": hub_result.get("result"),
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
    # Demo on a temp tenant ledger; sandbox file created for the
    # job and removed after, unless it already existed.
    demo = hub.SANDBOX / "apex_file_wire_demo.txt"
    created = not demo.exists()
    if created:
        demo.parent.mkdir(parents=True, exist_ok=True)
        demo.write_text("Phantom Apex OS file-wire demo.\n")
    try:
        with FileWire() as wire:
            print("seed:", wire.seed("phantom", 25))
            print("seed:", wire.seed("checker", 5))
            print("seed:", wire.seed("fetcher", 3))
            result = wire.route_file_ticket(path=demo.name)
            print("\n== phantom pays checker: read_text_file, "
                  "price 10 Sparks ==")
            print(f"ticket {result['ticket_id']}  outcome "
                  f"{result['outcome']}  grade {result['grade']}  "
                  f"path {result['path']}")
            print(f"sha256 {result['sha256']}")
            print(f"settled: {result['settled']}  "
                  f"recorded exact: {result['record_exact']}")
            print(apex_paid_wire._balance_table(result))
            bad = wire.route_file_ticket(path=demo.name, sabotage=True)
            print("\n== proof 1: tampered content -> refund ==")
            print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
                  f"failure={bad['failure_code']}")
            print(apex_paid_wire._balance_table(bad))
            trav = wire.route_file_ticket(path="../sparks_ledger.json")
            print("\n== proof 2: path traversal refused pre-money ==")
            print(f"ok={trav['ok']} refused_at={trav['refused_at']} "
                  f"reason={trav['step']['reason']} "
                  f"executions still {wire.executions}")
            print(apex_paid_wire._balance_table(trav))
            ok = (result["ok"] and not bad["ok"] and not trav["ok"]
                  and all(r["conserved"] and r["minted_during"] == 0
                          for r in (result, bad, trav)))
        return 0 if ok else 1
    finally:
        if created and demo.exists():
            demo.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
