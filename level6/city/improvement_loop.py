"""Phantom City Improvement Loop — Stage 5 of the hub big upgrade.

Kaream's ruling (2026-12-11): close the self-improvement loop.
Grades from every stage feed back so the city improves itself
without Kaream pushing each step:

    read Learn ledgers -> aggregate verified grades
      -> find the weakest skill (enough samples, below threshold)
      -> cast targeted foundry exams for it
      -> press the verified failures into lessons
         (LessonPress + QualityInspector, NO BAD HABITS)
      -> teach / route the citizen (morale difficulty + quest)
      -> re-examine, measure the delta honestly
      -> publish the cycle in the Gazette, record it in the
         loop ledger with before/after grades

Guardrails, baked in:

  * NO BAD HABITS: only verified rows (``lesson_eligible`` /
    judge-graded) drive aggregation, weakness detection, or
    lessons. Unverified rows are counted and excluded.
  * Minimum samples: a skill with too few verified grades is
    never acted on, however bad it looks.
  * Hard cycle budget: Sparks and fuel are checked BEFORE
    every priced action; the cycle stops rather than overspend.
    Every action that spends Sparks rides a Stage 1 pipeline
    ticket. This module never mints.
  * Healthy city, quiet cycle: no weakness above threshold
    means the cycle reports healthy and does nothing — no
    exams, no lessons, no tickets.
  * Honest measurement: re-exam delta is improved / flat /
    worse against the diagnostic exams taken this cycle.
    Worse flags the citizen for the repair bay; the loop
    never silently continues past a regression.

Machinery, not brains: citizens plug in as registered solver
callables (``solver(cargo) -> answer``, the foundry exam
signature) and optional teacher callables
(``teacher(lessons) -> anything``) that deliver pressed
lessons to the citizen's next training. Until trained citizens
exist, tests register plain functions. The loop conducts,
meters, records, and reports — it never invents a grade.
"""

import json
import uuid
from datetime import datetime
from pathlib import Path

import factory as factory_module
import spice as spice_module

HERE = Path(__file__).resolve().parent
LOOP_LEDGER_PATH = HERE / "improvement_loop_ledger.jsonl"

DEFAULT_MIN_SAMPLES = 3
DEFAULT_WEAKNESS_THRESHOLD = 0.7
DEFAULT_DIAGNOSTIC_EXAMS = 3
DEFAULT_REEXAM_EXAMS = 3
DEFAULT_SPARKS_BUDGET = 20
DEFAULT_FUEL_BUDGET = 60
DEFAULT_EXAM_PRICE = 1
DEFAULT_PRESS_PRICE = 1
DEFAULT_QUEST_PRICE = 2

# Fuel is the loop's internal work meter (not Sparks): each
# conducted action costs fuel so a cycle cannot run unbounded.
FUEL_COSTS = {"exam": 3, "lesson_press": 2, "quest": 1, "teach": 1}

# Delta verdicts. Closed list, like every other city vocabulary.
DELTA_VERDICTS = ("improved", "flat", "worse", "unmeasured")

# Cycle outcomes. Closed list.
CYCLE_STATUSES = (
    "healthy",
    "improved",
    "flat",
    "worse_flagged_repair",
    "budget_exceeded",
    "no_solver_registered",
    "bad_cycle_request",
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _refusal(status, error, **extra):
    result = {"ok": False, "status": status, "error": error}
    result.update(extra)
    return result


def _read_jsonl(path):
    """Read a JSONL ledger; malformed lines counted, not hidden."""
    rows = []
    malformed = 0
    path = Path(path)
    if not path.exists():
        return rows, malformed
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            malformed += 1
    return rows, malformed


def _is_number(value):
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool)


# ---------------------------------------------------------------
# Row normalization: three ledgers, one shape
# ---------------------------------------------------------------

