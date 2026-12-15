"""Phantom City Spice layer — Stage 3 of the hub big upgrade.

Kaream's ruling (2026-12-11): the Factory runs 20 jobs in three
categories, as equipment, never as citizens. Stage 3 opens the
six Category 2 jobs — the spice that gives citizens a life
around their work:

  9.  Event maker    — city calendar: graduation days, weekly
                        challenges, seasonal festivals.
  10. Quest board    — optional side-quests citizens pick
                        themselves, paid in Sparks.
  11. News press     — the city newspaper, pressed from real
                        ledger rows and nothing else.
  12. Arena          — citizens head-to-head on graded foundry
                        tasks; the grader judges, Sparks settle.
  13. Workshop demos — a citizen who passed verified work
                        teaches it to the others, inspector-gated.
  14. Morale keeper  — win/loss streaks from Learn rows; a
                        losing streak gets easier quests and
                        encouragement, a hot streak gets harder
                        challenges.

Everything here is equipment on top of Stage 1 + Stage 2: quests
and arena prizes ride the pipeline's Sparks escrow (this module
never mints), arena grading is the exam foundry's objective
grader, demo lessons pass the quality inspector, and the news
press and morale keeper read only recorded rows. NO BAD HABITS
holds throughout: unverified work never pays, never teaches, and
never makes the paper as fact.
"""

import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

import factory as factory_module

HERE = Path(__file__).resolve().parent
SPICE_LEDGER_PATH = HERE / "spice_ledger.jsonl"

DIFFICULTIES = ("easy", "normal", "hard")

EVENT_KINDS = (
    "graduation_day",
    "weekly_challenge",
    "festival",
    "workshop",
    "arena_day",
)

# Closed refusal vocabulary for the spice layer, same discipline
# as the pipeline failure codes and factory rejection reasons.
REFUSAL_STATUSES = (
    "malformed_quest",
    "unknown_quest",
    "quest_not_open",
    "no_verifier",
    "malformed_match",
    "insufficient_sparks",
    "malformed_event",
    "unverified_demo",
    "demo_rejected",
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


def _is_grade(value):
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool) and 0.0 <= value <= 1.0


def _read_jsonl(path):
    """Read a JSONL ledger; malformed lines are counted, not hidden."""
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


class SpiceLedger:
    """Append-only record of spice-layer happenings.

    Quests posted/completed, arena results, events scheduled,
    demos registered — one JSONL row each, so the news press
    and any later audit read facts, not memories.
    """

    def __init__(self, path=None):
        self.path = Path(path or SPICE_LEDGER_PATH)

    def record(self, kind, **fields):
        row = {"at": _now(), "kind": kind}
        row.update(fields)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as handle:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
        return row

    def rows(self, kind=None):
        rows, _malformed = _read_jsonl(self.path)
        if kind is not None:
            rows = [row for row in rows if row.get("kind") == kind]
        return rows


# ---------------------------------------------------------------
# 10. Quest board
# ---------------------------------------------------------------

