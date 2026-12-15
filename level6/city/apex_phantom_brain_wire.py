"""Phantom brain ticket wire — R53 as a city ticket (GEN 18).

The graduated R53 brain (phantom_brain.py) joins the ticket road
as tool label "phantom_brain": a citizen pays Phantom, Phantom
himself is the worker (the brain is his), and the ticket text is
answered by the real brain through the hub doorway — prepare_turn
deposits, citable-gate generation, TOOL: calls through
hub.call_tool, prose through hub.check_reply, one bounce retry,
tool-result feedback capped at 3 steps.

    capability keys for BOTH citizens
      -> payer submits via syscall door
      -> worker (phantom) picks the job up via syscall door
      -> spend/tool prechecks BEFORE money
      -> pipeline Price: escrow_hold payer -> escrow
      -> Dispatch to phantom
      -> AIOS tool gate (worker's key) -> pipeline Execute
         (brain ticket under the project venv interpreter —
         the CLI process is system python with no torch, so the
         worker crosses to phantom_brain.run_brain_subprocess;
         home-only, never the hosted daemon)
      -> pipeline Verify: the result must be a shipped, guarded
         reply carrying the R53 record (round 53, checkpoint md5);
         a bounced-twice / load-failed / sabotaged result fails
         verification and refunds the payer
      -> Learn -> result recorded exact through the door

Money: real sparks.py logic on the tenant ledger; the real city
books are never written by the wire. Proof tickets run at price 0
so balances are preserved exactly. No training, no exam.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_factory_floor_wire  # noqa: E402
import apex_hub_wire  # noqa: E402
import phantom_brain  # noqa: E402
import sparks  # noqa: E402

LABEL_BRAIN = "phantom_brain"
counters = apex_hub_wire.counters


def verify_brain_result(result):
    """(ok, detail): a shipped guarded reply + the R53 record."""
    if not isinstance(result, dict) or not result.get("ok"):
        return False, {"reason": "not_ok",
                       "status": (result or {}).get("status")}
    brain = result.get("brain") or {}
    checks = {
        "shipped": result.get("status") == "shipped",
        "reply_nonempty": bool(str(result.get("reply") or "").strip()),
        "round_53": brain.get("round") == 53,
        "checkpoint_md5": brain.get("checkpoint_md5")
        == phantom_brain.BRAIN_RECORD["checkpoint_md5"],
        "home_only": brain.get("home_only") is True,
        "tool_calls_list": isinstance(result.get("tool_calls"), list),
    }
    return all(checks.values()), checks


class PhantomBrainWire(apex_factory_floor_wire.FactoryFloorWire):
    """FactoryFloorWire + the phantom_brain ticket type.

    brain_runner is injectable so checkpoint-free tests can route
    a whole ticket with a scripted brain result; the default
    runner is the real venv subprocess.
    """

    def __init__(self, workdir=None, brain_runner=None):
        super().__init__(workdir=workdir)
        self.brain_runner = brain_runner \
            or phantom_brain.run_brain_subprocess
        self.pipe.register_worker(LABEL_BRAIN, self._worker)
        self.pipe.register_verifier(LABEL_BRAIN, self._brain_verifier)
        self.osys.aios.register_tool(LABEL_BRAIN, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_BRAIN:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        result = self.brain_runner(cargo.get("text") or "")
        if cargo.get("sabotage") and isinstance(result, dict):
            # A reply that never shipped: verification must fail
            # on the status and refund.
            result = {**result, "status": "sabotaged_unshipped"}
        return {"ok": bool(result.get("ok")), "tool": LABEL_BRAIN,
                "result": result}

    def _brain_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_brain_result(result.get("result"))
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    # ------------------------------------------------------------ route
    def route_phantom_brain_ticket(
            self, text, payer="checker", worker="phantom",
            price=0, worker_tool_key=None, sabotage=False):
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
            result.update({
                "before": before, "after": after,
                "deltas": {k: after[k] - before[k] for k in before},
                "events": events,
                "balances_before": balances_before,
                "balances_after": self.balances(payer, worker),
                "minted_during":
                    sparks.supply_report()["minted_total"]
                    - minted_before,
                "executions_before": executions_before,
                "executions_after": self.executions,
                "sparks_entries_before":
                    snap_before["city"]["sparks_entries"],
                "sparks_entries_after":
                    snap_after["city"]["sparks_entries"],
            })
            result["conserved"] = (
                result["balances_after"]["total"]
                == balances_before["total"])
            return result

        # Pre-money guards: named citizens, Phantom is the brain
        # (worker), no self-dealing, words on the ticket.
        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})
        if worker != "phantom":
            return finish({"ok": False, "refused_at": "brain_worker",
                           "payer": payer, "worker": worker,
                           "error": "the phantom_brain ticket's "
                                    "worker is phantom himself"})
        if payer == worker:
            return finish({"ok": False, "refused_at": "self_dealing",
                           "payer": payer, "worker": worker})
        if not isinstance(text, str) or not text.strip():
            return finish({"ok": False, "refused_at": "empty_ticket",
                           "payer": payer, "worker": worker})

        cargo = {"tool": LABEL_BRAIN, "requester": payer,
                 "worker": worker, "text": text,
                 "sabotage": sabotage}
        step = pipe.intake(payer, LABEL_BRAIN, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake",
                           "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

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

        job = {"ticket_id": ticket_id, "label": LABEL_BRAIN,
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
        events += ["syscall", "gate_checked"]
        routed = osys.aios.syscall(worker_syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "scheduler", "step": routed})
        events += ["syscall", "routed"]

        for key, cap, holder, at in (
                (payer_spend_key, "ledger.spend", payer,
                 "spend_gate"),
                (worker_tool_key, "tool.call", worker, "tool_gate")):
            events.append("gate_checked")
            check = osys.kernel.check_key(key, cap)
            if not check["ok"] or check["holder"] != holder:
                events.append("key_refused")
                return finish({"ok": False, "ticket_id": ticket_id,
                               "refused_at": at, "step": check,
                               "ticket_stage":
                                   pipe.tickets[ticket_id]["stage"]})

        step = pipe.price(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "price", "step": step})
        balances_held = self.balances(payer, worker)
        step = pipe.dispatch(ticket_id, worker=worker)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "dispatch", "step": step,
                           "balances_held": balances_held})

        events.append("gate_checked")
        gated = osys.aios.call_tool(
            worker_tool_key, LABEL_BRAIN,
            lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events += ["key_refused", "tool_denied"]
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": gated,
                           "balances_held": balances_held})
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
                           "result": work_result.get("result"),
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]["outcome"]})
        learned = pipe.learn(ticket_id)

        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events += ["syscall", "page_in"]
        record = {"ticket_id": ticket_id, "label": LABEL_BRAIN,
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
            "tool": LABEL_BRAIN,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "work_result": work_result,
            "result": work_result.get("result"),
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "settled": verified.get("settled"),
            "balances_held": balances_held,
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })
