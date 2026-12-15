"""Phantom City Engine room — Stage 4 of the hub big upgrade.

Kaream's ruling (2026-12-11): Factory Category 3 is the Engine,
home of the 3-way ML algorithm — multi-staged, best-of-the-best,
sophisticated. Its six jobs:

  15. Proposer — generates the plan/answer.
  16. Critic — attacks it, finds the holes.
  17. Judge — scores what survives, decides.
  18. Stage conductor — runs the multi-stage pipeline.
  19. Self-improvement loop — grades feed back.
  20. Engine room keeper — watches fuel, stops runaway loops.

HONESTY, up front: the three learners themselves are future
trained citizens. They do not exist yet, and this module does
not pretend otherwise. What is built here is the ENGINE ROOM
machinery they will plug into — the same way the Stage 1
pipeline built the road before every worker existed:

  * Proposer, critic, and judge are registered callables, the
    same pattern as pipeline workers/verifiers. Tonight a
    callable may be a plain function; later it is a trained
    citizen behind the same signature. No fake brains, no
    placeholder values claiming intelligence.
  * The conductor runs propose -> critique -> judge, and on a
    judge rejection feeds the critic's flaws back to the
    proposer for a revision round, under a hard round cap.
  * The judge's verdict routes through the Stage 1 pipeline's
    Verify stage when run on the pipeline, so Sparks escrow
    settles on the verdict exactly like any other ticket.
  * Every run writes a Learn-ledger-compatible row. NO BAD
    HABITS: a row is lesson-eligible only when the judge
    actually ran and produced a grade. Budget stops, stalls,
    and role errors before any judgment are recorded for the
    books and flagged ineligible — unverified material never
    trains.
  * The self-improvement loop aggregates grades per role into
    a report card and hands verified failures to the Factory
    lesson press in the shape it already accepts.
  * The engine room keeper enforces the run's fuel budget,
    step budget, and time budget, caps rounds at a hard
    ceiling no caller can raise, and kills a run whose
    proposer stalls on an identical proposal.

Equipment, not citizens: this module never speaks to Kaream,
never mints Sparks, and never invents a grade — the only
grades in its books are grades a registered judge returned.

Role callable signatures:

    proposer(task, feedback)        -> proposal (JSON-shaped)
    critic(task, proposal)          -> {"flaws": [...], ...}
                                     | [flaw, ...]
    judge(task, proposal, critique) -> {"passed": bool,
                                        "grade": float, ...}
                                     | (passed, grade)
                                     | bool

``feedback`` is None on the first round; on revision rounds it
carries the previous proposal, the critic's flaws, and the
judge's grade, so the proposer revises against evidence.
"""

import hashlib
import json
import time
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE_LEDGER_PATH = HERE / "engine_ledger.jsonl"

ROLES = ("proposer", "critic", "judge")

# The keeper's hard ceiling. A caller may ask for fewer rounds,
# never more: a runaway loop is stopped by the room, not by
# trusting the caller to stop asking.
HARD_ROUND_CAP = 10
DEFAULT_MAX_ROUNDS = 3

# Fuel is the Engine's internal budget unit (not Sparks: Sparks
# settle through the pipeline; fuel meters role calls so a run
# cannot burn unbounded compute). Costs are per call.
DEFAULT_FUEL_COSTS = {"proposer": 3, "critic": 2, "judge": 2}
DEFAULT_FUEL_BUDGET = 70
DEFAULT_STEP_BUDGET = 30
DEFAULT_TIME_BUDGET_SECONDS = 120.0

