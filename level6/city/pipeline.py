"""Phantom City Ticket Pipeline — Stage 1 of the hub big upgrade.

Kaream's ruling (2026-12-11): the hub gets a real multi-stage
pipeline, and every job in the city travels the same road:

    Intake -> Ticket -> Price -> Dispatch -> Execute
           -> Verify -> Learn

This module is that road. It is equipment, not a citizen: it
never speaks, never decides what work is worth doing, and never
invents a result. It carries a ticket (label + cargo, per city
law — no value rides in raw words), holds the price in Sparks
escrow before work starts, hands the cargo to a registered
worker, lets a registered verifier judge the result, settles
the escrow on that judgment, and writes the grade to a Learn
ledger the Factory's lesson press (Stage 2) can consume.

City law baked in, not bolted on:

  * Sparks escrow at pricing, paid on verified delivery,
    refunded on failed verification (sparks.py A3). Owner jobs
    carry no citizen payer, so their price is AUTHORIZED at
    pricing and the authorization clears at settlement; the E1
    mint that pays owner work stays the hub's act, not this
    module's — the pipeline never mints.
  * No self-dealing (A2): a worker cannot be its own payer.
  * NO BAD HABITS: a Learn row is only marked lesson-eligible
    when verification actually ran and produced a grade. Intake
    rejections and pricing failures are recorded for the books
    but flagged ineligible — unverified material never trains.
  * Stage order is enforced: a ticket cannot skip a stage.
    The one exception is failure routing — a rejected intake,
    an unpayable price, or a failed verification routes the
    ticket straight to Learn with a failure code, so every
    ticket that enters the road leaves a grade behind.

Workers and verifiers are plain callables registered by label:

    worker(cargo)            -> result (any JSON-shaped value)
    verifier(result, cargo)  -> bool
                              | (passed, grade, failure_code)

A label with no registered worker can still be dispatched to a
named worker, but Execute then fails honestly with
``no_worker_registered`` instead of pretending work happened.
A label with no registered verifier fails Verify with
``no_verifier_registered`` — unverified work is never paid.
"""

import json
import uuid
from datetime import datetime
from pathlib import Path

import sparks

HERE = Path(__file__).resolve().parent
LEARN_LEDGER_PATH = HERE / "pipeline_learn_ledger.jsonl"

STAGES = (
    "intake",
    "ticket",
    "price",
    "dispatch",
    "execute",
    "verify",
    "learn",
)

# The failure codes a ticket can carry into Learn. Closed list:
# the lesson press keys its lessons off these, so a new code is
# a deliberate addition here, never a free-form string.
FAILURE_CODES = (
    "bad_intake",
    "insufficient_sparks",
    "self_dealing",
    "no_worker_registered",
    "worker_error",
    "no_verifier_registered",
    "verify_failed",
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _refusal(status, error, **extra):
    result = {"ok": False, "status": status, "error": error}
    result.update(extra)
    return result


class Pipeline:
    """One ticket road. Holds tickets in memory; grades persist.

    ``learn_ledger_path`` is where Learn rows land (JSONL, one
    row per settled ticket). ``sparks_module`` is injectable so
    tests can point the Sparks ledger at a temp file; in the
    city it is the real sparks.py, caps and all.
    """

    def __init__(self, learn_ledger_path=None, sparks_module=None):
        self.learn_ledger_path = Path(learn_ledger_path or LEARN_LEDGER_PATH)
        self.sparks = sparks_module or sparks
        self.tickets = {}
        self.workers = {}
        self.verifiers = {}

    # ------------------------------------------------ registration

    def register_worker(self, label, worker):
        """Register the callable that executes tickets of a label."""
        self.workers[label] = worker
        return {"ok": True, "label": label, "registered": "worker"}

    def register_verifier(self, label, verifier):
        """Register the callable that judges tickets of a label."""
        self.verifiers[label] = verifier
        return {"ok": True, "label": label, "registered": "verifier"}

    # ------------------------------------------------ stage helpers

    def _get(self, ticket_id):
        ticket = self.tickets.get(ticket_id)
        if ticket is None:
            return None, _refusal(
                "unknown_ticket",
                f"no ticket {ticket_id} rides this pipeline",
                ticket_id=ticket_id)
        return ticket, None

    def _expect_stage(self, ticket, stage):
        if ticket["stage"] != stage:
            return _refusal(
                "stage_order",
                f"ticket {ticket['ticket_id']} stands at "
                f"{ticket['stage']}; {stage} cannot run out of order "
                f"(the road is {' -> '.join(STAGES)})",
                ticket_id=ticket["ticket_id"], stage=ticket["stage"])
        return None

    def _advance(self, ticket, stage, note=None):
        ticket["stage"] = stage
        ticket["history"].append(
            {"stage": stage, "at": _now(), "note": note})

    def _fail_to_learn(self, ticket, failure_code, note):
        """Route a failed ticket to Learn with its failure code."""
        ticket["outcome"] = "failed"
        ticket["failure_code"] = failure_code
        if ticket["grade"] is None:
            ticket["grade"] = 0.0
        self._advance(ticket, "learn", note=note)
        return self._write_learn_row(ticket)

    # ------------------------------------------------ 1. Intake

    def intake(self, requester, label, cargo, price=0):
        """Take a job request in, or refuse it at the door.

        A good intake is a named requester, a non-empty label,
        dict cargo (the ticket carries label + cargo), and a
        non-negative whole-Spark price. Anything else is refused
        with ``bad_intake`` and still leaves a Learn row — the
        books remember every knock on the door, flagged
        lesson-ineligible because nothing was ever verified.
        """
        ticket = {
            "ticket_id": "pipe-" + uuid.uuid4().hex[:12],
            "requester": requester,
            "label": label,
            "cargo": cargo,
            "price": price,
            "worker": None,
            "result": None,
            "grade": None,
            "outcome": None,
            "failure_code": None,
            "verified": False,
            "funding": None,
            "stage": "intake",
            "history": [{"stage": "intake", "at": _now(), "note": None}],
        }
        self.tickets[ticket["ticket_id"]] = ticket

        problem = None
        if not isinstance(requester, str) or not requester.strip():
            problem = "a job needs a named requester"
        elif not isinstance(label, str) or not label.strip():
            problem = "a ticket needs a non-empty label"
        elif not isinstance(cargo, dict):
            problem = "cargo rides as a dict on the ticket, never loose words"
        elif not isinstance(price, int) or isinstance(price, bool) or price < 0:
            problem = "price is a non-negative whole number of Sparks"

        if problem:
            row = self._fail_to_learn(ticket, "bad_intake", problem)
            return _refusal("bad_intake", problem,
                            ticket_id=ticket["ticket_id"], learn=row)

        return {"ok": True, "ticket_id": ticket["ticket_id"],
                "stage": ticket["stage"]}

    # ------------------------------------------------ 2. Ticket

    def issue_ticket(self, ticket_id):
        """Stamp the intake into a ticket ready for pricing."""
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "intake")
        if err:
            return err
        self._advance(ticket, "ticket",
                      note=f"label={ticket['label']} price={ticket['price']}")
        return {"ok": True, "ticket_id": ticket_id, "stage": "ticket"}

    # ------------------------------------------------ 3. Price

    def price(self, ticket_id):
        """Hold the price before work starts (Sparks A3).

        Citizen-paid jobs escrow requester -> escrow. Owner jobs
        authorize instead (no balance moves; the hub's E1 mint
        pays on verified completion, outside this module). A
        free job (price 0) needs no funding key. An unpayable
        price routes to Learn as ``insufficient_sparks`` — work
        never starts on money that is not held.
        """
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "ticket")
        if err:
            return err

        amount = ticket["price"]
        if amount == 0:
            ticket["funding"] = "free"
        elif ticket["requester"] == "owner":
            held = self.sparks.authorize(ticket_id, amount)
            if not held["ok"]:
                row = self._fail_to_learn(
                    ticket, "insufficient_sparks", held.get("error"))
                return _refusal(held["status"], held.get("error"),
                                ticket_id=ticket_id, learn=row)
            ticket["funding"] = "authorized"
        else:
            held = self.sparks.escrow_hold(
                ticket_id, ticket["requester"], amount)
            if not held["ok"]:
                code = ("insufficient_sparks"
                        if held["status"] == "insufficient_sparks"
                        else held["status"])
                row = self._fail_to_learn(ticket, code, held.get("error"))
                return _refusal(held["status"], held.get("error"),
                                ticket_id=ticket_id, learn=row)
            ticket["funding"] = "escrow"

        self._advance(ticket, "price",
                      note=f"{amount} Sparks, funding={ticket['funding']}")
        return {"ok": True, "ticket_id": ticket_id, "stage": "price",
                "funding": ticket["funding"], "price": amount}

    # ------------------------------------------------ 4. Dispatch

    def dispatch(self, ticket_id, worker=None):
        """Assign the ticket to a worker.

        The worker defaults to the label itself (the registered
        worker for that label); a named worker may be given for
        citizen-to-citizen jobs. A paid ticket cannot dispatch
        back to its own payer — that is self-dealing (A2), and
        the escrow is refunded on the spot.
        """
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "price")
        if err:
            return err

        ticket["worker"] = worker or ticket["label"]
        if ticket["price"] > 0 and ticket["worker"] == ticket["requester"]:
            self._settle_refund(ticket)
            row = self._fail_to_learn(
                ticket, "self_dealing",
                "a paid ticket cannot dispatch to its own payer")
            return _refusal("self_dealing",
                            "a paid ticket cannot dispatch to its own payer",
                            ticket_id=ticket_id, learn=row)

        self._advance(ticket, "dispatch", note=f"worker={ticket['worker']}")
        return {"ok": True, "ticket_id": ticket_id, "stage": "dispatch",
                "worker": ticket["worker"]}

    # ------------------------------------------------ 5. Execute

    def execute(self, ticket_id):
        """Run the registered worker on the ticket's cargo.

        No registered worker, or a worker that raises, fails the
        ticket honestly: escrow refunds, Learn records the code.
        The pipeline never fabricates a result to fill the gap.
        """
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "dispatch")
        if err:
            return err

        worker = self.workers.get(ticket["label"])
        if worker is None:
            self._settle_refund(ticket)
            row = self._fail_to_learn(
                ticket, "no_worker_registered",
                f"no worker registered for label {ticket['label']}")
            return _refusal("no_worker_registered",
                            f"no worker registered for label "
                            f"{ticket['label']}",
                            ticket_id=ticket_id, learn=row)

        try:
            ticket["result"] = worker(ticket["cargo"])
        except Exception as exc:  # worker failure is data, not a crash
            self._settle_refund(ticket)
            row = self._fail_to_learn(
                ticket, "worker_error", f"{type(exc).__name__}: {exc}")
            return _refusal("worker_error",
                            f"worker for {ticket['label']} raised "
                            f"{type(exc).__name__}: {exc}",
                            ticket_id=ticket_id, learn=row)

        self._advance(ticket, "execute")
        return {"ok": True, "ticket_id": ticket_id, "stage": "execute",
                "result": ticket["result"]}

    # ------------------------------------------------ 6. Verify

    def verify(self, ticket_id):
        """Judge the result and settle the escrow on the judgment.

        Pass: escrow releases to the worker (owner authorizations
        clear; the hub mints). Fail: escrow refunds to the payer
        and the ticket routes to Learn with its failure code. No
        registered verifier means no judgment exists, so the
        work is unpaid and refunded — unverified never pays.
        """
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "execute")
        if err:
            return err

        verifier = self.verifiers.get(ticket["label"])
        if verifier is None:
            self._settle_refund(ticket)
            row = self._fail_to_learn(
                ticket, "no_verifier_registered",
                f"no verifier registered for label {ticket['label']}; "
                "unverified work is never paid")
            return _refusal("no_verifier_registered",
                            f"no verifier registered for label "
                            f"{ticket['label']}",
                            ticket_id=ticket_id, learn=row)

        verdict = verifier(ticket["result"], ticket["cargo"])
        if isinstance(verdict, tuple):
            passed, grade, failure_code = verdict
        else:
            passed, grade, failure_code = bool(verdict), None, None

        ticket["verified"] = True
        ticket["grade"] = float(grade) if grade is not None else (
            1.0 if passed else 0.0)
        self._advance(ticket, "verify",
                      note=f"passed={passed} grade={ticket['grade']}")

        if passed:
            settled = self._settle_pay(ticket)
            ticket["outcome"] = "completed"
            return {"ok": True, "ticket_id": ticket_id, "stage": "verify",
                    "passed": True, "grade": ticket["grade"],
                    "settled": settled}

        self._settle_refund(ticket)
        row = self._fail_to_learn(
            ticket, failure_code or "verify_failed",
            f"verification failed, grade={ticket['grade']}")
        return _refusal("verify_failed",
                        f"verification failed for {ticket['label']}",
                        ticket_id=ticket_id, grade=ticket["grade"],
                        learn=row)

    # ------------------------------------------------ 7. Learn

    def learn(self, ticket_id):
        """Close a verified ticket by writing its Learn row.

        Failed tickets already routed here by their failure path;
        this stage is the clean exit for completed work. The row
        is the Factory lesson press's food: label, grade, failure
        code, and whether the material is lesson-eligible.
        """
        ticket, err = self._get(ticket_id)
        if err:
            return err
        err = self._expect_stage(ticket, "verify")
        if err:
            return err
        self._advance(ticket, "learn")
        row = self._write_learn_row(ticket)
        return {"ok": True, "ticket_id": ticket_id, "stage": "learn",
                "learn": row}

    def _write_learn_row(self, ticket):
        row = {
            "at": _now(),
            "ticket_id": ticket["ticket_id"],
            "label": ticket["label"],
            "requester": ticket["requester"],
            "worker": ticket["worker"],
            "price": ticket["price"],
            "funding": ticket["funding"],
            "outcome": ticket["outcome"],
            "grade": ticket["grade"],
            "failure_code": ticket["failure_code"],
            # NO BAD HABITS: only verified material may train.
            "lesson_eligible": bool(ticket["verified"]),
            "history": [step["stage"] for step in ticket["history"]],
        }
        self.learn_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.learn_ledger_path.open("a") as handle:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
        return row

    # ------------------------------------------------ settlement

    def _settle_pay(self, ticket):
        if ticket["funding"] == "escrow":
            return self.sparks.escrow_release(
                ticket["ticket_id"], ticket["worker"])
        if ticket["funding"] == "authorized":
            return self.sparks.clear_authorization(ticket["ticket_id"])
        return {"ok": True, "paid": 0, "funding": "free"}

    def _settle_refund(self, ticket):
        if ticket["funding"] == "escrow":
            return self.sparks.escrow_refund(ticket["ticket_id"])
        if ticket["funding"] == "authorized":
            return self.sparks.clear_authorization(ticket["ticket_id"])
        return {"ok": True, "refunded": 0, "funding": "free"}

    # ------------------------------------------------ the whole road

    def run(self, requester, label, cargo, price=0, worker=None):
        """Walk one job down the whole road, stage by stage.

        Returns the first refusal met (the ticket has already
        routed to Learn by then), or the Learn result on success.
        """
        step = self.intake(requester, label, cargo, price=price)
        if not step["ok"]:
            return step
        ticket_id = step["ticket_id"]
        for stage_call in (
            lambda: self.issue_ticket(ticket_id),
            lambda: self.price(ticket_id),
            lambda: self.dispatch(ticket_id, worker=worker),
            lambda: self.execute(ticket_id),
            lambda: self.verify(ticket_id),
            lambda: self.learn(ticket_id),
        ):
            step = stage_call()
            if not step["ok"]:
                return step
        ticket = self.tickets[ticket_id]
        return {"ok": True, "ticket_id": ticket_id,
                "outcome": ticket["outcome"], "grade": ticket["grade"],
                "result": ticket["result"], "learn": step["learn"]}