def normalize_rows(pipeline_rows=(), engine_rows=(), spice_rows=()):
    """Flatten the three Learn sources into verified grade rows.

    Returns ``(rows, excluded)``. Each normalized row carries
    citizen, label, grade, outcome, failure_code, source, and
    the raw row (the lesson press eats raw pipeline rows).
    Only verified material survives: pipeline rows must be
    lesson-eligible, engine rows judge-graded, spice rows are
    arena results / completed quests (both settled on verified
    pipeline tickets). Everything else is counted in
    ``excluded`` — NO BAD HABITS starts at the door.
    """
    rows = []
    excluded = 0

    for raw in pipeline_rows:
        if not isinstance(raw, dict) \
                or raw.get("lesson_eligible") is not True \
                or not raw.get("worker") \
                or not _is_number(raw.get("grade")) \
                or raw.get("outcome") not in ("completed", "failed"):
            excluded += 1
            continue
        rows.append({
            "citizen": raw["worker"],
            "label": raw.get("label") or "unknown",
            "subject": raw.get("subject"),
            "role": None,
            "grade": float(raw["grade"]),
            "outcome": raw["outcome"],
            "failure_code": raw.get("failure_code"),
            "source": "pipeline",
            "ticket_id": raw.get("ticket_id"),
            "raw": raw,
        })

    for raw in engine_rows:
        if not isinstance(raw, dict) \
                or not raw.get("verified") \
                or raw.get("lesson_eligible") is not True \
                or not _is_number(raw.get("grade")) \
                or raw.get("outcome") not in ("completed", "failed"):
            excluded += 1
            continue
        roles = raw.get("roles") or {}
        seated = [(role, name) for role, name in roles.items()
                  if name]
        if not seated:
            excluded += 1
            continue
        # One normalized row per seat: the judge's grade is the
        # run's grade, credited to each role that sat in it.
        for role, name in seated:
            rows.append({
                "citizen": name,
                "label": raw.get("label") or "engine",
                "subject": raw.get("subject"),
                "role": role,
                "grade": float(raw["grade"]),
                "outcome": raw["outcome"],
                "failure_code": raw.get("failure_code"),
                "source": "engine",
                "ticket_id": raw.get("ticket_id"),
                "raw": raw,
            })

    for raw in spice_rows:
        if not isinstance(raw, dict):
            excluded += 1
            continue
        if raw.get("kind") == "arena_result":
            for side in ("a", "b"):
                citizen = raw.get(f"citizen_{side}")
                grade = raw.get(f"grade_{side}")
                if not citizen or not _is_number(grade):
                    excluded += 1
                    continue
                rows.append({
                    "citizen": citizen,
                    "label": "arena",
                    "subject": raw.get("subject"),
                    "role": None,
                    "grade": float(grade),
                    "outcome": "completed"
                               if raw.get("winner") == citizen
                               else "failed",
                    "failure_code": None
                                    if raw.get("winner") == citizen
                                    else "verify_failed",
                    "source": "spice",
                    "ticket_id": raw.get("match_id"),
                    "raw": raw,
                })
        elif raw.get("kind") == "quest_completed" \
                and raw.get("citizen") \
                and _is_number(raw.get("grade")):
            rows.append({
                "citizen": raw["citizen"],
                "label": "quest",
                "subject": None,
                "role": None,
                "grade": float(raw["grade"]),
                "outcome": "completed",
                "failure_code": None,
                "source": "spice",
                "ticket_id": raw.get("ticket_id"),
                "raw": raw,
            })
        else:
            # Posted quests, events, demos: happenings, not
            # grades. Counted, never aggregated.
            excluded += 1

    return rows, excluded


def _summarize(rows):
    grades = [row["grade"] for row in rows]
    wins = sum(1 for row in rows if row["outcome"] == "completed")
    failure_codes = {}
    for row in rows:
        code = row.get("failure_code")
        if code and row["outcome"] == "failed":
            failure_codes[code] = failure_codes.get(code, 0) + 1
    return {
        "samples": len(rows),
        "wins": wins,
        "losses": len(rows) - wins,
        "pass_rate": round(wins / len(rows), 4) if rows else None,
        "avg_grade": round(sum(grades) / len(grades), 4)
                     if grades else None,
        "failure_codes": failure_codes,
    }


