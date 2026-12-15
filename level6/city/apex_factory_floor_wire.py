"""Factory floor ticket tools through the Apex OS (2026-12-15).

Kaream ordered the shelved Factory installs finished: jobs
1-20 as equipment, never citizens. This wire puts the whole
floor on the same OS road every other ticket tool rides:
keys -> submit/route -> spend/tool prechecks BEFORE money ->
escrow -> dispatch -> tool gate -> worker -> Verify (recompute)
-> pay/refund -> record exact.

Tools (CLI underscore names; pipeline labels follow the
existing hyphen convention where one exists):

  exam              -> exam            (job 1, foundry-graded)
  lesson_press      -> lesson-press    (job 2, inspector gate)
  repair_bay        -> repair-bay      (job 3)
  continuing_ed     -> continuing-ed   (job 4, plans only)
  data_refinery     -> data-refinery   (job 5)
  husk_shop         -> husk-shop       (job 6, specs only)
  equipment_forge   -> equipment-forge (job 7, guard registry)
  quest             -> quest           (job 10, post to board)
  arena             -> arena           (job 12, prize 0 inside;
                                        ticket price is the pay)
  event_maker       -> event-maker     (job 9)
  news_press        -> news-press      (job 11)
  workshop_demos    -> workshop-demos  (job 13)
  morale_keeper     -> morale-keeper   (job 14)
  engine_run        -> engine          (jobs 18-20 machinery;
                                        15-17 learner slots are
                                        future citizens, citizen
                                        stays None in the result)
  improvement_cycle -> improvement-cycle (Stage 5 loop; inner
                                        prices 0, moves no Sparks)

Every ledger/registry lives in the tenant workdir — foundry
answers/fingerprints, lessons, spice, engine, loop and jobs
3-7 receipts — never HERE defaults. The exam worker solves by
parsing the prompt (ghost_factory precedent), never by reading
the foundry answer book. No training launches anywhere here:
continuing-ed plans, the improvement loop presses lessons and
casts exams, and that is all.
"""

import json
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_ghost_factory_wire  # noqa: E402
import engine as engine_mod  # noqa: E402
import factory as factory_mod  # noqa: E402
import improvement_loop as loop_mod  # noqa: E402
import sparks  # noqa: E402
import spice as spice_mod  # noqa: E402

counters = apex_ghost_factory_wire.counters
solve_arithmetic = apex_ghost_factory_wire.solve_arithmetic

TOOL_LABELS = {
    "exam": "exam",
    "lesson_press": "lesson-press",
    "repair_bay": "repair-bay",
    "continuing_ed": "continuing-ed",
    "data_refinery": "data-refinery",
    "husk_shop": "husk-shop",
    "equipment_forge": "equipment-forge",
    "quest": "quest",
    "arena": "arena",
    "event_maker": "event-maker",
    "news_press": "news-press",
    "workshop_demos": "workshop-demos",
    "morale_keeper": "morale-keeper",
    "engine_run": "engine",
    "improvement_cycle": "improvement-cycle",
}
FACTORY_TOOLS = tuple(TOOL_LABELS)


def _read_jsonl(path):
    rows = []
    path = Path(path)
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


class FactoryFloorWire(apex_ghost_factory_wire.GhostFactoryWire):
    """GhostFactoryWire + the whole Factory floor as tools."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        tenant = Path(self.workdir)
        self.factory = factory_mod.Factory(
            seed=20261215, tenant_dir=tenant)
        # Ghost exam casting shares the persistent foundry.
        self.foundry = self.factory.foundry
        self.spice = spice_mod.SpiceLayer(
            ledger_path=tenant / "spice_ledger.jsonl",
            inspector=self.factory.inspector)
        self.engine = engine_mod.Engine(
            ledger_path=tenant / "engine_ledger.jsonl")
        self._register_engine_roles()
        self.loop = loop_mod.ImprovementLoop(
            self.pipe, factory=self.factory, spice=self.spice,
            ledger_path=tenant / "improvement_loop_ledger.jsonl")
        for citizen in ("phantom", "checker"):
            self.loop.register_solver(
                citizen, self._exam_solver)
        self._register_floor()

    def _register_floor(self):
        """(Re)register every floor label on the pipeline.

        Inner tickets (arena/improvement exams, lesson press)
        re-register exam/lesson-press workers as they run, so
        the floor re-registers before each outer ticket —
        verifiers stay the modules' own, workers route through
        _worker for execution counting.
        """
        self.factory.register_on_pipeline(self.pipe)
        self.spice.register_on_pipeline(
            self.pipe, foundry=self.factory.foundry,
            solver=self._exam_solver)
        self.engine.register_on_pipeline(self.pipe)
        self.loop.register_on_pipeline(self.pipe)
        self._module_workers = {
            label: self.pipe.workers[label]
            for label in TOOL_LABELS.values()
            if label in self.pipe.workers}
        for label in TOOL_LABELS.values():
            self.pipe.register_worker(label, self._worker)
            self.osys.aios.register_tool(label, "tool.call")

    # ------------------------------------------------------------- hands
    @staticmethod
    def _exam_solver(cargo):
        return solve_arithmetic(cargo["prompt"])

    def _register_engine_roles(self):
        # Equipment stand-ins in future-citizen slots 15-17.
        def proposer(task, feedback):
            return {"answer": solve_arithmetic(task["prompt"]),
                    "by": "equipment stand-in (slot 15)"}

        def critic(task, proposal):
            flaws = []
            try:
                expected = solve_arithmetic(task["prompt"])
            except Exception:
                flaws.append("task prompt is not arithmetic "
                             "the room can check")
                return {"flaws": flaws}
            if proposal.get("answer") != expected:
                flaws.append("proposal answer does not match "
                             "the task arithmetic")
            return {"flaws": flaws}

        def judge(task, proposal, critique):
            passed = not critique.get("flaws")
            return {"passed": passed,
                    "grade": 1.0 if passed else 0.0,
                    "note": "judged against recomputed arithmetic"}

        self.engine.register_proposer(
            "equipment-proposer", proposer)
        self.engine.register_critic("equipment-critic", critic)
        self.engine.register_judge("equipment-judge", judge)

    def _worker(self, cargo):
        tool = cargo.get("tool")
        if tool not in TOOL_LABELS:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        label = TOOL_LABELS[tool]
        if tool == "exam":
            answer = solve_arithmetic(cargo["prompt"])
            if cargo.get("sabotage"):
                answer += 1
            return answer
        result = self._module_workers[label](cargo)
        if tool == "engine_run" and isinstance(result, dict):
            result = dict(result)
            result["learner_slots"] = {
                str(job): slot for job, slot
                in self.engine.learner_slots().items()}
        return result

    # ------------------------------------------------------------- cargo
    def _learn_rows(self):
        return _read_jsonl(
            Path(self.workdir) / "pipeline_learn_ledger.jsonl")

    def _cargo(self, tool, payer, worker, opts):
        tenant = Path(self.workdir)
        rows = self._learn_rows()
        base = {"tool": tool, "requester": payer, "worker": worker}
        if tool == "exam":
            task = self.factory.foundry.cast(
                opts.get("subject", "arithmetic"))
            if not task.get("ok"):
                return None, task
            base.update({
                "task_id": task["task_id"],
                "subject": task["subject"],
                "prompt": task["prompt"],
                "fingerprint": task["fingerprint"],
                "inspection": task.get("inspection"),
                "sabotage": bool(opts.get("sabotage"))})
        elif tool == "lesson_press":
            base["rows"] = opts.get("rows", rows)
        elif tool == "repair_bay":
            base.update({"rows": opts.get("rows", rows),
                         "citizen": opts.get("citizen"),
                         "min_samples": opts.get("min_samples", 3)})
        elif tool == "continuing_ed":
            base.update({
                "citizen": opts.get("citizen", "memory-keeper"),
                "idle_seconds": opts.get("idle_seconds", 3600),
                "slices_today": opts.get("slices_today", 0),
                "focus": opts.get("focus")})
        elif tool == "data_refinery":
            if "rows" in opts:
                base.update({
                    "rows": opts["rows"],
                    "required_fields": opts.get(
                        "required_fields", ["prompt", "target"])})
            else:
                # Clean the tenant Learn ledger itself: identity
                # ticket_id, kind label, text label, target
                # outcome — real rows, no invented fields.
                base.update({
                    "rows": rows,
                    "required_fields": ["ticket_id", "label",
                                        "outcome"],
                    "identity_field": "ticket_id",
                    "kind_field": "label",
                    "text_field": "label",
                    "target_field": "outcome"})
        elif tool == "husk_shop":
            base.update({
                "name": opts.get("name", "amigo-husk"),
                "d_model": opts.get("d_model", 384),
                "layers": opts.get("layers", 6),
                "heads": opts.get("heads", 6),
                "vocab": opts.get("vocab", 8192),
                "context": opts.get("context", 1024)})
        elif tool == "equipment_forge":
            base["guard"] = opts.get("guard")
        elif tool == "quest":
            stamp = uuid.uuid4().hex[:8]
            base.update({
                "poster": payer,
                "title": opts.get(
                    "title", f"Factory floor quest {stamp}"),
                "description": opts.get(
                    "description",
                    "Optional side-quest posted by the "
                    "Factory floor quest board."),
                "quest_price": opts.get("quest_price", 1),
                "difficulty": opts.get("difficulty", "normal")})
        elif tool == "arena":
            other = "phantom" if worker != "phantom" else "checker"
            base.update({"citizen_a": worker, "citizen_b": other,
                         "subject": "arithmetic"})
        elif tool == "event_maker":
            starts = (datetime.now() + timedelta(days=7)) \
                .isoformat(timespec="seconds")
            base.update({
                "title": opts.get(
                    "title",
                    f"Weekly challenge {uuid.uuid4().hex[:8]}"),
                "kind": opts.get("kind", "weekly_challenge"),
                "starts_at": opts.get("starts_at", starts),
                "description": opts.get("description", "")})
        elif tool == "news_press":
            base.update({
                "learn_rows": rows,
                "lessons": _read_jsonl(
                    tenant / "factory_lessons.jsonl"),
                "spice_rows": _read_jsonl(
                    tenant / "spice_ledger.jsonl"),
                "date_label": opts.get(
                    "date_label",
                    datetime.now().strftime("%Y-%m-%d"))})
        elif tool == "workshop_demos":
            source = next(
                (row for row in reversed(rows)
                 if row.get("worker") == worker
                 and row.get("outcome") == "completed"
                 and row.get("lesson_eligible") is True), None)
            base.update({
                "citizen": worker,
                "learn_row": source,
                "title": opts.get(
                    "title",
                    f"Demo {uuid.uuid4().hex[:8]}"),
                "prompt": opts.get(
                    "prompt",
                    "A verified job was completed on the "
                    "pipeline road."),
                "target": opts.get(
                    "target",
                    "Verify the result before delivering it, "
                    "every time.")})
        elif tool == "morale_keeper":
            base.update({"learn_rows": rows, "citizen": worker})
        elif tool == "engine_run":
            base.update({
                "task": {"prompt": opts.get(
                    "prompt",
                    "What is 96 + 6? "
                    "Answer with one integer.")},
                "proposer": "equipment-proposer",
                "critic": "equipment-critic",
                "judge": "equipment-judge",
                "requester": payer, "price": 0,
                "funding": "free"})
        elif tool == "improvement_cycle":
            base.update({
                "pipeline_rows": rows,
                "engine_rows": _read_jsonl(
                    tenant / "engine_ledger.jsonl"),
                "spice_rows": _read_jsonl(
                    tenant / "spice_ledger.jsonl"),
                "payer": payer,
                "exam_price": 0, "press_price": 0,
                "quest_price": 0, "sparks_budget": 0,
                "date_label": opts.get(
                    "date_label",
                    datetime.now().strftime("%Y-%m-%d"))})
        return base, None

    # ------------------------------------------------------------- route
    def route_factory_ticket(self, tool, payer="phantom",
                             worker="checker", price=0,
                             worker_tool_key=None, **opts):
        """One Factory floor tool down the full OS road."""
        if tool not in TOOL_LABELS:
            return {"ok": False, "refused_at": "unknown_tool",
                    "tool": tool, "known": list(FACTORY_TOOLS)}
        label = TOOL_LABELS[tool]
        self._register_floor()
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

        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "tool": tool, "payer": payer,
                           "worker": worker,
                           "known_citizens": known})
        cargo, refusal = self._cargo(tool, payer, worker, opts)
        if refusal is not None:
            return finish({"ok": False, "refused_at": "cargo",
                           "tool": tool, "step": refusal})

        step = pipe.intake(payer, label, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake",
                           "tool": tool, "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "step": step})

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

        job = {"ticket_id": ticket_id, "label": label,
               "requester": payer, "worker": worker, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(payer_syscall_key, "submit",
                                      job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool,
                           "refused_at": "syscall_door",
                           "step": submitted})
        events += ["syscall", "gate_checked"]
        routed = osys.aios.syscall(worker_syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool,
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
                               "tool": tool, "refused_at": at,
                               "step": check,
                               "ticket_stage":
                                   pipe.tickets[ticket_id]["stage"]})

        step = pipe.price(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "refused_at": "price",
                           "step": step})
        balances_held = self.balances(payer, worker)
        step = pipe.dispatch(ticket_id, worker=worker)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "refused_at": "dispatch",
                           "step": step,
                           "balances_held": balances_held})

        events.append("gate_checked")
        gated = osys.aios.call_tool(
            worker_tool_key, label,
            lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events += ["key_refused", "tool_denied"]
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "refused_at": "tool_gate",
                           "step": gated,
                           "balances_held": balances_held})
        events.append("tool_call")
        executed = gated["result"]
        if not executed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "refused_at": "execute",
                           "step": executed,
                           "balances_held": balances_held})
        work_result = executed["result"]

        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "tool": tool, "refused_at": "verify",
                           "step": verified,
                           "work_result": work_result,
                           "balances_held": balances_held,
                           "outcome": pipe.tickets[ticket_id]
                           ["outcome"]})
        learned = pipe.learn(ticket_id)

        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events += ["syscall", "page_in"]
        record = {"ticket_id": ticket_id, "label": label,
                  "tool": tool, "result": work_result,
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
            "ok": True, "ticket_id": ticket_id, "tool": tool,
            "label": label, "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "work_result": work_result,
            "result": work_result,
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "settled": verified.get("settled"),
            "balances_held": balances_held,
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })
