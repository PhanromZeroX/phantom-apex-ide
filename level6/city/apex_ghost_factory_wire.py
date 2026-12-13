"""Ghost City -> Factory exam-generation paid job (2026-12-13).

Kaream: "continue installs". Multi-step Ghost City plan runs on a
COPY only; its weaknesses become Factory exam candidates; one real
exam is cast by factory.ExamFoundry, solved by parsing its prompt
(never by reading the foundry's answer book), and graded by the
foundry. The whole job is a paid citizen-to-citizen ticket through
the OS road: keys -> submit/route -> spend/tool prechecks BEFORE
money -> escrow -> dispatch -> tool gate -> worker -> Verify
exact -> pay/refund -> record exact.

Ghost honesty: the ghost plan's balances/weaknesses are recomputed
by the verifier from the intake snapshot+entries stored in cargo;
real state hashes are captured before/after the ghost run inside
the worker and must match. The only real mutation is the paid
ticket's own settlement. No training, no checkpoints, no mutation
of citizen brains (ghost copies jobs/Sparks/tools/laws only).
"""

import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_admin_wire  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_ideas  # noqa: E402
import factory as factory_mod  # noqa: E402
import sparks  # noqa: E402

LABEL_GHOST_FACTORY = "ghost_factory"
counters = apex_hub_wire.counters

# Multi-step default plan: one clean step, then three weaknesses
# (failed delivery refund, insufficient Sparks, non-citizen worker)
# so the Factory gets real exam candidates from live balances.
DEFAULT_PLAN = [
    {"payer": "checker", "worker": "phantom", "price": 5,
     "tool": "calculate"},
    {"payer": "phantom", "worker": "checker", "price": 5,
     "tool": "get_time", "fail": True},
    {"payer": "outside-caller", "worker": "checker", "price": 999,
     "tool": "calculate"},
    {"payer": "checker", "worker": "counting_house", "price": 5,
     "tool": "calculate"},
]


def solve_arithmetic(prompt):
    """Solve 'What is A op B?' by parsing the prompt — no answer book."""
    m = re.fullmatch(
        r"What is (-?\d+) ([+\-*]) (-?\d+)\? "
        r"Answer with one integer\.", prompt or "")
    if not m:
        raise ValueError(f"unparseable arithmetic prompt: {prompt!r}")
    a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
    tree = ast.parse(f"{a} {op} {b}", mode="eval")
    return eval(compile(tree, "<exam>", "eval"),
                {"__builtins__": {}}, {})


def expected_ghost(snapshot, entries, plan):
    """Verifier's independent ghost recomputation."""
    return apex_ideas.GhostCity(snapshot, entries).run_plan(plan)