# Engine stop reasons. Closed list, like the pipeline's failure
# codes: the self-improvement loop keys its report off these.
STOP_REASONS = (
    "judge_passed",
    "judge_rejected",
    "round_cap",
    "budget_exceeded",
    "step_budget_exceeded",
    "time_budget_exceeded",
    "identical_proposal_stall",
    "role_error",
    "bad_intake",
    "unknown_role",
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _refusal(status, error, **extra):
    result = {"ok": False, "status": status, "error": error}
    result.update(extra)
    return result


def _fingerprint(value):
    """Stable fingerprint of a JSON-shaped value.

    Used for identical-proposal stall detection: two proposals
    with the same canonical JSON are the same proposal, however
    the proposer dressed them up.
    """
    try:
        raw = json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        raw = repr(value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _read_jsonl(path):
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


# ---------------------------------------------------------------
# 20. Engine room keeper
# ---------------------------------------------------------------

class EngineRoomKeeper:
    """Watches one run's fuel, steps, clock, and stall state.

    The keeper is created per run with that run's budgets and
    consulted before every role call. It answers one question —
    may this call proceed? — and names the stop reason when the
    answer is no. It never grades work and never extends a
    budget mid-run.
    """

    def __init__(self, fuel_budget=DEFAULT_FUEL_BUDGET,
                 step_budget=DEFAULT_STEP_BUDGET,
                 time_budget_seconds=DEFAULT_TIME_BUDGET_SECONDS,
                 fuel_costs=None, clock=None):
        self.fuel_budget = fuel_budget
        self.step_budget = step_budget
        self.time_budget_seconds = time_budget_seconds
        self.fuel_costs = dict(DEFAULT_FUEL_COSTS)
        if fuel_costs:
            self.fuel_costs.update(fuel_costs)
        self._clock = clock or time.monotonic
        self._started = self._clock()
        self.fuel_spent = 0
        self.steps_spent = 0
        self._proposal_fingerprints = []

    def check_call(self, role):
        """May ``role`` be called now? Charges fuel/steps if so."""
        elapsed = self._clock() - self._started
        if elapsed > self.time_budget_seconds:
            return _refusal(
                "time_budget_exceeded",
                f"engine run exceeded its time budget "
                f"({elapsed:.1f}s > {self.time_budget_seconds}s)")
        cost = self.fuel_costs.get(role, 1)
        if self.fuel_spent + cost > self.fuel_budget:
            return _refusal(
                "budget_exceeded",
                f"engine run fuel budget spent "
                f"({self.fuel_spent}+{cost} > {self.fuel_budget})")
        if self.steps_spent + 1 > self.step_budget:
            return _refusal(
                "step_budget_exceeded",
                f"engine run step budget spent "
                f"({self.steps_spent}+1 > {self.step_budget})")
        self.fuel_spent += cost
        self.steps_spent += 1
        return {"ok": True, "role": role, "fuel_spent": self.fuel_spent,
                "steps_spent": self.steps_spent}

    def check_proposal(self, proposal):
        """Stall detection: an identical repeat proposal stops
        the run. Revising means changing something; handing back
        the same proposal after critique is a loop, not a round.
        """
        fingerprint = _fingerprint(proposal)
        if fingerprint in self._proposal_fingerprints:
            return _refusal(
                "identical_proposal_stall",
                "proposer returned an identical proposal after "
                "critique; the loop is stalled, not revising")
        self._proposal_fingerprints.append(fingerprint)
        return {"ok": True, "fingerprint": fingerprint}

    def snapshot(self):
        return {
            "fuel_budget": self.fuel_budget,
            "fuel_spent": self.fuel_spent,
            "step_budget": self.step_budget,
            "steps_spent": self.steps_spent,
            "time_budget_seconds": self.time_budget_seconds,
            "elapsed_seconds": round(self._clock() - self._started, 3),
        }


# ---------------------------------------------------------------
# 19. Self-improvement loop
# ---------------------------------------------------------------

class SelfImprovementLoop:
    """Aggregates Engine grades into a report card.

    Reads Learn-compatible Engine rows (this module's ledger, or
    any list of rows in that shape) and reports per role: runs,
    passes, average judge grade, and failure codes. Verified
    failures are returned lesson-press-eligible, in the exact
    shape the Stage 2 press accepts; unverified rows are
    counted and excluded, never pressed. The loop reports; it
    does not retrain anyone — that is the Factory's and the
    citizens' work, fed by these numbers.
    """

    def report_card(self, rows):
        rows = [row for row in rows if isinstance(row, dict)]
        verified = [row for row in rows if row.get("verified")]
        unverified = [row for row in rows if not row.get("verified")]

        roles = {}
        for role in ROLES:
            role_rows = [row for row in verified
                         if row.get("roles", {}).get(role)]
            grades = [row["grade"] for row in role_rows
                      if isinstance(row.get("grade"), (int, float))]
            roles[role] = {
                "citizens": sorted({row["roles"][role]
                                    for row in role_rows}),
                "runs": len(role_rows),
                "passes": sum(1 for row in role_rows
                              if row.get("outcome") == "completed"),
                "failures": sum(1 for row in role_rows
                                if row.get("outcome") == "failed"),
                "pass_rate": (round(
                    sum(1 for row in role_rows
                        if row.get("outcome") == "completed")
                    / len(role_rows), 4) if role_rows else None),
                "avg_grade": (round(sum(grades) / len(grades), 4)
                              if grades else None),
            }

        # Critic-specific signal: how often the critic actually
        # found flaws, across judged rounds.
        judged_rounds = 0
        flaw_rounds = 0
        for row in verified:
            for round_row in row.get("rounds", []):
                if round_row.get("judged"):
                    judged_rounds += 1
                    if round_row.get("flaws"):
                        flaw_rounds += 1
        roles["critic"]["judged_rounds"] = judged_rounds
        roles["critic"]["flaw_rounds"] = flaw_rounds
        roles["critic"]["flaw_detection_rate"] = (
            round(flaw_rounds / judged_rounds, 4)
            if judged_rounds else None)

        failure_codes = {}
        for row in rows:
            code = row.get("engine_stop_reason") or row.get("failure_code")
            if code and row.get("outcome") == "failed":
                failure_codes[code] = failure_codes.get(code, 0) + 1

        # NO BAD HABITS, enforced again here: only verified,
        # lesson-eligible failures may go to the press.
        lesson_eligible_failures = [
            row for row in verified
            if row.get("outcome") == "failed"
            and row.get("lesson_eligible") is True
            and row.get("failure_code") == "verify_failed"
        ]

        grades = [row["grade"] for row in verified
                  if isinstance(row.get("grade"), (int, float))]
        return {
            "ok": True,
            "runs": len(rows),
            "verified_runs": len(verified),
            "unverified_runs": len(unverified),
            "completed": sum(1 for row in rows
                             if row.get("outcome") == "completed"),
            "failed": sum(1 for row in rows
                          if row.get("outcome") == "failed"),
            "avg_grade": (round(sum(grades) / len(grades), 4)
                          if grades else None),
            "roles": roles,
            "failure_codes": failure_codes,
            "lesson_eligible_failures": lesson_eligible_failures,
        }

    def report_card_from_ledger(self, ledger_path=None):
        rows, malformed = _read_jsonl(ledger_path or ENGINE_LEDGER_PATH)
        card = self.report_card(rows)
        card["malformed_lines"] = malformed
        return card

    def report_card_text(self, card):
        """The report card as pretty plain text (city standard)."""
        lines = [
            "Engine Room Report Card",
            "=======================",
            f"Runs: {card['runs']} "
            f"({card['verified_runs']} verified, "
            f"{card['unverified_runs']} unverified)",
            f"Completed: {card['completed']}   "
            f"Failed: {card['failed']}   "
            f"Average grade: {card['avg_grade']}",
            "",
        ]
        for role in ROLES:
            stats = card["roles"][role]
            lines.append(
                f"{role.capitalize()}: runs={stats['runs']} "
                f"passes={stats['passes']} "
                f"pass_rate={stats['pass_rate']} "
                f"avg_grade={stats['avg_grade']} "
                f"citizens={', '.join(stats['citizens']) or 'none'}")
        critic = card["roles"]["critic"]
        lines.append(
            f"Critic flaw detection: {critic['flaw_rounds']}/"
            f"{critic['judged_rounds']} judged rounds "
            f"(rate {critic['flaw_detection_rate']})")
        if card["failure_codes"]:
            lines.append("")
            lines.append("Failure codes:")
            for code in sorted(card["failure_codes"]):
                lines.append(f"  {code}: {card['failure_codes'][code]}")
        lines.append("")
        lines.append(
            "Lesson-eligible verified failures for the press: "
            f"{len(card['lesson_eligible_failures'])}")
        return "\n".join(lines)


# ---------------------------------------------------------------
# 15-18. The Engine: role registry + stage conductor
# ---------------------------------------------------------------

class Engine:
    """The Engine room: three registered roles, one conductor.

    Register the future citizens (or tonight's plain callables)
    under names per role, then ``run`` a task. A run may also
    ride the Stage 1 pipeline (``run_on_pipeline``), where the
    judge's verdict settles Sparks escrow at Verify.
    """

    def __init__(self, ledger_path=None):
        self.ledger_path = Path(ledger_path or ENGINE_LEDGER_PATH)
        self._roles = {role: {} for role in ROLES}
        self.improvement = SelfImprovementLoop()

    # ------------------------------------------------ registration

    def register_role(self, role, name, callable_):
        if role not in ROLES:
            return _refusal(
                "unknown_role",
                f"the Engine has three roles {ROLES}; {role!r} "
                "is not one of them")
        if not isinstance(name, str) or not name.strip():
            return _refusal("bad_intake",
                            "a role citizen needs a name")
        if not callable(callable_):
            return _refusal(
                "bad_intake",
                f"{role} {name} must be a callable the conductor "
                "can call")
        self._roles[role][name] = callable_
        return {"ok": True, "role": role, "name": name,
                "registered": role}

    def register_proposer(self, name, callable_):
        return self.register_role("proposer", name, callable_)

    def register_critic(self, name, callable_):
        return self.register_role("critic", name, callable_)

    def register_judge(self, name, callable_):
        return self.register_role("judge", name, callable_)

    def registered(self):
        return {role: sorted(self._roles[role]) for role in ROLES}

    def learner_slots(self):
        """Jobs 15-17, honestly: future-citizen slots.

        The proposer/critic/judge learners do not exist yet.
        A registered callable is equipment standing in the
        slot, never a citizen; ``citizen`` stays None until a
        trained citizen is registered under that role by name
        through a future install.
        """
        return {
            15: {"job": 15, "role": "proposer", "citizen": None,
                 "status": "future_citizen_slot",
                 "stand_ins": sorted(self._roles["proposer"])},
            16: {"job": 16, "role": "critic", "citizen": None,
                 "status": "future_citizen_slot",
                 "stand_ins": sorted(self._roles["critic"])},
            17: {"job": 17, "role": "judge", "citizen": None,
                 "status": "future_citizen_slot",
                 "stand_ins": sorted(self._roles["judge"])},
        }

    # ------------------------------------------------ normalizers

    @staticmethod
    def _normalize_critique(raw):
        if isinstance(raw, dict):
            flaws = raw.get("flaws", [])
            critique = dict(raw)
        elif isinstance(raw, (list, tuple)):
            flaws = list(raw)
            critique = {}
        elif raw is None:
            flaws = []
            critique = {}
        else:
            flaws = [str(raw)]
            critique = {}
        if not isinstance(flaws, list):
            flaws = [flaws]
        critique["flaws"] = [str(flaw) for flaw in flaws]
        return critique

    @staticmethod
    def _normalize_verdict(raw):
        if isinstance(raw, dict):
            passed = bool(raw.get("passed"))
            grade = raw.get("grade")
            verdict = dict(raw)
        elif isinstance(raw, tuple) and len(raw) >= 2:
            passed, grade = bool(raw[0]), raw[1]
            verdict = {}
        else:
            passed, grade = bool(raw), None
            verdict = {}
        if grade is None:
            grade = 1.0 if passed else 0.0
        grade = max(0.0, min(1.0, float(grade)))
        verdict["passed"] = passed
        verdict["grade"] = grade
        return verdict

    # ------------------------------------------------ the conductor

    def run(self, task, proposer, critic, judge,
            requester="hub", max_rounds=DEFAULT_MAX_ROUNDS,
            fuel_budget=DEFAULT_FUEL_BUDGET,
            step_budget=DEFAULT_STEP_BUDGET,
            time_budget_seconds=DEFAULT_TIME_BUDGET_SECONDS,
            fuel_costs=None, clock=None, price=0, funding="free"):
        """Conduct one Engine run: propose -> critique -> judge,
        revising on rejection until the judge passes the work or
        the keeper stops the room.

        Returns ok=True only on a judge pass. Every other exit
        names its stop reason and still writes its ledger row.
        """
        run_id = "engine-" + uuid.uuid4().hex[:12]
        roles = {"proposer": proposer, "critic": critic,
                 "judge": judge}
        rounds = []
        keeper = EngineRoomKeeper(
            fuel_budget=fuel_budget, step_budget=step_budget,
            time_budget_seconds=time_budget_seconds,
            fuel_costs=fuel_costs, clock=clock)

        def finish(ok, status, error, proposal=None, critique=None,
                   verdict=None, verified=False):
            grade = verdict["grade"] if verdict else None
            row = {
                "at": _now(),
                "ticket_id": run_id,
                "label": "engine",
                "requester": requester,
                "worker": proposer,
                "roles": dict(roles),
                "price": price,
                "funding": funding,
                "outcome": "completed" if ok else "failed",
                "grade": grade if grade is not None else 0.0,
                # The press keys lessons off pipeline failure
                # codes; a judge rejection is a verification
                # failure, with the precise reason beside it.
                "failure_code": None if ok else (
                    "verify_failed" if verified else status),
                "engine_stop_reason": status,
                "verified": bool(verified),
                # NO BAD HABITS: only judged material trains.
                "lesson_eligible": bool(verified),
                "history": ["propose", "critique", "judge"]
                           * len(rounds),
                "rounds": rounds,
                "keeper": keeper.snapshot(),
            }
            self._write_row(row)
            result = {
                "ok": ok,
                "status": status,
                "run_id": run_id,
                "proposal": proposal,
                "critique": critique,
                "verdict": verdict,
                "grade": row["grade"],
                "rounds": rounds,
                "roles": dict(roles),
                "learner_slots": self.learner_slots(),
                "keeper": row["keeper"],
                "learn": row,
            }
            if not ok:
                result["error"] = error
            return result

        # Intake: the room refuses malformed work at the door.
        if not isinstance(task, dict) or not task:
            return finish(False, "bad_intake",
                          "an Engine task rides as a non-empty dict")
        if not isinstance(max_rounds, int) \
                or isinstance(max_rounds, bool) \
                or max_rounds < 1:
            return finish(False, "bad_intake",
                          "max_rounds is a positive whole number")
        if max_rounds > HARD_ROUND_CAP:
            return finish(
                False, "round_cap",
                f"max_rounds {max_rounds} exceeds the keeper's "
                f"hard cap of {HARD_ROUND_CAP}; the room does "
                "not raise its own ceiling")
        callables = {}
        for role in ROLES:
            fn = self._roles[role].get(roles[role])
            if fn is None:
                return finish(
                    False, "unknown_role",
                    f"no {role} registered under the name "
                    f"{roles[role]!r}")
            callables[role] = fn

        feedback = None
        proposal = None
        critique = None
        verdict = None
        verified = False

        for round_number in range(1, max_rounds + 1):
            round_row = {"round": round_number, "flaws": [],
                         "judged": False, "grade": None,
                         "passed": None}
            rounds.append(round_row)

            # 15. Proposer
            gate = keeper.check_call("proposer")
            if not gate["ok"]:
                return finish(False, gate["status"], gate["error"],
                              proposal, critique, verdict, verified)
            try:
                proposal = callables["proposer"](task, feedback)
            except Exception as exc:
                return finish(
                    False, "role_error",
                    f"proposer {proposer} raised "
                    f"{type(exc).__name__}: {exc}",
                    proposal, critique, verdict, verified)
            round_row["proposal_fingerprint"] = _fingerprint(proposal)
            stall = keeper.check_proposal(proposal)
            if not stall["ok"]:
                return finish(False, stall["status"], stall["error"],
                              proposal, critique, verdict, verified)

            # 16. Critic
            gate = keeper.check_call("critic")
            if not gate["ok"]:
                return finish(False, gate["status"], gate["error"],
                              proposal, critique, verdict, verified)
            try:
                critique = self._normalize_critique(
                    callables["critic"](task, proposal))
            except Exception as exc:
                return finish(
                    False, "role_error",
                    f"critic {critic} raised "
                    f"{type(exc).__name__}: {exc}",
                    proposal, critique, verdict, verified)
            round_row["flaws"] = critique["flaws"]

            # 17. Judge
            gate = keeper.check_call("judge")
            if not gate["ok"]:
                return finish(False, gate["status"], gate["error"],
                              proposal, critique, verdict, verified)
            try:
                verdict = self._normalize_verdict(
                    callables["judge"](task, proposal, critique))
            except Exception as exc:
                return finish(
                    False, "role_error",
                    f"judge {judge} raised "
                    f"{type(exc).__name__}: {exc}",
                    proposal, critique, verdict, verified)
            verified = True
            round_row["judged"] = True
            round_row["grade"] = verdict["grade"]
            round_row["passed"] = verdict["passed"]

            if verdict["passed"]:
                return finish(True, "judge_passed", None,
                              proposal, critique, verdict, verified)

            # Revision feedback: evidence, not vibes.
            feedback = {
                "round": round_number,
                "previous_proposal": proposal,
                "flaws": critique["flaws"],
                "judge_grade": verdict["grade"],
                "judge_note": verdict.get("note"),
            }

        return finish(
            False, "judge_rejected",
            f"judge rejected the work after {max_rounds} "
            "round(s); the round cap held",
            proposal, critique, verdict, verified)

    # ------------------------------------------------ pipeline road

    def register_on_pipeline(self, pipeline):
        """Wire the Engine label into a Stage 1 pipeline.

        The worker conducts the run named in the ticket cargo;
        the verifier is the judge's verdict itself, so Verify
        settles escrow on the judgment — pass pays the worker,
        rejection refunds the payer, exactly like any ticket.
        """
        def worker(cargo):
            return self.run(
                cargo["task"],
                proposer=cargo["proposer"],
                critic=cargo["critic"],
                judge=cargo["judge"],
                requester=cargo.get("requester", "hub"),
                max_rounds=cargo.get("max_rounds",
                                     DEFAULT_MAX_ROUNDS),
                fuel_budget=cargo.get("fuel_budget",
                                      DEFAULT_FUEL_BUDGET),
                step_budget=cargo.get("step_budget",
                                      DEFAULT_STEP_BUDGET),
                time_budget_seconds=cargo.get(
                    "time_budget_seconds",
                    DEFAULT_TIME_BUDGET_SECONDS),
                price=cargo.get("price", 0),
                funding=cargo.get("funding", "free"))

        def verifier(result, cargo):
            if not isinstance(result, dict):
                return (False, 0.0, "verify_failed")
            return (bool(result.get("ok")),
                    float(result.get("grade") or 0.0),
                    None if result.get("ok") else "verify_failed")

        pipeline.register_worker("engine", worker)
        pipeline.register_verifier("engine", verifier)
        return {"ok": True, "labels": ["engine"]}

    def run_on_pipeline(self, pipeline, requester, task,
                        proposer, critic, judge, price=0,
                        worker="engine", max_sparks=None,
                        **run_kwargs):
        """Run the Engine as a priced pipeline ticket.

        ``max_sparks`` is the keeper's Sparks budget for the
        run: a price above it is refused before intake, so the
        room never spends past its allowance. Escrow, Verify
        settlement, and the pipeline Learn row are the Stage 1
        road's, unchanged.
        """
        if max_sparks is not None and price > max_sparks:
            return _refusal(
                "budget_exceeded",
                f"price {price} Sparks exceeds the Engine room "
                f"Sparks budget of {max_sparks}; refused before "
                "intake")
        self.register_on_pipeline(pipeline)
        cargo = {
            "task": task,
            "proposer": proposer,
            "critic": critic,
            "judge": judge,
            "requester": requester,
            "price": price,
            "funding": "escrow" if price > 0 else "free",
        }
        cargo.update(run_kwargs)
        return pipeline.run(requester, "engine", cargo,
                            price=price, worker=worker)

    # ------------------------------------------------ ledger

    def _write_row(self, row):
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a") as handle:
            handle.write(json.dumps(row, sort_keys=True,
                                    default=str) + "\n")
        return row

    def ledger_rows(self):
        rows, _malformed = _read_jsonl(self.ledger_path)
        return rows

    def report_card(self):
        return self.improvement.report_card(self.ledger_rows())