class QuestBoard:
    """Optional side-quests citizens pick for themselves.

    A quest is a priced pipeline ticket waiting for a taker.
    Posting records the quest; claiming runs it down the Stage 1
    road with the poster as payer and the claimer as worker, so
    the price escrows before work starts, verification judges,
    and Sparks release only on a verified pass. A failed attempt
    refunds the poster and the quest stays open for another
    taker. The board never mints and never pays unverified work:
    a quest with no verifier cannot be claimed at all.
    """

    def __init__(self, ledger=None, inspector=None):
        self.ledger = ledger or SpiceLedger()
        self.inspector = inspector or factory_module.QualityInspector()
        self.quests = {}

    def post_quest(self, poster, title, description, price,
                   difficulty="normal", verifier=None):
        """Post a quest, or refuse a malformed definition.

        The definition is inspector-gated the same way lessons
        are: a quest whose description already contains its own
        answer-shaped target is not posted. (Here the gate is
        shape + leak of the title into a giveaway description is
        left to the poster; what the board enforces is a real
        title, a real description, a whole-Spark price, and a
        known difficulty.)
        """
        problem = None
        if not isinstance(poster, str) or not poster.strip():
            problem = "a quest needs a named poster"
        elif not isinstance(title, str) or not title.strip():
            problem = "a quest needs a title"
        elif not isinstance(description, str) \
                or not description.strip():
            problem = "a quest needs a description of the work"
        elif not isinstance(price, int) or isinstance(price, bool) \
                or price < 1:
            problem = "a quest pays a whole number of Sparks, at least 1"
        elif difficulty not in DIFFICULTIES:
            problem = (f"difficulty is one of "
                       f"{', '.join(DIFFICULTIES)}")
        if problem:
            return _refusal("malformed_quest", problem)

        quest = {
            "quest_id": "quest-" + uuid.uuid4().hex[:12],
            "poster": poster,
            "title": title.strip(),
            "description": description.strip(),
            "price": price,
            "difficulty": difficulty,
            "status": "open",
            "attempts": [],
            "posted_at": _now(),
            "fingerprint": _fingerprint(poster, title, description),
        }
        # Duplicate open quests are board clutter, not choice.
        for existing in self.quests.values():
            if existing["fingerprint"] == quest["fingerprint"] \
                    and existing["status"] == "open":
                return _refusal(
                    "malformed_quest",
                    "an identical quest is already open on the board",
                    quest_id=existing["quest_id"])

        self.quests[quest["quest_id"]] = quest
        self._verifiers = getattr(self, "_verifiers", {})
        if verifier is not None:
            self._verifiers[quest["quest_id"]] = verifier
        self.ledger.record(
            "quest_posted", quest_id=quest["quest_id"],
            poster=poster, title=quest["title"], price=price,
            difficulty=difficulty)
        return {"ok": True, "quest": self._public(quest)}

    def _public(self, quest):
        return {key: quest[key] for key in (
            "quest_id", "poster", "title", "description", "price",
            "difficulty", "status", "posted_at")}

    def list_quests(self, status="open", difficulty=None):
        """Quests citizens can see, optionally filtered."""
        quests = [self._public(quest) for quest in self.quests.values()
                  if (status is None or quest["status"] == status)
                  and (difficulty is None
                       or quest["difficulty"] == difficulty)]
        quests.sort(key=lambda quest: quest["posted_at"])
        return {"ok": True, "quests": quests, "count": len(quests)}

    def claim_quest(self, pipeline, quest_id, citizen, worker,
                    verifier=None):
        """A citizen picks a quest up and runs it down the road.

        ``worker(cargo)`` does the work; ``verifier(result,
        cargo)`` judges it (the quest's own verifier from posting
        time is used when none is passed here). Payment is the
        pipeline's escrow settlement — poster pays, claimer earns,
        only on a verified pass.
        """
        quest = self.quests.get(quest_id)
        if quest is None:
            return _refusal("unknown_quest",
                            f"no quest {quest_id} on the board",
                            quest_id=quest_id)
        if quest["status"] != "open":
            return _refusal(
                "quest_not_open",
                f"quest {quest_id} is {quest['status']}, not open",
                quest_id=quest_id, status_of_quest=quest["status"])
        judge = verifier or getattr(self, "_verifiers", {}).get(quest_id)
        if judge is None:
            return _refusal(
                "no_verifier",
                "this quest has no verifier; unverified work is "
                "never paid, so it cannot be claimed",
                quest_id=quest_id)
        if not callable(worker):
            return _refusal("malformed_quest",
                            "claiming needs a worker callable",
                            quest_id=quest_id)

        pipeline.register_worker("quest", worker)
        pipeline.register_verifier("quest", judge)
        cargo = {
            "quest_id": quest_id,
            "title": quest["title"],
            "description": quest["description"],
            "difficulty": quest["difficulty"],
        }
        result = pipeline.run(quest["poster"], "quest", cargo,
                              price=quest["price"], worker=citizen)
        attempt = {
            "citizen": citizen,
            "at": _now(),
            "ok": bool(result.get("ok")),
            "grade": result.get("grade"),
            "ticket_id": result.get("ticket_id"),
        }
        quest["attempts"].append(attempt)

        if result.get("ok"):
            quest["status"] = "completed"
            quest["completed_by"] = citizen
            self.ledger.record(
                "quest_completed", quest_id=quest_id,
                title=quest["title"], poster=quest["poster"],
                citizen=citizen, price=quest["price"],
                grade=result.get("grade"),
                ticket_id=result.get("ticket_id"))
        else:
            # Failed attempt: escrow already refunded by the
            # pipeline; the quest stays open for another taker.
            self.ledger.record(
                "quest_attempt_failed", quest_id=quest_id,
                title=quest["title"], citizen=citizen,
                status=result.get("status"),
                ticket_id=result.get("ticket_id"))
        result["quest"] = self._public(quest)
        return result


