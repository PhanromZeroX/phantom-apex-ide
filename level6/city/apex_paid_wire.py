"""Apex OS paid wire — ONE paid Sparks-escrow ticket through the OS.

Kaream approved (2026-12-13) routing a paid ticket through the
Phantom Apex OS path proven by apex_hub_wire.py. Same road, real
money this time:

    capability keys issued for the payer
      -> AIOS scheduler (syscall door: submit, route_next)
      -> tool-key precheck at the gate (BEFORE any money moves,
         so a denied key leaves escrow untouched)
      -> pipeline Price: Sparks escrow_hold payer -> escrow
      -> pipeline Dispatch (worker != payer, no self-dealing)
      -> AIOS tool gate -> pipeline Execute (hub.call_tool)
      -> pipeline Verify: escrow releases to the worker ONLY on
         verified delivery; failed verification refunds the payer
         (pipeline.py / sparks.py A3 — read from the code)
      -> Learn -> result recorded exact through the door

Money lives in the real sparks.py ledger logic (mint caps, escrow
hold/release/refund, fail-closed replay). To keep test money out
of the real city books, the ledger file is repointed at a temp
tenant directory (the precedent test_sparks.py / test_pipeline.py
set), seeded by a real capped mint (E4, named verifier), and the
ApexOS snapshot reads that same temp tenant dir — so the central
display's Sparks figures move from this run's real rows. Copies
of registry.json / districts_board.json sit in the temp dir so
the display still shows the real citizens/jobs. The real
sparks_ledger.json is never written. Hub's own power-log meter
still appends on a real call_tool, as it always does.

The OS kernel's own Sparks bookkeeping is NOT a second money
ledger here — pipeline/sparks is the money. Kernel minting stays
untouched during a route (cap respected, asserted in tests);
conservation is payer + escrow + worker, read from the ledger
before and after, never hard-coded.

HONEST LIMITS: one paid ticket type (calculate), in-process,
OS state not persisted, other tools / citizens' own dispatch not
wired through the OS yet. No model training, no checkpoints.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_display  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_os  # noqa: E402
import counting  # noqa: E402
import hub  # noqa: E402
import pipeline as pipeline_mod  # noqa: E402
import sparks  # noqa: E402

HERE = Path(__file__).resolve().parent
LABEL = "calculate"
counters = apex_hub_wire.counters


class PaidWire:
    """Adapter: one real paid ticket, escrow and all, through the OS."""

    def __init__(self, workdir=None):
        self._tmp = None
        if workdir is None:
            self._tmp = tempfile.TemporaryDirectory(
                prefix="apex-paid-wire-")
            workdir = self._tmp.name
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        for name in ("registry.json", "districts_board.json"):
            src = HERE / name
            if src.exists():
                shutil.copy(src, self.workdir / name)
        # Repoint the real sparks ledger logic at the temp tenant
        # file; restore on close(). Real city books untouched.
        self._saved_ledger_path = sparks.LEDGER_PATH
        sparks.LEDGER_PATH = self.workdir / "sparks_ledger.json"
        self.osys = apex_os.ApexOS(city_dir=str(self.workdir))
        self.pipe = pipeline_mod.Pipeline(
            learn_ledger_path=self.workdir / "pipeline_learn_ledger.jsonl",
            sparks_module=sparks)
        self.executions = 0
        self.recorded = {}
        self.pipe.register_worker(LABEL, self._worker)
        self.pipe.register_verifier(LABEL, self._verifier)
        self.osys.aios.register_tool(LABEL, "tool.call")

    def close(self):
        sparks.LEDGER_PATH = self._saved_ledger_path
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------ money
    def seed(self, citizen, amount):
        """Fund a payer by a real capped mint (E4, named verifier)."""
        return sparks.mint(citizen, amount, rule="E4",
                           job_id="apex-paid-wire-seed",
                           verifier="apex_paid_wire")

    def balances(self, payer, worker):
        """Real ledger reads: payer, escrow (all open), worker."""
        escrow = sum(sparks.audit()["escrow_open"].values())
        bal = {"payer": sparks.balance(payer),
               "escrow": escrow,
               "worker": sparks.balance(worker)}
        bal["total"] = bal["payer"] + bal["escrow"] + bal["worker"]
        return bal

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        self.executions += 1
        if cargo.get("sabotage"):
            # Deliberately wrong delivery: verification must fail
            # and the escrow must refund, never pay.
            return {"ok": True, "tool": LABEL, "result": -999}
        return hub.call_tool(
            LABEL, {"expression": cargo["expression"]},
            source=cargo.get("requester", "phantom"))

    def _verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        expected = counting.evaluate_expression(cargo["expression"])
        passed = result.get("result") == expected
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    # ------------------------------------------------------------ route
    def route_paid_ticket(self, payer="phantom", worker="counting_house",
                          expression="12 * 8 + 6", price=10,
                          syscall_key=None, tool_key=None,
                          sabotage=False):
        osys, pipe = self.osys, self.pipe
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        minted_before = sparks.supply_report()["minted_total"]
        kernel_minted_before = osys.kernel.sparks_minted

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
            result["kernel_minted_before"] = kernel_minted_before
            result["kernel_minted_after"] = osys.kernel.sparks_minted
            result["kernel_mint_cap"] = osys.kernel.sparks_cap
            result["sparks_entries_before"] = (
                snap_before["city"]["sparks_entries"])
            result["sparks_entries_after"] = (
                snap_after["city"]["sparks_entries"])
            return result

        # 1. Real ticket through the pipeline's own API (no money yet).
        cargo = {"expression": expression, "requester": payer,
                 "sabotage": sabotage}
        step = pipe.intake(payer, LABEL, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake", "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

        # 2. Capability keys for the payer.
        if syscall_key is None:
            syscall_key = osys.kernel.issue_key(payer, "syscall")["key"]
            events.append("key_issued")
        if tool_key is None:
            tool_key = osys.kernel.issue_key(payer, "tool.call")["key"]
            events.append("key_issued")

        # 3. AIOS scheduler, entered only through the syscall door.
        job = {"ticket_id": ticket_id, "label": LABEL,
               "requester": payer, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(syscall_key, "submit", job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "syscall_door", "step": submitted,
                           "ticket_stage": pipe.tickets[ticket_id]["stage"]})
        events.append("syscall")
        events.append("gate_checked")
        routed = osys.aios.syscall(syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "scheduler", "step": routed})
        events.append("syscall")
        events.append("routed")

        # 4. Tool-key precheck BEFORE escrow: a denied key must
        #    leave the money exactly where it was.
        events.append("gate_checked")
        precheck = osys.kernel.check_key(tool_key, "tool.call")
        if not precheck["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": precheck,
                           "routed_job": routed["job"],
                           "ticket_stage": pipe.tickets[ticket_id]["stage"]})

        # 5. Price: escrow_hold payer -> escrow (real sparks ledger).
        #    Insufficient Sparks refuses here; work never starts.
        step = pipe.price(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "price", "step": step,
                           "routed_job": routed["job"],
                           "ticket_stage": pipe.tickets[ticket_id]["stage"]})
        balances_held = self.balances(payer, worker)
        step = pipe.dispatch(ticket_id, worker=worker)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "dispatch", "step": step,
                           "balances_held": balances_held})

        # 6. Tool gate, then the real work through the hub path.
        events.append("gate_checked")
        gated = osys.aios.call_tool(
            tool_key, LABEL, lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events.append("key_refused")
            events.append("tool_denied")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": gated,
                           "balances_held": balances_held,
                           "ticket_stage": pipe.tickets[ticket_id]["stage"]})
        events.append("tool_call")
        executed = gated["result"]
        if not executed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "execute", "step": executed,
                           "balances_held": balances_held})
        hub_result = executed["result"]

        # 7. Verify settles the escrow: pass pays the worker,
        #    fail refunds the payer (pipeline law, A3).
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

        # 8. Record the result back through the door, exact.
        events.append("gate_checked")
        paged = osys.aios.syscall(syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL,
                  "expression": expression,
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
            "ok": True, "ticket_id": ticket_id,
            "routed_job": routed["job"],
            "hub_result": hub_result,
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


def _balance_table(result):
    rows = [("before", result["balances_before"])]
    if result.get("balances_held"):
        rows.append(("escrow held", result["balances_held"]))
    rows.append(("after", result["balances_after"]))
    lines = [f"{'':<14}{'payer':>8}{'escrow':>8}{'worker':>8}{'total':>8}"]
    for name, bal in rows:
        lines.append(f"{name:<14}{bal['payer']:>8}{bal['escrow']:>8}"
                     f"{bal['worker']:>8}{bal['total']:>8}")
    return "\n".join(lines)


def main():
    with PaidWire() as wire:
        print("seed:", wire.seed("phantom", 25))
        print("seed:", wire.seed("fetcher", 3))
        print("\n== CENTRAL before the paid ticket ==")
        print(apex_display.render_central(wire.osys.snapshot(),
                                          color=False))
        result = wire.route_paid_ticket()
        print("\n== paid ticket: calculate 12 * 8 + 6, price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}")
        print(f"hub result: {result['hub_result']}")
        print(f"settled: {result['settled']}  "
              f"recorded exact: {result['record_exact']}")
        print(_balance_table(result))
        print(f"conserved: {result['conserved']}  "
              f"minted during route: {result['minted_during']}")
        print("\n== counters before/after (real reads) ==")
        print(apex_hub_wire._counter_table(result))
        print("\n== CENTRAL after the paid ticket ==")
        print(apex_display.render_central(wire.osys.snapshot(),
                                          color=False))

        broke = wire.route_paid_ticket(payer="fetcher", price=10)
        print("\n== proof 1: insufficient Sparks (fetcher holds 3) ==")
        print(f"ok={broke['ok']} refused_at={broke['refused_at']} "
              f"executions still {wire.executions}")
        print(_balance_table(broke))

        bad = wire.route_paid_ticket(sabotage=True)
        print("\n== proof 2: failed delivery refunds, worker unpaid ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']}")
        print(_balance_table(bad))

        denied = wire.route_paid_ticket(syscall_key="cap_bogus",
                                        tool_key="cap_bogus")
        print("\n== proof 3: bogus key, escrow untouched ==")
        print(f"ok={denied['ok']} refused_at={denied['refused_at']} "
              f"executions still {wire.executions}")
        print(_balance_table(denied))
        ok = (result["ok"] and not broke["ok"] and not bad["ok"]
              and not denied["ok"]
              and all(r["conserved"] and r["minted_during"] == 0
                      for r in (result, broke, bad, denied)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
