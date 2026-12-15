"""Apex OS admin-function + outside-caller wire (2026-12-13).

Kaream: "Okay go ahead" — both next steps, one after the other.

STEP 1 — per-function permission separation. A second custom
function, `seal_record(text)`, registered with capability
`function.admin` while `word_stats` keeps `function.run`.
Permissions are the kernel's real mechanism: a fixed
KNOWN_CAPABILITIES set in apex_os.Kernel (function.admin added
2026-12-13), one capability per opaque key, holder-bound.
ApexOS.network_door now requires the caller's OWN function key
matching that function's capability, same holder as the door
key — the door no longer auto-issues function.run, so a run-only
key is refused the admin function and an admin-only key is
refused word_stats, through the door itself.

seal_record: deterministic record seal — sha256 over a domain
prefix + text, char/word counts. Exact expected output,
independently computable by the verifier.

STEP 2 — outside-caller identity. `outside-caller` is a named
non-citizen key holder (NOT in registry.json citizens). Rule:
an outside caller can BUY work through the door, never EARN —
worker must still be a named citizen; citizen tickets refuse a
non-citizen payer; the outside caller holds no syscall key
(worker submits/routes), only network.door + function.run +
ledger.spend. Seed: one announced capped mint (20 Sparks, E4,
daily cap 40 / balance cap 300 in sparks.py), only if the
tenant ledger has no prior mint for the identity — never
silent, never re-seeded. Identity persistence: key metadata
(holder+capability) persists in apex_state.json and is
re-issued fresh on boot (old tokens dead, apex_persist);
balance persists in the tenant sparks ledger file, which is
the money truth. Raw tokens never touch disk.

Both routes are real paid tickets (label "custom_function"):
keys -> submit/route -> spend/tool/door/function prechecks
BEFORE money -> escrow hold -> dispatch -> tool gate ->
worker calls network_door(own door key, fn, text,
function_key=own matching key) -> Verify exact -> pay/refund
-> record exact. Money on tenant ledger only; real
sparks_ledger.json never written. No training, no checkpoints.
"""

import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_function_wire  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import sparks  # noqa: E402

LABEL_FUNCTION = apex_function_wire.LABEL_FUNCTION
ADMIN_FUNCTION = "seal_record"
ADMIN_VERSION = "1.0.0"
ADMIN_CAPABILITY = "function.admin"
RUN_CAPABILITY = "function.run"
DEFAULT_SEAL_TEXT = "phantom apex city generation four"
OUTSIDE_CALLER = "outside-caller"
OUTSIDE_SEED = 20
counters = apex_hub_wire.counters


def seal_record(text):
    """The admin custom function. Deterministic, exact."""
    if not isinstance(text, str):
        raise TypeError("seal_record needs text")
    return {
        "seal": hashlib.sha256(
            ("apex-seal:" + text).encode()).hexdigest(),
        "chars": len(text),
        "words": len(text.split()),
    }


def expected_seal(text):
    """Verifier's independent computation (same spec, own code)."""
    digest = hashlib.sha256()
    digest.update(b"apex-seal:")
    digest.update(text.encode())
    return {"seal": digest.hexdigest(), "chars": len(text),
            "words": len([w for w in text.split() if w])}


class AdminWire(apex_function_wire.FunctionWire):
    """FunctionWire + seal_record (function.admin) + outside buyer."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.ensure_admin_function()

    # ------------------------------------------------------- functions
    def _fn_state(self, name):
        rec = self.osys.functions._fns.get(name)
        if rec is None:
            return "absent"
        try:
            probe = rec["fn"]("probe")
        except Exception:
            return "live"
        if isinstance(probe, dict) and probe.get("reason") == \
                "function_code_not_persisted":
            return "stub"
        return "live"

    def ensure_admin_function(self):
        prior = self._fn_state(ADMIN_FUNCTION)
        if prior != "live":
            self.osys.functions.register(
                ADMIN_FUNCTION, seal_record,
                capability=ADMIN_CAPABILITY, version=ADMIN_VERSION)
        return prior

    def ensure_all_functions(self):
        return {"word_stats": self.ensure_function(),
                ADMIN_FUNCTION: self.ensure_admin_function()}

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("function") != ADMIN_FUNCTION:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        text = cargo.get("text", DEFAULT_SEAL_TEXT)
        if cargo.get("error"):
            text = 123
        try:
            door = self.osys.network_door(
                cargo["worker_network_key"], ADMIN_FUNCTION, text,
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
                "function": ADMIN_FUNCTION, "result": result}

    def _function_verifier(self, result, cargo):
        if cargo.get("function") != ADMIN_FUNCTION:
            return super()._function_verifier(result, cargo)
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        passed = result.get("result") == expected_seal(
            cargo.get("text", DEFAULT_SEAL_TEXT))
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    # ---------------------------------------------------- outside identity
    def outside_seed_state(self, caller=OUTSIDE_CALLER):
        mints = [r for r in sparks.statement(caller)
                 if r["kind"] == "mint"]
        return {"caller": caller, "balance": sparks.balance(caller),
                "prior_mints": len(mints),
                "minted_total": sum(int(r["amount"]) for r in mints)}

    def ensure_outside_caller(self, caller=OUTSIDE_CALLER,
                              amount=OUTSIDE_SEED):
        """One announced capped seed mint; never re-seeded."""
        state = self.outside_seed_state(caller)
        if state["prior_mints"]:
            return {"ok": True, "seeded": False, **state}
        minted = sparks.mint(caller, amount, rule="E4",
                             job_id="apex-outside-seed",
                             verifier="apex_admin_wire")
        return {"ok": bool(minted.get("ok")), "seeded": True,
                "amount": amount, "mint": minted,
                **self.outside_seed_state(caller)}

    def all_balances(self):
        bal = sparks.balances()
        escrow = sum(sparks.audit()["escrow_open"].values())
        return {"balances": bal, "escrow": escrow,
                "total": sum(bal.values()) + escrow}

    # ------------------------------------------------------------ routes
    def route_admin_ticket(self, payer="phantom", worker="checker",
                           text=DEFAULT_SEAL_TEXT, price=10,
                           worker_function_key=None,
                           worker_network_key=None,
                           sabotage=False, error=False, register=True):
        return self._route_job(
            payer=payer, worker=worker, function=ADMIN_FUNCTION,
            capability=ADMIN_CAPABILITY, text=text, price=price,
            payer_is_citizen=True,
            worker_function_key=worker_function_key,
            worker_network_key=worker_network_key,
            sabotage=sabotage, error=error, register=register)

    def route_outside_ticket(self, payer=OUTSIDE_CALLER,
                             worker="checker",
                             text=apex_function_wire.DEFAULT_TEXT,
                             price=10, payer_spend_key=None,
                             payer_network_key=None,
                             payer_function_key=None,
                             worker_function_key=None,
                             worker_network_key=None,
                             sabotage=False, error=False,
                             register=True):
        return self._route_job(
            payer=payer, worker=worker,
            function=apex_function_wire.FUNCTION_NAME,
            capability=RUN_CAPABILITY, text=text, price=price,
            payer_is_citizen=False,
            payer_spend_key=payer_spend_key,
            payer_network_key=payer_network_key,
            payer_function_key=payer_function_key,
            worker_function_key=worker_function_key,
            worker_network_key=worker_network_key,
            sabotage=sabotage, error=error, register=register)

    def _route_job(self, payer, worker, function, capability, text,
                   price, payer_is_citizen, payer_spend_key=None,
                   payer_network_key=None, payer_function_key=None,
                   worker_function_key=None, worker_network_key=None,
                   sabotage=False, error=False, register=True):
        osys, pipe = self.osys, self.pipe
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        all_before = self.all_balances()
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
            result["all_balances_before"] = all_before
            result["all_balances_after"] = self.all_balances()
            result["all_conserved"] = (
                result["all_balances_after"]["total"]
                == all_before["total"])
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
        if worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "reason": "worker_not_citizen",
                           "known_citizens": known})
        if payer_is_citizen and payer not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "reason": "payer_not_citizen",
                           "known_citizens": known})
        if not payer_is_citizen and payer in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "reason": "payer_is_citizen_not_outside",
                           "known_citizens": known})

        text_ok, text_detail = apex_function_wire.validate_text(text)
        if not text_ok:
            return finish({"ok": False,
                           "refused_at": "function_guard",
                           "payer": payer, "worker": worker,
                           "step": text_detail})
        prior_state = self._fn_state(function)
        if register:
            if function == ADMIN_FUNCTION:
                self.ensure_admin_function()
            else:
                self.ensure_function()
        if self._fn_state(function) != "live":
            return finish({"ok": False,
                           "refused_at": "function_guard",
                           "payer": payer, "worker": worker,
                           "step": {"reason":
                                    "function_code_not_persisted",
                                    "function": function,
                                    "prior_state": prior_state}})

        cargo = {"tool": LABEL_FUNCTION, "function": function,
                 "requester": payer, "worker": worker,
                 "sabotage": sabotage, "error": error, "text": text}
        step = pipe.intake(payer, LABEL_FUNCTION, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake",
                           "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

        def issue(holder, cap):
            issued = osys.kernel.issue_key(holder, cap)
            if not issued.get("ok"):
                # e.g. holder+capability revoked: no fresh key is
                # minted around the revocation; the None token is
                # refused at the prechecks below, pre-money.
                events.append("key_refused")
                return None
            events.append("key_issued")
            return issued["key"]

        # Outside caller: NO syscall key (citizen-only). The worker
        # submits and routes; the payer proves door+function+spend.
        payer_syscall_key = (issue(payer, "syscall")
                             if payer_is_citizen else None)
        if payer_spend_key is None:
            payer_spend_key = issue(payer, "ledger.spend")
        if not payer_is_citizen:
            if payer_network_key is None:
                payer_network_key = issue(payer, "network.door")
            if payer_function_key is None:
                payer_function_key = issue(payer, capability)
        worker_syscall_key = issue(worker, "syscall")
        worker_tool_key = issue(worker, "tool.call")
        if worker_network_key is None:
            worker_network_key = issue(worker, "network.door")
        if worker_function_key is None:
            worker_function_key = issue(worker, capability)
        cargo["worker_network_key"] = worker_network_key
        cargo["worker_function_key"] = worker_function_key

        job = {"ticket_id": ticket_id, "label": LABEL_FUNCTION,
               "requester": payer, "worker": worker, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(
            payer_syscall_key or worker_syscall_key, "submit",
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

        prechecks = [(payer_spend_key, "ledger.spend", payer,
                      "spend_gate"),
                     (worker_tool_key, "tool.call", worker,
                      "tool_gate"),
                     (worker_network_key, "network.door", worker,
                      "network_door"),
                     (worker_function_key, capability, worker,
                      "function_gate")]
        if not payer_is_citizen:
            prechecks += [(payer_network_key, "network.door", payer,
                           "network_door"),
                          (payer_function_key, capability, payer,
                           "function_gate")]
        for key, cap, holder, at in prechecks:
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
                  "function": function, "text": text,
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
        expected = (expected_seal(text)
                    if function == ADMIN_FUNCTION
                    else apex_function_wire.expected_stats(text))
        return finish({
            "ok": True, "ticket_id": ticket_id,
            "tool": LABEL_FUNCTION, "function": function,
            "capability": capability,
            "function_prior_state": prior_state,
            "payer": payer, "worker": worker,
            "payer_is_citizen": payer_is_citizen,
            "performer": getattr(self, "last_performer", None),
            "routed_job": routed["job"],
            "work_result": work_result,
            "result": work_result.get("result"),
            "expected": expected,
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
    with AdminWire() as wire:
        print("seed:", wire.seed("phantom", 40))
        print("seed:", wire.seed("checker", 20))
        print("outside seed:", wire.ensure_outside_caller())
        admin = wire.route_admin_ticket()
        print("\n== phantom pays checker: seal_record "
              "(function.admin) via door, price 10 ==")
        print(f"ticket {admin['ticket_id']} outcome "
              f"{admin['outcome']} grade {admin['grade']} "
              f"result {admin['result']}")
        print(apex_paid_wire._balance_table(admin))
        run_key = wire.osys.kernel.issue_key(
            "checker", "function.run")["key"]
        denied = wire.route_admin_ticket(
            payer="checker", worker="phantom",
            worker_function_key=run_key)
        print("\n== proof: run-only key refused admin function "
              "pre-money ==")
        print(f"ok={denied['ok']} refused_at="
              f"{denied['refused_at']} executions still "
              f"{wire.executions}")
        print(apex_paid_wire._balance_table(denied))
        outside = wire.route_outside_ticket()
        print("\n== outside-caller pays checker: word_stats "
              "via door, price 10 ==")
        print(f"ticket {outside['ticket_id']} outcome "
              f"{outside['outcome']} grade {outside['grade']} "
              f"all balances {outside['all_balances_after']}")
        print(apex_paid_wire._balance_table(outside))
        ok = (admin["ok"] and not denied["ok"] and outside["ok"]
              and all(r["conserved"] and r["all_conserved"]
                      and r["minted_during"] == 0
                      for r in (admin, denied, outside)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
