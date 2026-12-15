"""Apex OS custom-function wire — first network-pack-era job
(2026-12-13).

Kaream: "Okay set it up" — rollback/re-update at home, then a
custom function called through the network door.

The function: `word_stats(text)` — deterministic text transform
returning word count, char count, unique-word count, longest
word, and a sha256 of the input. Useful (quick text census),
exact expected output independently computable by the verifier.

Road (paid citizen-to-citizen ticket, label "custom_function";
the pipeline worker/verifier registry supports custom labels, so
this is real ticket cargo, not a fake):

    function guard pre-money (registered + code present + input
      size cap; a restored stub refuses
      function_code_not_persisted before any money)
      -> capability keys both citizens (payer syscall+spend;
         worker syscall+tool.call+network.door)
      -> submit/route via syscall door
      -> spend/tool/network-door prechecks BEFORE money
      -> escrow hold -> dispatch to worker citizen
      -> AIOS tool gate -> pipeline Execute
      -> worker calls ApexOS.network_door(own network.door key,
         "word_stats", text, function_key=own function.run key)
         — outside-caller door, same gates; the door never
         auto-issues a function key (per-function separation,
         2026-12-13: function.admin functions refuse run keys)
      -> Verify: delivered stats == independently computed stats
         exactly; pass pays worker, fail refunds payer
      -> Learn -> record exact through the door

Persistence honesty: function CODE is not persisted. After a
restart the manifest metadata survives and the restored stub
refuses with function_code_not_persisted until the owner
re-registers the code (ensure_function()). The CLI is that
owner for word_stats and re-registers explicitly on the ticket
path, announced in output; a bare restored OS refuses cleanly.

Safety: bogus/wrong-permission network-door key refused at
precheck pre-money; function raising is caught by the worker
and delivered as a failed result -> verification fails ->
escrow refunds, worker unpaid; input capped at 2000 chars
pre-money (runaway guard; Functions has no fuel meter, stated
honestly). Money on tenant ledger only; real sparks_ledger.json
never written. No training, no checkpoints.
"""

import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_census_wire  # noqa: E402,F401  (dispatch chain)
import apex_citizen_wire  # noqa: E402,F401
import apex_date_wire  # noqa: E402,F401
import apex_diag_wire  # noqa: E402
import apex_file_wire  # noqa: E402,F401
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402,F401
import apex_write_wire  # noqa: E402,F401
import sparks  # noqa: E402

LABEL_FUNCTION = "custom_function"
FUNCTION_NAME = "word_stats"
FUNCTION_VERSION = "1.0.0"
DEFAULT_TEXT = "phantom apex city network door open"
MAX_TEXT_CHARS = 2000
counters = apex_hub_wire.counters