# ---------------------------------------------------------------
# 12. Arena
# ---------------------------------------------------------------

class Arena:
    """Head-to-head graded matches between two citizens.

    Each side runs a foundry exam ticket on the same subject
    (fresh cast each — no shared prompt to copy), the foundry
    grader judges both, and the higher grade wins. The prize is
    escrowed from a named payer before the match starts and
    released to the winner; a tie refunds the payer. The arena
    never mints a prize out of air.
    """

    def __init__(self, ledger=None):
        self.ledger = ledger or SpiceLedger()
        self.matches = {}

    def run_match(self, pipeline, foundry, citizen_a, solver_a,
                  citizen_b, solver_b, subject=None, prize=0,
                  prize_payer=None):
        if not citizen_a or not citizen_b or citizen_a == citizen_b:
            return _refusal(
                "malformed_match",
                "an arena match needs two different citizens")
        if not callable(solver_a) or not callable(solver_b):
            return _refusal("malformed_match",
                            "both sides need a solver callable")
        if not isinstance(prize, int) or isinstance(prize, bool) \
                or prize < 0:
            return _refusal("malformed_match",
                            "prize is a non-negative whole number "
                            "of Sparks")
        if prize > 0 and not prize_payer:
            return _refusal(
                "malformed_match",
                "a prize needs a named payer; the arena never mints")
        if prize_payer in (citizen_a, citizen_b):
            return _refusal(
                "malformed_match",
                "a competitor cannot fund their own prize pool")

        match_id = "arena-" + uuid.uuid4().hex[:12]

        # Prize escrows before anyone competes (Sparks A3).
        if prize > 0:
            held = pipeline.sparks.escrow_hold(
                match_id, prize_payer, prize)
            if not held["ok"]:
                return _refusal(
                    "insufficient_sparks",
                    held.get("error") or "prize could not be escrowed",
                    match_id=match_id)

        side_a = foundry.run_exam(
            pipeline, "arena", solver_a, subject=subject,
            price=0, worker=citizen_a)
        side_b = foundry.run_exam(
            pipeline, "arena", solver_b, subject=subject,
            price=0, worker=citizen_b)

        grade_a = side_a.get("grade") or 0.0
        grade_b = side_b.get("grade") or 0.0
        if grade_a > grade_b:
            winner = citizen_a
        elif grade_b > grade_a:
            winner = citizen_b
        else:
            winner = None

        settlement = {"ok": True, "paid": 0}
        if prize > 0:
            if winner is not None:
                settlement = pipeline.sparks.escrow_release(
                    match_id, winner)
            else:
                settlement = pipeline.sparks.escrow_refund(match_id)

        record = {
            "match_id": match_id,
            "subject": subject,
            "citizen_a": citizen_a, "grade_a": grade_a,
            "citizen_b": citizen_b, "grade_b": grade_b,
            "winner": winner,
            "prize": prize, "prize_payer": prize_payer,
            "settled": settlement,
            "at": _now(),
        }
        self.matches[match_id] = record
        self.ledger.record(
            "arena_result", match_id=match_id, subject=subject,
            citizen_a=citizen_a, grade_a=grade_a,
            citizen_b=citizen_b, grade_b=grade_b,
            winner=winner, prize=prize)
        return {"ok": True, "match": record,
                "side_a": side_a, "side_b": side_b}


