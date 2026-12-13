"""Phantom City Factory floor — Stage 2 of the hub big upgrade.

Kaream's ruling (2026-12-11): the Factory runs 20 jobs in three
categories, as equipment, never as a citizen. Stage 2 opens the
first three Category 1 jobs on the Stage 1 ticket pipeline:

  1. Exam foundry — fresh graded executable tasks on demand.
     Tasks are parameterized templates with randomized values,
     so there is no fixed set to memorize. The expected answer
     stays in the foundry's own registry; it never rides in
     the ticket cargo where the examinee could read it.
  2. Lesson press — turns verified failures from the pipeline
     Learn ledger into lesson records. Only rows the pipeline
     marked ``lesson_eligible`` (verification actually ran) may
     become lessons. That is the NO BAD HABITS gate, enforced
     here a second time, not trusted blindly.
  3. Quality inspector — the gate in front of training. It
     inspects lessons and exam tasks before either can train
     or test anyone, rejecting unverified, malformed,
     duplicate, or answer-leaking items with named reasons.

Everything here is equipment: it issues, grades, presses, and
inspects off tickets and ledger rows. It never speaks to
Kaream, never mints Sparks (the pipeline settles those), and
never invents a grade — a task is graded against the answer
the foundry computed when it cast the task.
"""

import hashlib
import json
import random
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LESSON_LEDGER_PATH = HERE / "factory_lessons.jsonl"

# Named rejection reasons. Closed list, like the pipeline's
# failure codes: the lesson press and the inspector report
# these exact strings, so a new reason is a deliberate addition.
REJECTION_REASONS = (
    "unverified",
    "lesson_ineligible",
    "not_a_verified_failure",
    "malformed",
    "duplicate",
    "answer_leak",
    "unknown_task",
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _fingerprint(*parts):
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _refusal(status, error, **extra):
    result = {"ok": False, "status": status, "error": error}
    result.update(extra)
    return result


# ---------------------------------------------------------------
# 1. Exam foundry
# ---------------------------------------------------------------

class ExamFoundry:
    """Casts fresh graded tasks from parameterized templates.

    Each template draws randomized values, so two casts of the
    same template are different tasks with different answers.
    The foundry remembers every fingerprint it has cast and
    re-draws rather than issuing a repeat — a citizen cannot
    memorize the exam bank because there isn't one.

    The public task dict carries the prompt and how to answer.
    The expected answer lives only in ``self._answers`` and is
    used by :meth:`grade`; it is never placed in ticket cargo.
    """

    def __init__(self, seed=None):
        self._rng = random.Random(seed)
        self._cast_fingerprints = set()
        self._answers = {}
        self._templates = {
            "arithmetic": self._cast_arithmetic,
            "sequence": self._cast_sequence,
            "sorting": self._cast_sorting,
            "word_length": self._cast_word_length,
            "even_sum": self._cast_even_sum,
        }

    # -- templates: each returns (prompt, expected_answer) ----

    def _cast_arithmetic(self):
        a = self._rng.randint(11, 989)
        b = self._rng.randint(11, 989)
        op = self._rng.choice(["+", "-", "*"])
        if op == "+":
            answer = a + b
        elif op == "-":
            answer = a - b
        else:
            a = self._rng.randint(12, 99)
            b = self._rng.randint(12, 99)
            answer = a * b
        prompt = f"What is {a} {op} {b}? Answer with one integer."
        return prompt, answer

    def _cast_sequence(self):
        start = self._rng.randint(2, 60)
        step = self._rng.randint(3, 17)
        terms = [start + step * i for i in range(5)]
        shown = ", ".join(str(term) for term in terms)
        prompt = (f"The sequence {shown}, ... continues by the same "
                  "step each time. What is the next term? "
                  "Answer with one integer.")
        return prompt, terms[-1] + step

    def _cast_sorting(self):
        values = self._rng.sample(range(10, 1000), 6)
        shown = ", ".join(str(value) for value in values)
        prompt = (f"Sort these numbers from smallest to largest: "
                  f"{shown}. Answer with a list of integers.")
        return prompt, sorted(values)

    def _cast_word_length(self):
        words = ["phantom", "keeper", "factory", "pipeline",
                 "electrician", "gingerbread", "orientation",
                 "checkpoint", "catalogue", "librarian"]
        word = self._rng.choice(words)
        repeats = self._rng.randint(2, 5)
        shown = (word * repeats)
        prompt = (f"How many letters are in the string '{shown}'? "
                  "Answer with one integer.")
        return prompt, len(shown)

    def _cast_even_sum(self):
        values = [self._rng.randint(1, 200) for _ in range(8)]
        shown = ", ".join(str(value) for value in values)
        prompt = (f"Add up only the even numbers in this list: "
                  f"{shown}. Answer with one integer.")
        return prompt, sum(v for v in values if v % 2 == 0)

    # -- casting and grading -----------------------------------

    def subjects(self):
        """The template names this foundry can cast."""
        return sorted(self._templates)

    def cast(self, subject=None):
        """Cast one fresh task. Returns the public task dict.

        The dict is safe to put on a ticket: prompt, subject,
        and answer shape, but never the expected answer.
        """
        if subject is None:
            subject = self._rng.choice(self.subjects())
        caster = self._templates.get(subject)
        if caster is None:
            return _refusal(
                "unknown_subject",
                f"the foundry has no template named {subject!r}; "
                f"it casts {', '.join(self.subjects())}")

        for _attempt in range(100):
            prompt, answer = caster()
            fingerprint = _fingerprint(subject, prompt)
            if fingerprint not in self._cast_fingerprints:
                break
        else:
            return _refusal(
                "foundry_exhausted",
                f"could not cast a fresh {subject} task in 100 draws")

        self._cast_fingerprints.add(fingerprint)
        task_id = "exam-" + uuid.uuid4().hex[:12]
        self._answers[task_id] = answer
        return {
            "ok": True,
            "task_id": task_id,
            "subject": subject,
            "prompt": prompt,
            "fingerprint": fingerprint,
            "cast_at": _now(),
        }

    def grade(self, task_id, answer):
        """Grade one answer against the answer cast with the task."""
        if task_id not in self._answers:
            return _refusal(
                "unknown_task",
                f"the foundry never cast task {task_id}; "
                "it cannot grade what it did not cast",
                task_id=task_id)
        expected = self._answers[task_id]
        passed = answer == expected
        return {
            "ok": True,
            "task_id": task_id,
            "passed": passed,
            "grade": 1.0 if passed else 0.0,
        }

    # -- pipeline wiring ----------------------------------------

    def verifier(self, result, cargo):
        """Pipeline verifier for the ``exam`` label.

        The worker's result is the examinee's answer; the cargo
        names the task. Returns the pipeline's verdict tuple.
        """
        task_id = cargo.get("task_id") if isinstance(cargo, dict) else None
        graded = self.grade(task_id, result)
        if not graded["ok"]:
            return (False, 0.0, "verify_failed")
        return (graded["passed"], graded["grade"],
                None if graded["passed"] else "verify_failed")

    def run_exam(self, pipeline, requester, solver, subject=None,
                 price=0, worker="examinee"):
        """Cast a task and run it down the pipeline as a ticket.

        ``solver`` is the examinee callable: it receives the
        cargo (task_id + prompt, never the answer) and returns
        an answer. The foundry's grader verifies; the pipeline
        settles Sparks and writes the Learn row.
        """
        task = self.cast(subject)
        if not task["ok"]:
            return task
        pipeline.register_worker("exam", solver)
        pipeline.register_verifier("exam", self.verifier)
        cargo = {
            "task_id": task["task_id"],
            "subject": task["subject"],
            "prompt": task["prompt"],
        }
        result = pipeline.run(requester, "exam", cargo,
                              price=price, worker=worker)
        result["task"] = task
        return result


# ---------------------------------------------------------------
# 3. Quality inspector (defined before the press that uses it)
# ---------------------------------------------------------------

class QualityInspector:
    """The NO BAD HABITS gate in front of training material.

    Inspects a lesson record or an exam task and returns a
    verdict dict: ``approved`` plus a list of named rejection
    reasons (empty when approved). An item with any reason is
    refused — there is no partial pass through this gate.
    """

    def inspect_lesson(self, lesson, known_fingerprints=()):
        reasons = []

        if not isinstance(lesson, dict):
            return {"ok": True, "approved": False,
                    "reasons": ["malformed"]}

        if lesson.get("verified") is not True \
                or lesson.get("lesson_eligible") is not True:
            reasons.append("unverified")

        prompt = lesson.get("prompt")
        target = lesson.get("target")
        if not isinstance(prompt, str) or not prompt.strip() \
                or not isinstance(target, str) or not target.strip() \
                or not lesson.get("source_ticket_id") \
                or not lesson.get("label"):
            reasons.append("malformed")

        fingerprint = lesson.get("fingerprint")
        if fingerprint and fingerprint in set(known_fingerprints):
            reasons.append("duplicate")

        # Answer leak: the thing to be learned must not already
        # be sitting inside the prompt the citizen reads. Short
        # targets are exempt — a two-letter target appears in
        # ordinary words by accident, not by leaking.
        if isinstance(prompt, str) and isinstance(target, str) \
                and len(target.strip()) >= 4 \
                and target.strip().lower() in prompt.lower():
            reasons.append("answer_leak")

        return {"ok": True, "approved": not reasons,
                "reasons": reasons}

    def inspect_task(self, task, known_fingerprints=()):
        """Inspect a public exam task before it tests anyone."""
        reasons = []

        if not isinstance(task, dict):
            return {"ok": True, "approved": False,
                    "reasons": ["malformed"]}

        prompt = task.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() \
                or not task.get("task_id") \
                or not task.get("subject"):
            reasons.append("malformed")

        # A public task carrying its own answer is a leak, full
        # stop — the answer belongs in the foundry registry.
        if "answer" in task or "expected" in task \
                or "expected_answer" in task:
            reasons.append("answer_leak")

        fingerprint = task.get("fingerprint")
        if fingerprint and fingerprint in set(known_fingerprints):
            reasons.append("duplicate")

        return {"ok": True, "approved": not reasons,
                "reasons": reasons}

    def verifier(self, result, cargo):
        """Pipeline verifier: approve only inspector-clean lessons.

        For lesson-producing jobs whose result is a lesson
        record (or a list of them). Any rejected lesson fails
        verification, so bad material is never paid for and
        never reaches training.
        """
        lessons = result if isinstance(result, list) else [result]
        seen = set()
        for lesson in lessons:
            verdict = self.inspect_lesson(lesson, seen)
            if not verdict["approved"]:
                return (False, 0.0, "verify_failed")
            if isinstance(lesson, dict) and lesson.get("fingerprint"):
                seen.add(lesson["fingerprint"])
        return (True, 1.0, None)


# ---------------------------------------------------------------
# 2. Lesson press
# ---------------------------------------------------------------

# What a verified failure teaches, keyed by the pipeline's
# closed failure-code list. The target is the correct behavior,
# stated plainly; the prompt describes the situation without
# containing the target (the inspector checks that).
FAILURE_LESSONS = {
    "verify_failed": (
        "A {label} job was executed and its result failed "
        "verification with grade {grade}.",
        "Check the result against the job's requirements "
        "before delivering it, and only deliver work that "
        "passes that check."),
    "worker_error": (
        "A {label} job raised an error while executing.",
        "Handle the failing step inside the job so one error "
        "does not sink the whole ticket."),
    "no_worker_registered": (
        "A {label} ticket was dispatched with no worker "
        "registered for its label.",
        "Register a worker for the label before dispatching "
        "tickets of that kind."),
    "no_verifier_registered": (
        "A {label} ticket executed with no verifier registered, "
        "so its work could not be judged or paid.",
        "Register a verifier for the label before executing; "
        "unverified work is never paid."),
    "self_dealing": (
        "A paid {label} ticket was dispatched back to its "
        "own payer.",
        "Dispatch paid work to a worker other than the payer."),
}


class LessonPress:
    """Presses verified failures into lesson records.

    Food is pipeline Learn rows. The gate is hard: a row must
    be ``lesson_eligible`` (verification actually ran) AND a
    verified failure. Ineligible rows, successes, and malformed
    rows are refused with named reasons and counted, never
    silently dropped and never pressed.

    Every pressed lesson passes the QualityInspector before it
    is accepted, and duplicates — by fingerprint, across the
    press's whole ledger — are refused.
    """

    def __init__(self, lesson_ledger_path=None, inspector=None):
        self.lesson_ledger_path = Path(
            lesson_ledger_path or LESSON_LEDGER_PATH)
        self.inspector = inspector or QualityInspector()
        self._known_fingerprints = self._load_fingerprints()

    def _load_fingerprints(self):
        known = set()
        if self.lesson_ledger_path.exists():
            for line in self.lesson_ledger_path.read_text().splitlines():
                try:
                    row = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(row, dict) and row.get("fingerprint"):
                    known.add(row["fingerprint"])
        return known

    def _press_row(self, row):
        """One Learn row -> lesson dict, or a rejection dict."""
        if not isinstance(row, dict):
            return None, "malformed"
        if row.get("lesson_eligible") is not True:
            return None, "lesson_ineligible"
        if row.get("outcome") != "failed" \
                or row.get("failure_code") not in FAILURE_LESSONS:
            return None, "not_a_verified_failure"
        if not row.get("ticket_id") or not row.get("label"):
            return None, "malformed"

        prompt_template, target = FAILURE_LESSONS[row["failure_code"]]
        prompt = prompt_template.format(
            label=row["label"], grade=row.get("grade"))
        fingerprint = _fingerprint(
            row["ticket_id"], row["label"], row["failure_code"])
        lesson = {
            "lesson_id": "lesson-" + uuid.uuid4().hex[:12],
            "source_ticket_id": row["ticket_id"],
            "label": row["label"],
            "failure_code": row["failure_code"],
            "grade": row.get("grade"),
            "prompt": prompt,
            "target": target,
            "verified": True,
            "lesson_eligible": True,
            "fingerprint": fingerprint,
            "pressed_at": _now(),
        }
        verdict = self.inspector.inspect_lesson(
            lesson, self._known_fingerprints)
        if not verdict["approved"]:
            return None, verdict["reasons"][0]
        return lesson, None

    def press_rows(self, rows):
        """Press a list of Learn rows; write accepted lessons."""
        lessons = []
        rejected = []
        for row in rows:
            lesson, reason = self._press_row(row)
            if lesson is None:
                rejected.append({
                    "ticket_id": row.get("ticket_id")
                    if isinstance(row, dict) else None,
                    "reason": reason,
                })
                continue
            self._known_fingerprints.add(lesson["fingerprint"])
            lessons.append(lesson)

        if lessons:
            self.lesson_ledger_path.parent.mkdir(
                parents=True, exist_ok=True)
            with self.lesson_ledger_path.open("a") as handle:
                for lesson in lessons:
                    handle.write(
                        json.dumps(lesson, sort_keys=True) + "\n")

        return {"ok": True, "lessons": lessons,
                "pressed": len(lessons), "rejected": rejected}

    def press_ledger(self, learn_ledger_path):
        """Press every row in a pipeline Learn ledger file."""
        path = Path(learn_ledger_path)
        if not path.exists():
            return _refusal(
                "no_learn_ledger",
                f"no Learn ledger at {path}; nothing to press")
        rows = []
        rejected = []
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                rejected.append({"ticket_id": None,
                                 "reason": "malformed"})
        result = self.press_rows(rows)
        result["rejected"] = rejected + result["rejected"]
        return result


# ---------------------------------------------------------------
# The Factory floor, assembled
# ---------------------------------------------------------------

class Factory:
    """Stage 2 assembled: foundry + press + inspector, one floor.

    ``register_on_pipeline`` wires the floor's labels into a
    Stage 1 pipeline: ``exam`` (foundry-graded) and
    ``lesson-press`` (press worker, inspector verifier — bad
    lessons fail verification and are never paid).
    """

    def __init__(self, seed=None, lesson_ledger_path=None):
        self.foundry = ExamFoundry(seed=seed)
        self.inspector = QualityInspector()
        self.press = LessonPress(
            lesson_ledger_path=lesson_ledger_path,
            inspector=self.inspector)

    def register_on_pipeline(self, pipeline):
        pipeline.register_verifier("exam", self.foundry.verifier)
        pipeline.register_worker(
            "lesson-press",
            lambda cargo: self.press.press_rows(
                cargo.get("rows", []))["lessons"])
        pipeline.register_verifier(
            "lesson-press", self.inspector.verifier)
        return {"ok": True,
                "labels": ["exam", "lesson-press"]}