class GhostFactoryWire(apex_admin_wire.AdminWire):
    """AdminWire + ghost_factory paid exam-generation job."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.foundry = factory_mod.ExamFoundry(seed=20261213)
        self.pipe.register_worker(LABEL_GHOST_FACTORY, self._worker)
        self.pipe.register_verifier(LABEL_GHOST_FACTORY,
                                    self._ghost_verifier)
        self.osys.aios.register_tool(LABEL_GHOST_FACTORY, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_GHOST_FACTORY:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        plan = cargo.get("plan") or DEFAULT_PLAN
        snap, entries = cargo["intake_snapshot"], cargo["intake_entries"]
        hash_before = apex_ideas.state_hash(
            {"snapshot": snap, "entries": entries})
        ghost = apex_ideas.GhostCity(snap, entries).run_plan(plan)
        hash_after = apex_ideas.state_hash(
            {"snapshot": snap, "entries": entries})
        candidates = list(ghost["exam_candidates"])
        # One real Factory exam, cast + solved from prompt + graded.
        task = self.foundry.cast("arithmetic")
        if not task.get("ok"):
            return {"ok": False, "tool": LABEL_GHOST_FACTORY,
                    "error": task.get("error", "cast_failed")}
        try:
            answer = solve_arithmetic(task["prompt"])
        except Exception as exc:
            return {"ok": False, "tool": LABEL_GHOST_FACTORY,
                    "error": f"solver_failed: {exc}"}
        if cargo.get("sabotage"):
            answer += 1
        graded = self.foundry.grade(task["task_id"], answer)
        result = {
            "ghost_steps": ghost["steps"],
            "ghost_balances": ghost["ghost_balances"],
            "weaknesses": ghost["weaknesses"],
            "exam_candidates": candidates,
            "exam": {"task_id": task["task_id"],
                     "subject": task["subject"],
                     "prompt": task["prompt"],
                     "fingerprint": task["fingerprint"],
                     "answer": answer,
                     "passed": graded.get("passed"),
                     "grade": graded.get("grade")},
            "ghost_source_hash": ghost["source_hash"],
            "real_state_untouched_by_ghost":
                hash_before == hash_after,
        }
        if cargo.get("sabotage_ghost"):
            result["exam_candidates"] = candidates + ["invented"]
        return {"ok": True, "tool": LABEL_GHOST_FACTORY,
                "result": result}

    def _ghost_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        r = result.get("result") or {}
        ghost = expected_ghost(cargo["intake_snapshot"],
                               cargo["intake_entries"],
                               cargo.get("plan") or DEFAULT_PLAN)
        exam = r.get("exam") or {}
        try:
            answer_ok = exam.get("answer") == \
                solve_arithmetic(exam.get("prompt"))
        except Exception:
            answer_ok = False
        passed = (
            r.get("ghost_steps") == ghost["steps"]
            and r.get("ghost_balances") == ghost["ghost_balances"]
            and r.get("weaknesses") == ghost["weaknesses"]
            and r.get("exam_candidates") == ghost["exam_candidates"]
            and r.get("real_state_untouched_by_ghost") is True
            and exam.get("subject") == "arithmetic"
            and exam.get("passed") is True
            and exam.get("grade") == 1.0
            and answer_ok)
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    # ------------------------------------------------------------ route
    def route_ghost_factory_ticket(
            self, payer="checker", worker="phantom", price=10,
            plan=None, worker_tool_key=None, sabotage=False,
            sabotage_ghost=False):
        osys, pipe = self.osys, self.pipe
        plan = plan or [dict(s) for s in DEFAULT_PLAN]
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        minted_before = sparks.supply_report()["minted_total"]
        executions_before = self.executions

        def finish(result):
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

        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})
        if not isinstance(plan, list) or not plan or \
                not all(isinstance(s, dict) for s in plan):
            return finish({"ok": False, "refused_at": "plan_guard",
                           "payer": payer, "worker": worker})

        cargo = {"tool": LABEL_GHOST_FACTORY, "requester": payer,
                 "worker": worker, "plan": plan,
                 "sabotage": sabotage,
                 "sabotage_ghost": sabotage_ghost,
                 "intake_snapshot": snap_before,
                 "intake_entries":
                     apex_ideas.load_entries(str(self.workdir))}
        step = pipe.intake(payer, LABEL_GHOST_FACTORY, cargo,
                           price=price)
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

        job = {"ticket_id": ticket_id, "label": LABEL_GHOST_FACTORY,
               "requester": payer, "worker": worker, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(payer_syscall_key, "submit",
                                      job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "syscall_door",
                           "step": submitted})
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
            worker_tool_key, LABEL_GHOST_FACTORY,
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
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]["outcome"]})
        learned = pipe.learn(ticket_id)

        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events += ["syscall", "page_in"]
        record = {"ticket_id": ticket_id, "label": LABEL_GHOST_FACTORY,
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
            "tool": LABEL_GHOST_FACTORY,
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


def main():
    with GhostFactoryWire() as wire:
        print("seed:", wire.seed("checker", 35))
        print("seed:", wire.seed("phantom", 10))
        result = wire.route_ghost_factory_ticket()
        r = result.get("result") or {}
        print("ghost steps:", r.get("ghost_steps"))
        print("exam candidates:", r.get("exam_candidates"))
        print("exam:", r.get("exam"))
        print("balances:", result["balances_before"], "->",
              result["balances_after"],
              "conserved:", result["conserved"])


if __name__ == "__main__":
    main()