# ---------------------------------------------------------------
# 14. Morale keeper
# ---------------------------------------------------------------

class MoraleKeeper:
    """Reads streaks off Learn rows; suggests, never decides.

    Only verified rows count (``lesson_eligible`` — verification
    actually ran). A losing streak of three or more earns easier
    quest suggestions and an encouragement note; a hot streak of
    three or more earns harder challenges. The keeper adjusts
    the menu, not the grade: difficulty here is quest choice,
    never a thumb on the verifier's scale.
    """

    LOSING_STREAK = 3
    HOT_STREAK = 3

    def standing(self, learn_rows, citizen):
        """One citizen's record and current streak from Learn rows."""
        rows = [row for row in learn_rows
                if isinstance(row, dict)
                and row.get("worker") == citizen
                and row.get("lesson_eligible") is True
                and row.get("outcome") in ("completed", "failed")]
        wins = sum(1 for row in rows if row["outcome"] == "completed")
        losses = len(rows) - wins
        streak = 0
        for row in reversed(rows):
            step = 1 if row["outcome"] == "completed" else -1
            if streak == 0 or (streak > 0) == (step > 0):
                streak += step
            else:
                break
        grades = [row["grade"] for row in rows
                  if isinstance(row.get("grade"), (int, float))]
        return {
            "ok": True,
            "citizen": citizen,
            "verified_jobs": len(rows),
            "wins": wins,
            "losses": losses,
            "streak": streak,
            "average_grade": (sum(grades) / len(grades))
                             if grades else None,
        }

    def suggest(self, learn_rows, citizen, quest_board=None):
        """Difficulty suggestion + note + matching open quests."""
        standing = self.standing(learn_rows, citizen)
        streak = standing["streak"]
        if streak <= -self.LOSING_STREAK:
            difficulty = "easy"
            note = (f"{citizen} is on a {abs(streak)}-job losing "
                    "streak. Easier quests are on the menu — a "
                    "clean win rebuilds more than another wall. "
                    "Keep going; the streak is data, not a verdict.")
        elif streak >= self.HOT_STREAK:
            difficulty = "hard"
            note = (f"{citizen} is hot: {streak} verified wins in "
                    "a row. Harder challenges are on the menu — "
                    "time to stretch.")
        else:
            difficulty = "normal"
            note = (f"{citizen} is steady (streak {streak:+d}). "
                    "Normal quests fit.")
        quests = []
        if quest_board is not None:
            quests = quest_board.list_quests(
                status="open", difficulty=difficulty)["quests"]
        return {"ok": True, "standing": standing,
                "suggested_difficulty": difficulty,
                "note": note, "quests": quests}


# ---------------------------------------------------------------
# 9. Event maker
# ---------------------------------------------------------------