def aggregate(rows):
    """Per-citizen, per-role, per-label, per-skill grade books.

    A *skill* is one citizen at one label (subject carried
    when the rows name one) — that is the unit the loop can
    cast targeted exams for and press lessons against.
    """
    by_citizen = {}
    by_role = {}
    by_label = {}
    by_skill = {}
    for row in rows:
        by_citizen.setdefault(row["citizen"], []).append(row)
        by_label.setdefault(row["label"], []).append(row)
        if row.get("role"):
            by_role.setdefault(row["role"], []).append(row)
        key = (row["citizen"], row["label"])
        by_skill.setdefault(key, []).append(row)

    skills = []
    for (citizen, label), skill_rows in sorted(by_skill.items()):
        subjects = [row["subject"] for row in skill_rows
                    if row.get("subject")]
        skill = {
            "citizen": citizen,
            "label": label,
            "subject": subjects[0] if subjects else None,
            "roles": sorted({row["role"] for row in skill_rows
                             if row.get("role")}),
            "sources": sorted({row["source"]
                               for row in skill_rows}),
        }
        skill.update(_summarize(skill_rows))
        skills.append(skill)

    return {
        "ok": True,
        "verified_rows": len(rows),
        "by_citizen": {name: _summarize(group)
                       for name, group in sorted(by_citizen.items())},
        "by_role": {name: _summarize(group)
                    for name, group in sorted(by_role.items())},
        "by_label": {name: _summarize(group)
                     for name, group in sorted(by_label.items())},
        "skills": skills,
    }


def find_weakness(books, min_samples=DEFAULT_MIN_SAMPLES,
                  threshold=DEFAULT_WEAKNESS_THRESHOLD):
    """The weakest skill worth acting on, or None (healthy).

    Worth acting on means: at least ``min_samples`` verified
    grades AND average grade below ``threshold``. Weakest is
    lowest average; ties break toward more samples (more
    evidence first). Skills below the sample floor are
    reported as ``watching`` — seen, not acted on.
    """
    candidates = []
    watching = []
    for skill in books["skills"]:
        if skill["samples"] < min_samples:
            if skill["avg_grade"] is not None \
                    and skill["avg_grade"] < threshold:
                watching.append(skill)
            continue
        if skill["avg_grade"] is not None \
                and skill["avg_grade"] < threshold:
            candidates.append(skill)
    candidates.sort(key=lambda skill: (skill["avg_grade"],
                                       -skill["samples"],
                                       skill["citizen"],
                                       skill["label"]))
    return {
        "ok": True,
        "weakness": candidates[0] if candidates else None,
        "candidates": candidates,
        "watching": watching,
        "min_samples": min_samples,
        "threshold": threshold,
    }


# ---------------------------------------------------------------
# The loop conductor
# ---------------------------------------------------------------

