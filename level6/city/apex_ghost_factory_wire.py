"""Ghost City -> Factory exam-generation paid job (2026-12-13,
finished 2026-12-15 as the Ghost City Engine).

Kaream: finish the shelved installs. A Ghost City plan (or
several, compared) runs on a COPY only — tools+permissions,
escrow holds, daily Sparks budget, standing laws, components/
generation all simulated (ghost_engine). Weaknesses come back
structured; exam candidates {weakness, subject, source_step}
select the Factory foundry subject that is actually cast (never
a hardcoded arithmetic exam), solved by parsing its prompt
(never by reading the foundry's answer book), graded by the
foundry. After Verify passes, pressable candidates are pressed
into inspector-gated lessons through the Factory floor lesson
press (factory.LessonPress); unpressable shapes are skipped by
name. Every completed ghost run is persisted to the tenant
ledger (ghost_runs.jsonl). The whole job is a paid citizen-to-
citizen ticket through the OS road: keys -> submit/route ->
spend/tool prechecks BEFORE money -> escrow -> dispatch -> tool
gate -> worker -> Verify exact -> pay/refund -> record exact.

Ghost honesty: the verifier recomputes the ghost (and any plan
comparison) from the intake snapshot+entries stored in cargo and
hash-checks that intake state is untouched. The only real
mutations are the paid ticket's own settlement, the cast exam,
pressed lessons, and the ghost-run ledger row. No training, no
checkpoints, no mutation of citizen brains.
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
import ghost_engine  # noqa: E402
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
     "tool": "calculate", "fail": True},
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


def solve_exam(subject, prompt):
    """Solve any foundry subject by parsing the prompt only."""
    prompt = prompt or ""
    if subject == "arithmetic":
        return solve_arithmetic(prompt)
    if subject == "sequence":
        m = re.fullmatch(
            r"The sequence ([\d, ]+), \.\.\. continues by the "
            r"same step each time\. What is the next term\? "
            r"Answer with one integer\.", prompt)
        if not m:
            raise ValueError(f"unparseable sequence prompt: {prompt!r}")
        terms = [int(x) for x in m.group(1).split(",")]
        return terms[-1] + (terms[1] - terms[0])
    if subject == "sorting":
        m = re.fullmatch(
            r"Sort these numbers from smallest to largest: "
            r"([\d, ]+)\. Answer with a list of integers\.", prompt)
        if not m:
            raise ValueError(f"unparseable sorting prompt: {prompt!r}")
        return sorted(int(x) for x in m.group(1).split(","))
    if subject == "word_length":
        m = re.fullmatch(
            r"How many letters are in the string '([^']+)'\? "
            r"Answer with one integer\.", prompt)
        if not m:
            raise ValueError(
                f"unparseable word_length prompt: {prompt!r}")
        return len(m.group(1))
    if subject == "even_sum":
        m = re.fullmatch(
            r"Add up only the even numbers in this list: "
            r"([\d, ]+)\. Answer with one integer\.", prompt)
        if not m:
            raise ValueError(f"unparseable even_sum prompt: {prompt!r}")
        return sum(v for v in (int(x) for x in m.group(1).split(","))
                   if v % 2 == 0)
    raise ValueError(f"no prompt solver for subject {subject!r}")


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
    def _foundry(self):
        factory = getattr(self, "factory", None)
        return factory.foundry if factory is not None else self.foundry

    def _lesson_press(self):
        factory = getattr(self, "factory", None)
        if factory is not None:
            return factory.press
        if getattr(self, "_press", None) is None:
            from pathlib import Path
            self._press = factory_mod.LessonPress(
                lesson_ledger_path=Path(self.workdir)
                / "factory_lessons.jsonl")
        return self._press

    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_GHOST_FACTORY:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        snap, entries = cargo["intake_snapshot"], cargo["intake_entries"]
        intake = {"snapshot": snap, "entries": entries}
        hash_before = apex_ideas.state_hash(intake)
        city = apex_ideas.GhostCity(snap, entries)
        comparison = None
        if cargo.get("plans"):
            comparison = city.compare_plans(cargo["plans"])
            winner = comparison["ranking"][0]
            ghost = city.run_plan(winner["plan"])
        else:
            ghost = city.run_plan(cargo.get("plan") or DEFAULT_PLAN)
        hash_after = apex_ideas.state_hash(intake)
        candidates = list(ghost["exam_candidates"])
        # The first structured candidate selects the foundry
        # subject actually cast. A clean plan casts no exam —
        # honestly, instead of an unrelated hardcoded one.
        exam = None
        if candidates:
            subject = candidates[0]["subject"]
            task = self._foundry().cast(subject)
            if not task.get("ok"):
                return {"ok": False, "tool": LABEL_GHOST_FACTORY,
                        "error": task.get("error", "cast_failed")}
            try:
                answer = solve_exam(subject, task["prompt"])
            except Exception as exc:
                return {"ok": False, "tool": LABEL_GHOST_FACTORY,
                        "error": f"solver_failed: {exc}"}
            if cargo.get("sabotage"):
                answer = (list(reversed(answer))
                          if isinstance(answer, list) else answer + 1)
            graded = self._foundry().grade(task["task_id"], answer)
            exam = {"task_id": task["task_id"],
                    "subject": task["subject"],
                    "selected_by": candidates[0],
                    "prompt": task["prompt"],
                    "fingerprint": task["fingerprint"],
                    "answer": answer,
                    "passed": graded.get("passed"),
                    "grade": graded.get("grade")}
        result = {
            "ghost_steps": ghost["steps"],
            "ghost_balances": ghost["ghost_balances"],
            "sparks_delta": ghost["sparks_delta"],
            "sparks_delta_total": ghost["sparks_delta_total"],
            "settled_sparks": ghost["settled_sparks"],
            "ghost_escrow_open": ghost["ghost_escrow_open"],
            "ghost_budget": ghost["ghost_budget"],
            "ghost_generation": ghost["ghost_generation"],
            "weaknesses": ghost["weaknesses"],
            "exam_candidates": candidates,
            "comparison": ({"winner": comparison["winner"],
                            "ranked_by": comparison["ranked_by"],
                            "ranking": [{
                                k: entry[k] for k in
                                ("rank", "name", "weakness_count",
                                 "sparks_delta",
                                 "sparks_delta_total",
                                 "settled_sparks",
                                 "ghost_balances",
                                 "ghost_escrow_open",
                                 "ghost_generation")}
                                for entry in comparison["ranking"]]}
                           if comparison else None),
            "exam": exam,
            "ghost_source_hash": ghost["source_hash"],
            "intake_hash": hash_before,
            "real_state_untouched_by_ghost":
                hash_before == hash_after,
        }
        if cargo.get("sabotage_ghost"):
            result["exam_candidates"] = candidates + [{
                "weakness": "invented", "subject": "arithmetic",
                "source_step": 99}]
        return {"ok": True, "tool": LABEL_GHOST_FACTORY,
                "result": result}

    def _ghost_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        r = result.get("result") or {}
        city = apex_ideas.GhostCity(cargo["intake_snapshot"],
                                    cargo["intake_entries"])
        comparison_ok = True
        if cargo.get("plans"):
            comparison = city.compare_plans(cargo["plans"])
            ghost = city.run_plan(comparison["ranking"][0]["plan"])
            shown = (r.get("comparison") or {}).get("ranking") or []
            comparison_ok = (
                (r.get("comparison") or {}).get("winner")
                == comparison["winner"]
                and [e.get("name") for e in shown]
                == [e["name"] for e in comparison["ranking"]]
                and [e.get("weakness_count") for e in shown]
                == [e["weakness_count"]
                    for e in comparison["ranking"]])
        else:
            ghost = city.run_plan(cargo.get("plan") or DEFAULT_PLAN)
        intake_hash = apex_ideas.state_hash(
            {"snapshot": cargo["intake_snapshot"],
             "entries": cargo["intake_entries"]})
        exam = r.get("exam")
        candidates = ghost["exam_candidates"]
        if candidates:
            try:
                answer_ok = exam.get("answer") == solve_exam(
                    exam.get("subject"), exam.get("prompt"))
            except Exception:
                answer_ok = False
            exam_ok = (isinstance(exam, dict)
                       and exam.get("subject")
                       == candidates[0]["subject"]
                       and exam.get("selected_by") == candidates[0]
                       and exam.get("passed") is True
                       and exam.get("grade") == 1.0
                       and answer_ok)
        else:
            exam_ok = exam is None
        passed = (
            r.get("ghost_steps") == ghost["steps"]
            and r.get("ghost_balances") == ghost["ghost_balances"]
            and r.get("sparks_delta") == ghost["sparks_delta"]
            and r.get("ghost_escrow_open")
            == ghost["ghost_escrow_open"]
            and r.get("ghost_budget") == ghost["ghost_budget"]
            and r.get("ghost_generation")
            == ghost["ghost_generation"]
            and r.get("weaknesses") == ghost["weaknesses"]
            and r.get("exam_candidates") == candidates
            and r.get("ghost_source_hash") == ghost["source_hash"]
            and r.get("intake_hash") == intake_hash
            and r.get("real_state_untouched_by_ghost") is True
            and comparison_ok and exam_ok)
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    # ------------------------------------------- lessons + persistence
    def _press_lessons(self, candidates, ticket_id):
        """Press pressable candidates through the inspector gate.

        Called only after Verify passed, so lesson_eligible rows
        rest on verification that actually ran. Unpressable
        shapes are skipped by name, never force-pressed.
        """
        rows, skipped = ghost_engine.lesson_rows_for_candidates(
            candidates, ticket_id)
        by_ticket = {row["ticket_id"]: row.pop("_candidate")
                     for row in rows}
        pressed = self._lesson_press().press_rows(rows) if rows \
            else {"lessons": [], "rejected": []}
        lessons = [{
            "lesson_id": lesson["lesson_id"],
            "source_ticket_id": lesson["source_ticket_id"],
            "failure_code": lesson["failure_code"],
            "fingerprint": lesson["fingerprint"],
            "candidate": by_ticket.get(lesson["source_ticket_id"]),
        } for lesson in pressed["lessons"]]
        return {"lessons_pressed": lessons,
                "lessons_rejected": pressed["rejected"],
                "lessons_skipped": skipped}

    def _persist_ghost_run(self, ticket_id, cargo, result,
                           outcome, extra=None):
        record = {
            "source": "ghost_factory_ticket",
            "ticket_id": ticket_id,
            "outcome": outcome,
            "plan": cargo.get("plan"),
            "plans": cargo.get("plans"),
            "weaknesses": result.get("weaknesses"),
            "exam_candidates": result.get("exam_candidates"),
            "comparison": result.get("comparison"),
            "exam": result.get("exam"),
            "ghost_balances": result.get("ghost_balances"),
            "sparks_delta": result.get("sparks_delta"),
            "ghost_escrow_open": result.get("ghost_escrow_open"),
            "ghost_budget": result.get("ghost_budget"),
            "ghost_generation": result.get("ghost_generation"),
            "ghost_source_hash": result.get("ghost_source_hash"),
            "intake_hash": result.get("intake_hash"),
            "real_state_untouched_by_ghost":
                result.get("real_state_untouched_by_ghost"),
        }
        if extra:
            record.update(extra)
        return ghost_engine.append_ghost_run(self.workdir, record)

    # ------------------------------------------------------------ route
    def route_ghost_factory_ticket(
            self, payer="checker", worker="phantom", price=10,
            plan=None, plans=None, worker_tool_key=None,
            sabotage=False, sabotage_ghost=False):
        osys, pipe = self.osys, self.pipe
        plan = plan or [dict(s) for s in DEFAULT_PLAN]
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

        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})
        if plans is not None:
            named = plans.items() if isinstance(plans, dict) else \
                [(e.get("name"), e.get("plan")) for e in plans
                 if isinstance(e, dict)] \
                if isinstance(plans, list) else []
            named = list(named)
            if not named or not all(
                    isinstance(pl, list) and pl and all(
                        isinstance(step, dict) for step in pl)
                    for _name, pl in named):
                return finish({"ok": False,
                               "refused_at": "plan_guard",
                               "payer": payer, "worker": worker})
        elif not isinstance(plan, list) or not plan or \
                not all(isinstance(s, dict) for s in plan):
            return finish({"ok": False, "refused_at": "plan_guard",
                           "payer": payer, "worker": worker})

        cargo = {"tool": LABEL_GHOST_FACTORY, "requester": payer,
                 "worker": worker, "plan": plan, "plans": plans,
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
            persisted = self._persist_ghost_run(
                ticket_id, cargo,
                (work_result.get("result") or {}),
                outcome="verify_failed_refunded")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "ghost_run_persisted": persisted,
                           "refused_at": "verify", "step": verified,
                           "work_result": work_result,
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]["outcome"]})
        # Verify passed: press inspector-gated lessons from the
        # verified candidates and persist the ghost run to the
        # tenant ledger. Both ride in the recorded result.
        ghost_result = work_result.get("result") or {}
        ghost_result.update(self._press_lessons(
            ghost_result.get("exam_candidates"), ticket_id))
        ghost_result["ghost_run_persisted"] = \
            self._persist_ghost_run(
                ticket_id, cargo, ghost_result, outcome="verified",
                extra={"lessons_pressed":
                       ghost_result["lessons_pressed"],
                       "lessons_skipped":
                       ghost_result["lessons_skipped"]})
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