class EventMaker:
    """The city calendar: events citizens can see coming.

    Events are scheduled records, not jobs — a graduation day or
    weekly challenge is announced here, and the work it inspires
    still rides pipeline tickets like everything else.
    """

    def __init__(self, ledger=None):
        self.ledger = ledger or SpiceLedger()
        self.events = {}

    def schedule_event(self, title, kind, starts_at, description=""):
        problem = None
        if not isinstance(title, str) or not title.strip():
            problem = "an event needs a title"
        elif kind not in EVENT_KINDS:
            problem = f"kind is one of {', '.join(EVENT_KINDS)}"
        else:
            try:
                parsed = datetime.fromisoformat(str(starts_at))
            except ValueError:
                problem = ("starts_at is an ISO date/time, e.g. "
                           "2026-12-19T18:00:00")
                parsed = None
        if problem:
            return _refusal("malformed_event", problem)

        event = {
            "event_id": "event-" + uuid.uuid4().hex[:12],
            "title": title.strip(),
            "kind": kind,
            "starts_at": parsed.isoformat(timespec="seconds"),
            "description": str(description).strip(),
            "scheduled_at": _now(),
        }
        self.events[event["event_id"]] = event
        self.ledger.record(
            "event_scheduled", event_id=event["event_id"],
            title=event["title"], event_kind=kind,
            starts_at=event["starts_at"])
        return {"ok": True, "event": event}

    def list_events(self, upcoming_only=False, now=None):
        moment = now or datetime.now()
        events = sorted(self.events.values(),
                        key=lambda event: event["starts_at"])
        if upcoming_only:
            events = [event for event in events
                      if datetime.fromisoformat(event["starts_at"])
                      >= moment]
        return {"ok": True, "events": events, "count": len(events)}


# ---------------------------------------------------------------
# 13. Workshop demos
# ---------------------------------------------------------------

class WorkshopDemos:
    """Citizens teaching what they verifiably just did.

    A demo is a lesson record whose teacher earned the right to
    teach it: the source Learn row must show that citizen
    completing verified work. The lesson then passes the quality
    inspector like any other training material — a demo that
    leaks its answer or duplicates an existing one is refused,
    however good the teacher's day was.
    """

    def __init__(self, ledger=None, inspector=None):
        self.ledger = ledger or SpiceLedger()
        self.inspector = inspector or factory_module.QualityInspector()
        self.demos = {}
        self._fingerprints = set()

    def register_demo(self, citizen, learn_row, title, prompt, target):
        if not isinstance(learn_row, dict) \
                or learn_row.get("worker") != citizen \
                or learn_row.get("outcome") != "completed" \
                or learn_row.get("lesson_eligible") is not True:
            return _refusal(
                "unverified_demo",
                "a demo teacher needs a verified completed job "
                "in the Learn ledger first")
        if not isinstance(title, str) or not title.strip():
            return _refusal("demo_rejected", "a demo needs a title",
                            reasons=["malformed"])

        fingerprint = _fingerprint(
            citizen, learn_row.get("ticket_id"), title)
        lesson = {
            "lesson_id": "demo-" + uuid.uuid4().hex[:12],
            "source_ticket_id": learn_row.get("ticket_id"),
            "label": learn_row.get("label"),
            "prompt": prompt,
            "target": target,
            "verified": True,
            "lesson_eligible": True,
            "fingerprint": fingerprint,
        }
        verdict = self.inspector.inspect_lesson(
            lesson, self._fingerprints)
        if not verdict["approved"]:
            return _refusal(
                "demo_rejected",
                "the quality inspector refused this demo: "
                + ", ".join(verdict["reasons"]),
                reasons=verdict["reasons"])

        demo = {
            "demo_id": lesson["lesson_id"],
            "teacher": citizen,
            "title": title.strip(),
            "prompt": prompt,
            "target": target,
            "source_ticket_id": learn_row.get("ticket_id"),
            "label": learn_row.get("label"),
            "grade": learn_row.get("grade"),
            "fingerprint": fingerprint,
            "registered_at": _now(),
        }
        self.demos[demo["demo_id"]] = demo
        self._fingerprints.add(fingerprint)
        self.ledger.record(
            "demo_registered", demo_id=demo["demo_id"],
            teacher=citizen, title=demo["title"],
            source_ticket_id=demo["source_ticket_id"])
        return {"ok": True, "demo": demo}

    def list_demos(self, teacher=None):
        demos = [demo for demo in self.demos.values()
                 if teacher is None or demo["teacher"] == teacher]
        demos.sort(key=lambda demo: demo["registered_at"])
        return {"ok": True, "demos": demos, "count": len(demos)}


# ---------------------------------------------------------------
# 11. News press
# ---------------------------------------------------------------