def word_stats(text):
    """The custom function itself. Deterministic, exact."""
    if not isinstance(text, str):
        raise TypeError("word_stats needs text")
    words = text.split()
    return {
        "words": len(words),
        "chars": len(text),
        "unique": len({w.lower() for w in words}),
        "longest": max(words, key=len) if words else "",
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def expected_stats(text):
    """Verifier's independent computation (same spec, own code)."""
    words = text.split()
    longest = ""
    for w in words:
        if len(w) > len(longest):
            longest = w
    return {
        "words": len(words),
        "chars": len(text),
        "unique": len(set(w.lower() for w in words)),
        "longest": longest,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def validate_text(text):
    if not isinstance(text, str) or not text.strip():
        return False, {"reason": "bad_text"}
    if len(text) > MAX_TEXT_CHARS:
        return False, {"reason": "text_too_large",
                       "chars": len(text), "cap": MAX_TEXT_CHARS}
    return True, {"chars": len(text)}


class FunctionWire(apex_diag_wire.DiagWire):
    """DiagWire plus the word_stats custom function via the door."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_FUNCTION, self._worker)
        self.pipe.register_verifier(LABEL_FUNCTION,
                                    self._function_verifier)
        self.osys.aios.register_tool(LABEL_FUNCTION, "tool.call")
        self.ensure_function()

    # ------------------------------------------------------- function
    def function_state(self):
        """'live' | 'stub' (restored, code not persisted) | 'absent'"""
        rec = self.osys.functions._fns.get(FUNCTION_NAME)
        if rec is None:
            return "absent"
        try:
            probe = rec["fn"]("probe")
        except Exception:
            return "live"      # real code that can raise
        if isinstance(probe, dict) and probe.get("reason") == \
                "function_code_not_persisted":
            return "stub"
        return "live"

    def ensure_function(self):
        """Owner re-registration. Returns prior state."""
        prior = self.function_state()
        if prior != "live":
            self.osys.functions.register(
                FUNCTION_NAME, word_stats,
                capability="function.run",
                version=FUNCTION_VERSION)
        return prior

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_FUNCTION:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        # Through the network door with the WORKER's own
        # network.door key — outside-caller path, same gates.
        text = cargo.get("text", DEFAULT_TEXT)
        if cargo.get("error"):
            text = 123          # function raises; caught below
        try:
            door = self.osys.network_door(
                cargo["worker_network_key"], FUNCTION_NAME, text,
                function_key=cargo.get("worker_function_key"))
        except Exception as exc:
            return {"ok": False, "tool": LABEL_FUNCTION,
                    "error": f"function_raised: "
                             f"{type(exc).__name__}: {exc}"}
        if not door.get("ok"):
            return {"ok": False, "tool": LABEL_FUNCTION,
                    "error": door.get("reason", "door_refused"),
                    "door": door}
        result = door["result"]
        if isinstance(result, dict) and result.get("reason") == \
                "function_code_not_persisted":
            return {"ok": False, "tool": LABEL_FUNCTION,
                    "error": "function_code_not_persisted",
                    "door": door}
        if cargo.get("sabotage"):
            result = {**result, "words": result["words"] + 1}
        return {"ok": True, "tool": LABEL_FUNCTION,
                "function": FUNCTION_NAME, "result": result}

    def _function_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        passed = result.get("result") == expected_stats(
            cargo.get("text", DEFAULT_TEXT))
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    # ------------------------------------------------------------ route
    def route_function_ticket(self, payer="phantom",
                              worker="checker", text=DEFAULT_TEXT,
                              price=10, payer_syscall_key=None,
                              worker_tool_key=None,
                              worker_network_key=None,
                              worker_function_key=None,
                              sabotage=False, error=False,
                              register=True):
        osys, pipe = self.osys, self.pipe
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        minted_before = sparks.supply_report()["minted_total"]
        executions_before = self.executions
        fn_before = dict(snap_before["functions"])
        net_before = dict(snap_before["network"])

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
            result["functions_before"] = fn_before
            result["functions_after"] = dict(snap_after["functions"])
            result["network_before"] = net_before
            result["network_after"] = dict(snap_after["network"])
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

        # Function guard BEFORE ticket/money/execution.
        text_ok, text_detail = validate_text(text)
        if not text_ok:
            return finish({"ok": False,
                           "refused_at": "function_guard",
                           "payer": payer, "worker": worker,
                           "step": text_detail})
        prior_state = self.function_state()
        if register:
            self.ensure_function()
        if self.function_state() != "live":
            return finish({"ok": False,
                           "refused_at": "function_guard",
                           "payer": payer, "worker": worker,
                           "step": {"reason":
                                    "function_code_not_persisted",
                                    "function": FUNCTION_NAME,
                                    "prior_state": prior_state}})

        cargo = {"tool": LABEL_FUNCTION, "requester": payer,
                 "worker": worker, "sabotage": sabotage,
                 "error": error, "text": text}
        step = pipe.intake(payer, LABEL_FUNCTION, cargo, price=price)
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
        if worker_network_key is None:
            worker_network_key = osys.kernel.issue_key(
                worker, "network.door")["key"]
            events.append("key_issued")
        if worker_function_key is None:
            worker_function_key = osys.kernel.issue_key(
                worker, "function.run")["key"]
            events.append("key_issued")
        cargo["worker_network_key"] = worker_network_key
        cargo["worker_function_key"] = worker_function_key

        job = {"ticket_id": ticket_id, "label": LABEL_FUNCTION,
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

        # Prechecks BEFORE money: spend, tool, network door.
        for key, cap, holder, at in (
                (payer_spend_key, "ledger.spend", payer,
                 "spend_gate"),
                (worker_tool_key, "tool.call", worker, "tool_gate"),
                (worker_network_key, "network.door", worker,
                 "network_door"),
                (worker_function_key, "function.run", worker,
                 "function_gate")):
            events.append("gate_checked")
            check = osys.kernel.check_key(key, cap)
            if not check["ok"] or check["holder"] != holder:
                events.append("key_refused")
                return finish({"ok": False, "ticket_id": ticket_id,
                               "refused_at": at, "step": check,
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
            worker_tool_key, LABEL_FUNCTION,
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
        work_result = executed["result"]

        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "work_result": work_result,
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]["outcome"],
                           "failure_code":
                               pipe.tickets[ticket_id]["failure_code"]})
        learned = pipe.learn(ticket_id)

        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL_FUNCTION,
                  "function": FUNCTION_NAME, "text": text,
                  "result": work_result.get("result"),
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
            "tool": LABEL_FUNCTION, "function": FUNCTION_NAME,
            "function_prior_state": prior_state,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "routed_job": routed["job"],
            "work_result": work_result,
            "result": work_result.get("result"),
            "expected": expected_stats(text),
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
    with FunctionWire() as wire:
        print("seed:", wire.seed("phantom", 40))
        print("seed:", wire.seed("checker", 20))
        print("seed:", wire.seed("fetcher", 3))
        result = wire.route_function_ticket()
        print("\n== phantom pays checker: word_stats via network "
              "door, price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}  "
              f"result {result['result']}")
        print(f"settled: {result['settled']}  network "
              f"{result['network_before']} -> "
              f"{result['network_after']}  functions runs "
              f"{result['functions_after']['runs']}")
        print(apex_paid_wire._balance_table(result))
        bad = wire.route_function_ticket(payer="checker",
                                         worker="phantom",
                                         sabotage=True)
        print("\n== proof 1: tampered stats -> refund ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']}")
        print(apex_paid_wire._balance_table(bad))
        denied = wire.route_function_ticket(
            worker_network_key="cap_bogus")
        print("\n== proof 2: bogus network-door key, escrow "
              "untouched ==")
        print(f"ok={denied['ok']} refused_at={denied['refused_at']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(denied))
        ok = (result["ok"] and not bad["ok"] and not denied["ok"]
              and all(r["conserved"] and r["minted_during"] == 0
                      for r in (result, bad, denied)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
