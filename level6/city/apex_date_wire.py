"""Apex OS date wire — third ticket type: get_date (2026-12-13).

Kaream said "Proceed" on both next steps: a calculate ticket at
the permanent home, then a third real tool through the same CLI
door. Chosen tool: `get_date` — a real registered hub tool
(registry.json: live, builtin, no network, no secrets, defaults
to America/Chicago, returns "%Y-%m-%d"). Alternatives rejected:
API tools need network/keys; remember_note/read_note/list_notes
touch the real Notary books; list_files output is a variable
census. get_date prices honestly in Sparks escrow (price set at
pipeline intake, same as calculate/get_time) and verifies
against the real calendar.

Same OS road as calculate/get_time: capability keys for BOTH
citizens -> payer submits via syscall door -> worker picks up
via syscall door -> spend/tool prechecks BEFORE money ->
pipeline Price escrow_hold -> Dispatch to named worker -> AIOS
tool gate (worker's key) -> pipeline Execute (hub.call_tool
"get_date" through the hub doorway) -> Verify pays the worker
ONLY if the date is real; failure refunds -> Learn -> result
recorded exact through the door.

Verification is real, not rubber-stamped: strict "%Y-%m-%d"
format, a real calendar date, and within WINDOW_DAYS of the
actual America/Chicago date at verify time (1 day of slack only
for a midnight crossing between execute and verify). The
sabotage path returns a validly formatted date 30 days off and
must fail + refund.

New file only. DateWire subclasses TimeWire, so calculate and
get_time keep routing through the inherited paths (worker
dispatch is by cargo tool). Money: real sparks.py logic on the
tenant ledger; real sparks_ledger.json never written. No
training, no checkpoints.
"""

import os
import re
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_citizen_wire  # noqa: E402,F401  (dispatch chain)
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402
import hub  # noqa: E402
import sparks  # noqa: E402

LABEL_DATE = "get_date"
HOME_TZ = "America/Chicago"
WINDOW_DAYS = 1
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
counters = apex_hub_wire.counters


def verify_date_string(value, today=None, window=WINDOW_DAYS):
    """Real check: strict YYYY-MM-DD, real calendar date, within
    `window` days of the actual America/Chicago date.
    Returns (ok, detail)."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False, {"reason": "bad_format", "value": value}
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return False, {"reason": "not_a_real_date", "value": value}
    today = today or datetime.now(ZoneInfo(HOME_TZ)).date()
    diff = abs((parsed - today).days)
    return diff <= window, {"diff_days": diff, "window": window,
                            "tz": HOME_TZ, "today": str(today)}


class DateWire(apex_time_wire.TimeWire):
    """TimeWire plus the get_date ticket type (all three tools)."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_DATE, self._worker)
        self.pipe.register_verifier(LABEL_DATE, self._date_verifier)
        self.osys.aios.register_tool(LABEL_DATE, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        # Dispatch by cargo tool; calculate keeps the inherited
        # behavior (its cargo carries no "tool" key).
        if cargo.get("tool") != LABEL_DATE:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        worker = cargo.get("worker", "checker")
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        if cargo.get("sabotage"):
            # Validly formatted but 30 days wrong: verification
            # must fail on the real calendar and refund.
            wrong = (datetime.now(ZoneInfo(HOME_TZ))
                     + timedelta(days=30)).strftime("%Y-%m-%d")
            return {"ok": True, "tool": LABEL_DATE, "result": wrong}
        return hub.call_tool(LABEL_DATE, {}, source=gate_source)

    def _date_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_date_string(result.get("result"))
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    # ------------------------------------------------------------ route
    def route_date_ticket(self, payer="phantom", worker="checker",
                          price=10, payer_syscall_key=None,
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

        # 1. Real ticket through the pipeline's own API.
        cargo = {"tool": LABEL_DATE, "requester": payer,
                 "worker": worker, "sabotage": sabotage}
        step = pipe.intake(payer, LABEL_DATE, cargo, price=price)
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
        job = {"ticket_id": ticket_id, "label": LABEL_DATE,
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
            worker_tool_key, LABEL_DATE,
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

        # 7. Verify settles: real calendar date or refund (A3).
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
        record = {"ticket_id": ticket_id, "label": LABEL_DATE,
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
            "ok": True, "ticket_id": ticket_id, "tool": LABEL_DATE,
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
    with DateWire() as wire:
        print("seed:", wire.seed("phantom", 25))
        print("seed:", wire.seed("checker", 5))
        print("seed:", wire.seed("fetcher", 3))
        result = wire.route_date_ticket()
        print("\n== phantom pays checker: get_date, price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}  "
              f"date {result['result']} ({HOME_TZ})")
        print(f"settled: {result['settled']}  "
              f"recorded exact: {result['record_exact']}")
        print(apex_paid_wire._balance_table(result))
        print(f"conserved: {result['conserved']}  "
              f"minted during route: {result['minted_during']}")

        bad = wire.route_date_ticket(sabotage=True)
        print("\n== proof 1: wrong date -> refund ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']} "
              f"delivered {bad['hub_result'].get('result')}")
        print(apex_paid_wire._balance_table(bad))

        denied = wire.route_date_ticket(worker_tool_key="cap_bogus")
        print("\n== proof 2: bogus worker key, escrow untouched ==")
        print(f"ok={denied['ok']} refused_at={denied['refused_at']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(denied))

        broke = wire.route_date_ticket(payer="fetcher", price=10)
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