class NewsPress:
    """The city newspaper, pressed from recorded rows only.

    Every line traces to a ledger row: verified completions and
    failures from Learn, lessons from the factory ledger, arena
    and quest results and events and demos from the spice
    ledger. An empty section prints that nothing was recorded —
    the press never invents a headline to fill the page.
    """

    def issue(self, learn_rows=(), lessons=(), spice_rows=(),
              events=(), demos=(), date_label=None):
        learn_rows = [row for row in learn_rows
                      if isinstance(row, dict)]
        verified = [row for row in learn_rows
                    if row.get("lesson_eligible") is True]
        completed = [row for row in verified
                     if row.get("outcome") == "completed"]
        failed = [row for row in verified
                  if row.get("outcome") == "failed"]
        arena = [row for row in spice_rows
                 if row.get("kind") == "arena_result"]
        quests_done = [row for row in spice_rows
                       if row.get("kind") == "quest_completed"]
        quests_open = [row for row in spice_rows
                       if row.get("kind") == "quest_posted"]

        lines = []
        lines.append("=" * 56)
        lines.append("THE PHANTOM CITY GAZETTE")
        lines.append(date_label or datetime.now().strftime(
            "%A, %B %d, %Y"))
        lines.append("=" * 56)
        lines.append("")

        lines.append("-- Verified work --")
        if completed:
            for row in completed:
                lines.append(
                    f"  {row.get('worker')} completed a "
                    f"{row.get('label')} job "
                    f"(grade {row.get('grade')}).")
        else:
            lines.append("  No verified completions recorded.")
        if failed:
            for row in failed:
                lines.append(
                    f"  {row.get('worker')} came up short on a "
                    f"{row.get('label')} job "
                    f"({row.get('failure_code')}); the lesson "
                    "press has it.")
        lines.append("")

        lines.append("-- Scoreboard --")
        board = {}
        for row in verified:
            worker = row.get("worker")
            if not worker:
                continue
            entry = board.setdefault(worker, {"wins": 0, "losses": 0})
            if row.get("outcome") == "completed":
                entry["wins"] += 1
            elif row.get("outcome") == "failed":
                entry["losses"] += 1
        if board:
            for worker in sorted(board):
                entry = board[worker]
                lines.append(
                    f"  {worker}: {entry['wins']}W - "
                    f"{entry['losses']}L")
        else:
            lines.append("  No verified record yet.")
        lines.append("")

        lines.append("-- Arena --")
        if arena:
            for row in arena:
                if row.get("winner"):
                    lines.append(
                        f"  {row['winner']} took the arena "
                        f"({row.get('citizen_a')} "
                        f"{row.get('grade_a')} vs "
                        f"{row.get('citizen_b')} "
                        f"{row.get('grade_b')})"
                        + (f" and {row['prize']} Sparks."
                           if row.get("prize") else "."))
                else:
                    lines.append(
                        f"  {row.get('citizen_a')} and "
                        f"{row.get('citizen_b')} drew in the arena "
                        f"({row.get('grade_a')} - "
                        f"{row.get('grade_b')}).")
        else:
            lines.append("  No matches recorded.")
        lines.append("")

        lines.append("-- Quest board --")
        if quests_done:
            for row in quests_done:
                lines.append(
                    f"  {row.get('citizen')} completed quest "
                    f"\"{row.get('title')}\" for "
                    f"{row.get('price')} Sparks.")
        if quests_open:
            lines.append(
                f"  {len(quests_open)} quest(s) posted on the "
                "board.")
        if not quests_done and not quests_open:
            lines.append("  The board is quiet.")
        lines.append("")

        lines.append("-- Lessons pressed --")
        if lessons:
            for lesson in lessons:
                if isinstance(lesson, dict):
                    lines.append(
                        f"  A {lesson.get('label')} lesson "
                        f"({lesson.get('failure_code')}) joined "
                        "the shelf.")
        else:
            lines.append("  No new lessons recorded.")
        lines.append("")

        lines.append("-- Workshop demos --")
        if demos:
            for demo in demos:
                lines.append(
                    f"  {demo.get('teacher')} teaches "
                    f"\"{demo.get('title')}\".")
        else:
            lines.append("  No demos registered.")
        lines.append("")

        lines.append("-- Coming up --")
        if events:
            for event in events:
                lines.append(
                    f"  {event.get('starts_at')} — "
                    f"{event.get('title')} "
                    f"({event.get('kind')})")
        else:
            lines.append("  Nothing on the calendar.")
        lines.append("")
        lines.append("=" * 56)

        return {
            "ok": True,
            "text": "\n".join(lines),
            "counts": {
                "verified_completed": len(completed),
                "verified_failed": len(failed),
                "arena_matches": len(arena),
                "quests_completed": len(quests_done),
                "quests_posted": len(quests_open),
                "lessons": len(lessons),
                "demos": len(demos),
                "events": len(events),
            },
        }

    def issue_from_files(self, learn_ledger_path, lesson_ledger_path,
                         spice_ledger_path, events=(), demos=(),
                         date_label=None):
        learn_rows, learn_bad = _read_jsonl(learn_ledger_path)
        lessons, lesson_bad = _read_jsonl(lesson_ledger_path)
        spice_rows, spice_bad = _read_jsonl(spice_ledger_path)
        result = self.issue(
            learn_rows=learn_rows, lessons=lessons,
            spice_rows=spice_rows, events=events, demos=demos,
            date_label=date_label)
        result["malformed_lines"] = {
            "learn": learn_bad, "lessons": lesson_bad,
            "spice": spice_bad,
        }
        return result