class ImprovementLoop:
    """One improvement cycle, conducted end to end.

    Wiring: a Stage 1 ``pipeline``, a Stage 2 ``factory``
    (foundry + press + inspector), and a Stage 3 ``spice``
    layer (morale keeper, quest board, news press). Citizens
    register solvers/teachers by name. Every priced action
    rides a pipeline ticket; the cycle budget is checked
    before each one.
    """

    def __init__(self, pipeline, factory=None, spice=None,
                 ledger_path=None):
        self.pipeline = pipeline
        self.factory = factory or factory_module.Factory()
        self.spice = spice or spice_module.SpiceLayer()
        self.ledger_path = Path(ledger_path or LOOP_LEDGER_PATH)
        self.solvers = {}
        self.teachers = {}
        self.repair_hook = None

    # ------------------------------------------------ registry

    def register_solver(self, citizen, solver):
        """Register the callable that sits exams for a citizen."""
        if not callable(solver):
            return _refusal("bad_cycle_request",
                            "a solver must be callable")
        self.solvers[citizen] = solver
        return {"ok": True, "citizen": citizen,
                "registered": "solver"}

    def register_teacher(self, citizen, teacher):
        """Register how pressed lessons reach a citizen.

        ``teacher(lessons)`` delivers the lesson records to
        the citizen's next training. Without a teacher the
        lessons still press and route via quest difficulty;
        delivery is recorded as pending, never faked.
        """
        if not callable(teacher):
            return _refusal("bad_cycle_request",
                            "a teacher must be callable")
        self.teachers[citizen] = teacher
        return {"ok": True, "citizen": citizen,
                "registered": "teacher"}

    def register_repair_hook(self, hook):
        """Register the repair-bay callback for regressions."""
        if not callable(hook):
            return _refusal("bad_cycle_request",
                            "a repair hook must be callable")
        self.repair_hook = hook
        return {"ok": True, "registered": "repair_hook"}

    # ------------------------------------------------ reading

    def read_books(self, pipeline_rows=(), engine_rows=(),
                   spice_rows=()):
        rows, excluded = normalize_rows(
            pipeline_rows, engine_rows, spice_rows)
        books = aggregate(rows)
        books["excluded_rows"] = excluded
        books["rows"] = rows
        return books

    def read_books_from_files(self, learn_ledger_path,
                              engine_ledger_path=None,
                              spice_ledger_path=None):
        pipeline_rows, bad_a = _read_jsonl(learn_ledger_path)
        engine_rows, bad_b = _read_jsonl(engine_ledger_path) \
            if engine_ledger_path else ([], 0)
        spice_rows, bad_c = _read_jsonl(spice_ledger_path) \
            if spice_ledger_path else ([], 0)
        books = self.read_books(pipeline_rows, engine_rows,
                                spice_rows)
        books["malformed_lines"] = {
            "pipeline": bad_a, "engine": bad_b, "spice": bad_c}
        books["raw"] = {
            "pipeline_rows": pipeline_rows,
            "engine_rows": engine_rows,
            "spice_rows": spice_rows,
        }
        return books

    # ------------------------------------------------ budget

    def _afford(self, spent, price, fuel_cost, sparks_budget,
                fuel_budget):
        """May the next action proceed under the cycle budget?"""
        if spent["sparks"] + price > sparks_budget:
            return _refusal(
                "budget_exceeded",
                f"cycle Sparks budget spent "
                f"({spent['sparks']}+{price} > {sparks_budget}); "
                "stopping rather than overspending")
        if spent["fuel"] + fuel_cost > fuel_budget:
            return _refusal(
                "budget_exceeded",
                f"cycle fuel budget spent "
                f"({spent['fuel']}+{fuel_cost} > {fuel_budget}); "
                "stopping rather than overspending")
        return {"ok": True}

    # ------------------------------------------------ exams

    def _run_exams(self, citizen, solver, subject, count, payer,
                   exam_price, spent, sparks_budget, fuel_budget):
        """Cast and run targeted exams down the pipeline.

        Returns (exam_records, learn_rows, stop_refusal).
        Each exam is a priced pipeline ticket (foundry-graded);
        the budget is checked before every cast.
        """
        records = []
        learn_rows = []
        for _ in range(count):
            afford = self._afford(spent, exam_price,
                                  FUEL_COSTS["exam"],
                                  sparks_budget, fuel_budget)
            if not afford["ok"]:
                return records, learn_rows, afford
            result = self.factory.foundry.run_exam(
                self.pipeline, payer, solver, subject=subject,
                price=exam_price, worker=citizen)
            spent["sparks"] += exam_price
            spent["fuel"] += FUEL_COSTS["exam"]
            learn = result.get("learn") or {}
            if learn:
                learn_rows.append(learn)
            records.append({
                "task_id": (result.get("task") or {}).get("task_id"),
                "subject": (result.get("task") or {}).get("subject"),
                "ticket_id": result.get("ticket_id"),
                "grade": result.get("grade"),
                "passed": bool(result.get("ok")),
                "status": result.get("status"),
            })
        return records, learn_rows, None

    @staticmethod
    def _avg_grade(records):
        grades = [record["grade"] for record in records
                  if _is_number(record.get("grade"))]
        return round(sum(grades) / len(grades), 4) if grades else None

    # ------------------------------------------------ cycle

    def run_cycle(self, pipeline_rows=(), engine_rows=(),
                  spice_rows=(), payer="hub",
                  min_samples=DEFAULT_MIN_SAMPLES,
                  threshold=DEFAULT_WEAKNESS_THRESHOLD,
                  diagnostic_exams=DEFAULT_DIAGNOSTIC_EXAMS,
                  reexam_exams=DEFAULT_REEXAM_EXAMS,
                  sparks_budget=DEFAULT_SPARKS_BUDGET,
                  fuel_budget=DEFAULT_FUEL_BUDGET,
                  exam_price=DEFAULT_EXAM_PRICE,
                  press_price=DEFAULT_PRESS_PRICE,
                  quest_price=DEFAULT_QUEST_PRICE,
                  date_label=None):
        """Run one full improvement cycle.

        Healthy city -> reports healthy, spends nothing.
        Weakness found -> diagnostic exams, lesson press,
        teaching/routing, re-exam, honest delta, Gazette,
        loop-ledger record. Budget stops and regressions are
        named outcomes, never silent.
        """
        for name, value in (("min_samples", min_samples),
                            ("diagnostic_exams", diagnostic_exams),
                            ("reexam_exams", reexam_exams),
                            ("sparks_budget", sparks_budget),
                            ("fuel_budget", fuel_budget),
                            ("exam_price", exam_price),
                            ("press_price", press_price),
                            ("quest_price", quest_price)):
            if not isinstance(value, int) \
                    or isinstance(value, bool) or value < 0:
                return _refusal(
                    "bad_cycle_request",
                    f"{name} is a non-negative whole number")
        if min_samples < 1:
            return _refusal(
                "bad_cycle_request",
                "min_samples is at least 1; the loop never acts "
                "on no evidence")

        cycle_id = "loop-" + uuid.uuid4().hex[:12]
        spent = {"sparks": 0, "fuel": 0}
        books = self.read_books(pipeline_rows, engine_rows,
                                spice_rows)
        found = find_weakness(books, min_samples=min_samples,
                              threshold=threshold)
        weakness = found["weakness"]

        cycle = {
            "cycle_id": cycle_id,
            "at": _now(),
            "payer": payer,
            "verified_rows": books["verified_rows"],
            "excluded_rows": books["excluded_rows"],
            "min_samples": min_samples,
            "threshold": threshold,
            "watching": found["watching"],
            "weakness": weakness,
            "diagnostic": None,
            "lessons": [],
            "lessons_rejected": [],
            "teaching": None,
            "routing": None,
            "reexam": None,
            "before_grade": None,
            "after_grade": None,
            "delta": None,
            "verdict": "unmeasured",
            "repair_bay": None,
            "spent": spent,
            "budget": {"sparks": sparks_budget,
                       "fuel": fuel_budget},
        }

        if weakness is None:
            cycle["status"] = "healthy"
            return self._finish(cycle, books, pipeline_rows,
                                spice_rows, date_label)

        citizen = weakness["citizen"]
        cycle["before_grade"] = weakness["avg_grade"]
        solver = self.solvers.get(citizen)
        if solver is None:
            cycle["status"] = "no_solver_registered"
            cycle["repair_bay"] = {
                "citizen": citizen,
                "reason": "weakness found but no solver "
                          "registered to sit targeted exams; "
                          "register one before the next cycle",
            }
            return self._finish(cycle, books, pipeline_rows,
                                spice_rows, date_label)

        subject = weakness.get("subject")
        if subject not in self.factory.foundry.subjects():
            subject = weakness["label"] \
                if weakness["label"] in \
                self.factory.foundry.subjects() else None

        # 1. Diagnostic exams: fresh targeted measurement.
        diagnostic, diagnostic_learn, stop = self._run_exams(
            citizen, solver, subject, diagnostic_exams, payer,
            exam_price, spent, sparks_budget, fuel_budget)
        cycle["diagnostic"] = {
            "exams": diagnostic,
            "avg_grade": self._avg_grade(diagnostic),
        }
        if stop is not None:
            cycle["status"] = "budget_exceeded"
            cycle["stop_reason"] = stop["error"]
            return self._finish(cycle, books, pipeline_rows,
                                spice_rows, date_label)

        # 2. Press verified failures into lessons. Food: this
        # cycle's diagnostic failures plus the skill's recorded
        # verified failures. The press + inspector gate every
        # lesson; the ticket settles the press price.
        historical_failures = [
            row["raw"] for row in books["rows"]
            if row["citizen"] == citizen
            and row["label"] == weakness["label"]
            and row["source"] == "pipeline"
            and row["outcome"] == "failed"
        ]
        press_food = historical_failures + [
            row for row in diagnostic_learn
            if row.get("outcome") == "failed"]
        afford = self._afford(spent, press_price,
                              FUEL_COSTS["lesson_press"],
                              sparks_budget, fuel_budget)
        if not afford["ok"]:
            cycle["status"] = "budget_exceeded"
            cycle["stop_reason"] = afford["error"]
            return self._finish(cycle, books, pipeline_rows,
                                spice_rows, date_label)
        pressed = {}

        def press_worker(cargo):
            result = self.factory.press.press_rows(
                cargo.get("rows", []))
            pressed.update(result)
            return result["lessons"]

        self.pipeline.register_worker("lesson-press", press_worker)
        self.pipeline.register_verifier(
            "lesson-press", self.factory.inspector.verifier)
        press_ticket = self.pipeline.run(
            payer, "lesson-press", {"rows": press_food},
            price=press_price, worker="factory")
        spent["sparks"] += press_price
        spent["fuel"] += FUEL_COSTS["lesson_press"]
        cycle["lessons"] = pressed.get("lessons", [])
        cycle["lessons_rejected"] = pressed.get("rejected", [])
        cycle["press_ticket_id"] = press_ticket.get("ticket_id")

        # 3. Teach: deliver lessons to the citizen, if a
        # teacher is registered. Pending is recorded honestly.
        teacher = self.teachers.get(citizen)
        if teacher is not None and cycle["lessons"]:
            afford = self._afford(spent, 0, FUEL_COSTS["teach"],
                                  sparks_budget, fuel_budget)
            if not afford["ok"]:
                cycle["status"] = "budget_exceeded"
                cycle["stop_reason"] = afford["error"]
                return self._finish(cycle, books, pipeline_rows,
                                    spice_rows, date_label)
            try:
                teacher(cycle["lessons"])
                cycle["teaching"] = {
                    "delivered": True,
                    "lessons": len(cycle["lessons"]),
                }
            except Exception as error:  # teacher error is data
                cycle["teaching"] = {
                    "delivered": False,
                    "error": f"{type(error).__name__}: {error}",
                }
            spent["fuel"] += FUEL_COSTS["teach"]
        else:
            cycle["teaching"] = {
                "delivered": False,
                "lessons": len(cycle["lessons"]),
                "reason": "no teacher registered"
                          if teacher is None
                          else "no lessons pressed",
            }

        # 4. Re-examine: same instrument, fresh casts.
        reexam, reexam_learn, stop = self._run_exams(
            citizen, solver, subject, reexam_exams, payer,
            exam_price, spent, sparks_budget, fuel_budget)
        cycle["reexam"] = {
            "exams": reexam,
            "avg_grade": self._avg_grade(reexam),
        }
        if stop is not None:
            cycle["status"] = "budget_exceeded"
            cycle["stop_reason"] = stop["error"]
            return self._finish(cycle, books, pipeline_rows,
                                spice_rows, date_label)

        # 5. Honest delta: diagnostic avg -> re-exam avg.
        before = cycle["diagnostic"]["avg_grade"]
        after = cycle["reexam"]["avg_grade"]
        cycle["before_grade"] = before
        cycle["after_grade"] = after
        if before is None or after is None:
            cycle["verdict"] = "unmeasured"
            cycle["status"] = "flat"
        else:
            cycle["delta"] = round(after - before, 4)
            if cycle["delta"] > 0:
                cycle["verdict"] = "improved"
                cycle["status"] = "improved"
            elif cycle["delta"] < 0:
                cycle["verdict"] = "worse"
                cycle["status"] = "worse_flagged_repair"
                cycle["repair_bay"] = {
                    "citizen": citizen,
                    "label": weakness["label"],
                    "before_grade": before,
                    "after_grade": after,
                    "delta": cycle["delta"],
                    "reason": "re-exam grade fell after "
                              "lessons; flagged for the repair "
                              "bay, loop does not silently "
                              "continue past a regression",
                }
                if self.repair_hook is not None:
                    self.repair_hook(cycle["repair_bay"])
            else:
                cycle["verdict"] = "flat"
                cycle["status"] = "flat"

        # 6. Route: morale difficulty for the citizen's next
        # work, and a targeted quest on the board at that
        # difficulty. The quest price is reserved against the
        # cycle budget; escrow moves when a citizen claims it.
        all_learn = list(pipeline_rows) + diagnostic_learn \
            + reexam_learn
        suggestion = self.spice.morale.suggest(all_learn, citizen)
        routing = {
            "suggested_difficulty":
                suggestion["suggested_difficulty"],
            "morale_note": suggestion["note"],
            "standing": suggestion["standing"],
            "quest": None,
        }
        afford = self._afford(spent, quest_price,
                              FUEL_COSTS["quest"],
                              sparks_budget, fuel_budget)
        if afford["ok"] and quest_price >= 1:
            posted = self.spice.quests.post_quest(
                payer,
                f"Improvement quest: {weakness['label']} "
                f"({cycle_id})",
                f"Targeted practice for {citizen} on "
                f"{weakness['label']}"
                + (f" ({subject})" if subject else "")
                + f". Cycle verdict: {cycle['verdict']}.",
                quest_price,
                difficulty=suggestion["suggested_difficulty"])
            if posted["ok"]:
                routing["quest"] = posted["quest"]
                spent["sparks"] += quest_price
                spent["fuel"] += FUEL_COSTS["quest"]
            else:
                routing["quest_error"] = posted.get("error")
        elif not afford["ok"]:
            routing["quest_error"] = afford["error"]
        cycle["routing"] = routing

        return self._finish(cycle, books, pipeline_rows,
                            spice_rows, date_label)

    # ------------------------------------------------ finish

    def _finish(self, cycle, books, pipeline_rows, spice_rows,
                date_label):
        """Publish to the Gazette and record the cycle."""
        gazette = self.spice.news.issue(
            learn_rows=pipeline_rows,
            lessons=cycle["lessons"],
            spice_rows=spice_rows,
            date_label=date_label)
        cycle["gazette"] = gazette["text"] + "\n\n" \
            + self.cycle_text(cycle)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        record = {key: value for key, value in cycle.items()
                  if key != "gazette"}
        with self.ledger_path.open("a") as handle:
            handle.write(json.dumps(record, sort_keys=True,
                                    default=str) + "\n")
        cycle["books"] = {
            "by_citizen": books["by_citizen"],
            "by_role": books["by_role"],
            "by_label": books["by_label"],
            "skills": books["skills"],
        }
        return {"ok": cycle["status"] != "budget_exceeded",
                "cycle": cycle}

    def cycle_text(self, cycle):
        """The cycle as pretty plain text (Gazette section)."""
        lines = [
            "-- Improvement loop --",
            f"  Cycle {cycle['cycle_id']}: {cycle['status']}",
            f"  Verified rows read: {cycle['verified_rows']} "
            f"({cycle['excluded_rows']} excluded unverified)",
        ]
        weakness = cycle.get("weakness")
        if weakness is None:
            lines.append(
                "  No skill below threshold with enough "
                "samples. The city is healthy; nothing spent.")
            for skill in cycle.get("watching", []):
                lines.append(
                    f"  Watching {skill['citizen']} at "
                    f"{skill['label']}: avg "
                    f"{skill['avg_grade']} over "
                    f"{skill['samples']} sample(s), below the "
                    "sample floor — seen, not acted on.")
            return "\n".join(lines)
        lines.append(
            f"  Weakest skill: {weakness['citizen']} at "
            f"{weakness['label']} (avg {weakness['avg_grade']} "
            f"over {weakness['samples']} verified samples)")
        if cycle.get("diagnostic"):
            lines.append(
                f"  Diagnostic exams avg: "
                f"{cycle['diagnostic']['avg_grade']}")
        lines.append(
            f"  Lessons pressed: {len(cycle['lessons'])} "
            f"({len(cycle['lessons_rejected'])} rejected by "
            "the gate)")
        if cycle.get("reexam"):
            lines.append(
                f"  Re-exam avg: {cycle['reexam']['avg_grade']}")
        lines.append(
            f"  Before {cycle.get('before_grade')} -> after "
            f"{cycle.get('after_grade')} "
            f"(delta {cycle.get('delta')}, "
            f"verdict {cycle['verdict']})")
        if cycle.get("repair_bay"):
            lines.append(
                f"  REPAIR BAY FLAG: "
                f"{cycle['repair_bay']['citizen']} — "
                f"{cycle['repair_bay']['reason']}")
        lines.append(
            f"  Spent: {cycle['spent']['sparks']} Sparks, "
            f"{cycle['spent']['fuel']} fuel "
            f"(budget {cycle['budget']['sparks']} Sparks, "
            f"{cycle['budget']['fuel']} fuel)")
        return "\n".join(lines)

    def register_on_pipeline(self, pipeline=None):
        """Wire the loop as the ``improvement-cycle`` label.

        Cargo carries the Learn rows to read plus the payer;
        inner exam/press prices ride cargo (the CLI wire sets
        them 0 so a proof cycle moves no Sparks). The verifier
        re-checks the cycle's own books: known status, verified
        row count recomputed from cargo, spent within budget.
        Solvers/teachers are registered on the loop itself —
        equipment stand-ins until trained citizens sit exams.
        """
        pipe = pipeline or self.pipeline

        def worker(cargo):
            return self.run_cycle(
                pipeline_rows=cargo.get("pipeline_rows", []),
                engine_rows=cargo.get("engine_rows", []),
                spice_rows=cargo.get("spice_rows", []),
                payer=cargo.get("payer", "hub"),
                exam_price=cargo.get("exam_price", 0),
                press_price=cargo.get("press_price", 0),
                quest_price=cargo.get("quest_price", 0),
                sparks_budget=cargo.get(
                    "sparks_budget", DEFAULT_SPARKS_BUDGET),
                date_label=cargo.get("date_label"))

        def verifier(result, cargo):
            if not isinstance(result, dict):
                return (False, 0.0, "verify_failed")
            cycle = result.get("cycle") or {}
            if cycle.get("status") not in CYCLE_STATUSES:
                return (False, 0.0, "verify_failed")
            rows, _excluded = normalize_rows(
                cargo.get("pipeline_rows", []),
                cargo.get("engine_rows", []),
                cargo.get("spice_rows", []))
            passed = (
                cycle.get("verified_rows") == len(rows)
                and (cycle.get("spent") or {}).get("sparks", 999)
                <= (cycle.get("budget") or {}).get("sparks", 0))
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        pipe.register_worker("improvement-cycle", worker)
        pipe.register_verifier("improvement-cycle", verifier)
        return {"ok": True, "labels": ["improvement-cycle"]}

    def ledger_rows(self):
        rows, _malformed = _read_jsonl(self.ledger_path)
        return rows
