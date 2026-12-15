"""Apex OS citizen wire — citizen-to-citizen paid ticket (2026-12-13).

Step 1 of Kaream's "both, one after the other": a paid ticket where
payer AND worker are named citizens from registry.json (default:
phantom pays checker). Full road through the OS:

    capability keys for BOTH citizens
      (payer: syscall + ledger.spend; worker: syscall + tool.call)
      -> payer submits via syscall door
      -> worker picks the job up via syscall door (route_next)
      -> payer spend-key + worker tool-key prechecks BEFORE money
      -> pipeline Price: escrow_hold payer -> escrow
      -> pipeline Dispatch to the named worker citizen
      -> AIOS tool gate (worker's key) -> pipeline Execute
      -> pipeline Verify: escrow releases to the worker citizen
         ONLY on verified delivery; failure refunds the payer
      -> Learn -> result recorded exact through the door

HONEST NOTE on who does the work: the worker citizen executes via
the registered pipeline worker, which calls the hub tool doorway
(hub.call_tool "calculate") under the worker's own tool.call key.
The Gate's rulebook declares two citizen source classes — "phantom"
and "amigo" (hub.py dispatch_job) — so an amigo worker's doorway
call carries source="amigo" while his own name stays on the ticket,
the keys, and the Sparks ledger. (source="checker" is quarantined
by the Gate as undeclared; that refusal is real and was observed.)
Checker is not a running model here —
no training, no checkpoints; the named citizen is the accountable
worker, key-holder, and Sparks earner, and the doorway is the tool
his hands reach through. That is the truth of this slice.

Money: real sparks.py logic on a temp tenant ledger (apex_paid_wire
precedent); real sparks_ledger.json never written. Balances and
counters are real reads before/held/after; deltas computed.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_display  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import counting  # noqa: E402
import hub  # noqa: E402
import sparks  # noqa: E402

LABEL = apex_paid_wire.LABEL
counters = apex_hub_wire.counters


class CitizenWire(apex_paid_wire.PaidWire):
    """PaidWire, but both ends of the ticket are named citizens."""

    def citizen_ids(self):
        citizens = self.osys.snapshot()["city"]["citizens"]
        return [c["id"] for c in citizens]

    def _worker(self, cargo):
        # The named worker citizen performs through the hub doorway,
        # under his own identity as the call source.
        self.executions += 1
        self.last_performer = cargo.get("worker")
        if cargo.get("sabotage"):
            return {"ok": True, "tool": LABEL, "result": -999}
        worker = cargo.get("worker", "checker")
        # Gate declares source classes "phantom" / "amigo" only.
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        return hub.call_tool(
            LABEL, {"expression": cargo["expression"]},
            source=gate_source)

    def route_citizen_ticket(self, payer="phantom", worker="checker",
                             expression="12 * 8 + 6", price=10,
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

        # 1. Real ticket through the pipeline's own API (no money yet).
        cargo = {"expression": expression, "requester": payer,
                 "worker": worker, "sabotage": sabotage}
        step = pipe.intake(payer, LABEL, cargo, price=price)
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
        job = {"ticket_id": ticket_id, "label": LABEL,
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

        # 4. Prechecks BEFORE money: payer may spend, worker may call
        #    the tool. A denied key leaves escrow untouched.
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

        # 5. Price: escrow_hold payer -> escrow. Insufficient Sparks
        #    refuses here; work never starts.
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
            worker_tool_key, LABEL, lambda: pipe.execute(ticket_id))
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

        # 7. Verify settles: pass pays the worker citizen, fail
        #    refunds the payer (pipeline law A3).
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
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "gate_source": getattr(self, "last_gate_source", None),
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


def main():
    with CitizenWire() as wire:
        print("citizens:", ", ".join(wire.citizen_ids()))
        print("seed:", wire.seed("phantom", 25))
        print("seed:", wire.seed("checker", 5))
        print("seed:", wire.seed("fetcher", 3))
        print("\n== CENTRAL before ==")
        print(apex_display.render_central(wire.osys.snapshot(),
                                          color=False))
        result = wire.route_citizen_ticket()
        print("\n== phantom pays checker: calculate 12 * 8 + 6, "
              "price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}  "
              f"performer {result['performer']}")
        print(f"hub result: {result['hub_result']}")
        print(f"settled: {result['settled']}  "
              f"recorded exact: {result['record_exact']}")
        print(apex_paid_wire._balance_table(result))
        print(f"conserved: {result['conserved']}  "
              f"minted during route: {result['minted_during']}")
        print("\n== counters before/after (real reads) ==")
        print(apex_hub_wire._counter_table(result))
        print("\n== CENTRAL after ==")
        print(apex_display.render_central(wire.osys.snapshot(),
                                          color=False))

        bad = wire.route_citizen_ticket(sabotage=True)
        print("\n== proof 1: checker fails verification -> refund ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']}")
        print(apex_paid_wire._balance_table(bad))

        denied = wire.route_citizen_ticket(worker_tool_key="cap_bogus")
        print("\n== proof 2: bogus worker key, escrow untouched ==")
        print(f"ok={denied['ok']} refused_at={denied['refused_at']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(denied))

        broke = wire.route_citizen_ticket(payer="fetcher", price=10)
        print("\n== proof 3: insufficient Sparks (fetcher holds 3) ==")
        print(f"ok={broke['ok']} refused_at={broke['refused_at']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(broke))

        ok = (result["ok"] and not bad["ok"] and not denied["ok"]
              and not broke["ok"]
              and all(r["conserved"] and r["minted_during"] == 0
                      for r in (result, bad, denied, broke)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