# ---------------------------------------------------------------
# The Spice layer, assembled
# ---------------------------------------------------------------

class SpiceLayer:
    """Stage 3 assembled: all six Category 2 jobs, one ledger.

    ``register_on_pipeline`` wires jobs 9-14 as pipeline labels:
    ``event-maker``, ``quest`` (post to the board; claiming
    still runs through QuestBoard.claim_quest, which
    re-registers the label per claim), ``news-press``,
    ``arena`` (needs the foundry + a solver callable — the
    examinees' hands; without them the arena worker refuses
    honestly), ``workshop-demos`` and ``morale-keeper``.
    Verifiers recompute from cargo where the job is
    deterministic; an honest named refusal is a correct result.
    """

    LABELS = ("event-maker", "quest", "news-press", "arena",
              "workshop-demos", "morale-keeper")

    def __init__(self, ledger_path=None, inspector=None):
        self.ledger = SpiceLedger(ledger_path)
        self.inspector = inspector or factory_module.QualityInspector()
        self.quests = QuestBoard(ledger=self.ledger,
                                 inspector=self.inspector)
        self.arena = Arena(ledger=self.ledger)
        self.news = NewsPress()
        self.morale = MoraleKeeper()
        self.events = EventMaker(ledger=self.ledger)
        self.demos = WorkshopDemos(ledger=self.ledger,
                                   inspector=self.inspector)

    def register_on_pipeline(self, pipeline, foundry=None,
                             solver=None):
        def quest_worker(cargo):
            return self.quests.post_quest(
                cargo.get("poster"), cargo.get("title"),
                cargo.get("description"),
                cargo.get("quest_price", 1),
                difficulty=cargo.get("difficulty", "normal"))

        def quest_verifier(result, cargo):
            if not isinstance(result, dict):
                return (False, 0.0, "verify_failed")
            if not result.get("ok"):
                passed = bool(result.get("status"))
            else:
                quest = result.get("quest") or {}
                passed = (
                    quest.get("poster") == cargo.get("poster")
                    and quest.get("title") == cargo.get("title")
                    and quest.get("status") == "open"
                    and quest.get("price")
                    == cargo.get("quest_price", 1))
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        def arena_worker(cargo):
            if foundry is None or solver is None:
                return _refusal(
                    "malformed_match",
                    "arena ticket needs a foundry and solver "
                    "registered on the pipeline")
            return self.arena.run_match(
                pipeline, foundry,
                cargo.get("citizen_a"), solver,
                cargo.get("citizen_b"), solver,
                subject=cargo.get("subject", "arithmetic"),
                prize=0, prize_payer=None)

        def arena_verifier(result, cargo):
            if not isinstance(result, dict) or not result.get("ok"):
                return (False, 0.0, "verify_failed")
            match = result.get("match") or {}
            grade_a = match.get("grade_a")
            grade_b = match.get("grade_b")
            if not (_is_grade(grade_a) and _is_grade(grade_b)):
                return (False, 0.0, "verify_failed")
            expected = (match.get("citizen_a") if grade_a > grade_b
                        else match.get("citizen_b")
                        if grade_b > grade_a else None)
            passed = (match.get("winner") == expected
                      and match.get("prize") == 0)
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        def event_worker(cargo):
            return self.events.schedule_event(
                cargo.get("title"), cargo.get("kind"),
                cargo.get("starts_at"),
                cargo.get("description", ""))

        def event_verifier(result, cargo):
            if not isinstance(result, dict):
                return (False, 0.0, "verify_failed")
            if not result.get("ok"):
                passed = result.get("status") == "malformed_event"
            else:
                event = result.get("event") or {}
                passed = (event.get("title") == cargo.get("title")
                          and event.get("kind") == cargo.get("kind"))
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        def news_worker(cargo):
            return self.news.issue(
                learn_rows=cargo.get("learn_rows", []),
                lessons=cargo.get("lessons", []),
                spice_rows=cargo.get("spice_rows", []),
                date_label=cargo.get("date_label"))

        def news_verifier(result, cargo):
            if not isinstance(result, dict) or not result.get("ok"):
                return (False, 0.0, "verify_failed")
            again = NewsPress().issue(
                learn_rows=cargo.get("learn_rows", []),
                lessons=cargo.get("lessons", []),
                spice_rows=cargo.get("spice_rows", []),
                date_label=cargo.get("date_label"))
            passed = result.get("text") == again.get("text")
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        def morale_worker(cargo):
            return self.morale.suggest(
                cargo.get("learn_rows", []),
                cargo.get("citizen"))

        def morale_verifier(result, cargo):
            if not isinstance(result, dict) or not result.get("ok"):
                return (False, 0.0, "verify_failed")
            again = MoraleKeeper().suggest(
                cargo.get("learn_rows", []), cargo.get("citizen"))
            passed = (
                result.get("suggested_difficulty")
                == again.get("suggested_difficulty")
                and result.get("standing") == again.get("standing"))
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        def demo_worker(cargo):
            return self.demos.register_demo(
                cargo.get("citizen"), cargo.get("learn_row"),
                cargo.get("title"), cargo.get("prompt"),
                cargo.get("target"))

        def demo_verifier(result, cargo):
            if not isinstance(result, dict):
                return (False, 0.0, "verify_failed")
            if not result.get("ok"):
                passed = result.get("status") in (
                    "unverified_demo", "demo_rejected")
            else:
                demo = result.get("demo") or {}
                passed = (
                    demo.get("teacher") == cargo.get("citizen")
                    and demo.get("fingerprint") == _fingerprint(
                        cargo.get("citizen"),
                        (cargo.get("learn_row") or {}).get(
                            "ticket_id"),
                        cargo.get("title")))
            return (passed, 1.0 if passed else 0.0,
                    None if passed else "verify_failed")

        for label, worker, verifier in (
                ("quest", quest_worker, quest_verifier),
                ("arena", arena_worker, arena_verifier),
                ("event-maker", event_worker, event_verifier),
                ("news-press", news_worker, news_verifier),
                ("morale-keeper", morale_worker, morale_verifier),
                ("workshop-demos", demo_worker, demo_verifier)):
            pipeline.register_worker(label, worker)
            pipeline.register_verifier(label, verifier)
        return {"ok": True, "labels": list(self.LABELS)}
