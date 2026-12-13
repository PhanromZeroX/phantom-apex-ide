"""Phantom City Gearbox — a torque multiplier for a small brain.

Kaream's idea (2026-12-05): a transmission's gear ratio
trades speed for pulling strength — a small engine moves a
heavy load in low gear, slower, in more pulls, but it
moves. Phantom is a small brain; his single-pass strength
is fixed. The Gearbox gears the LOAD: when a job is
heavier than one pass can lift, the hub breaks it into a
line of small pulls he can make — each one ticketed and
checked through the normal doorway — and couples the
results into the delivery. Design note: GEARBOX.md (the
staged-pull wording is frozen there).

What lives here:

  * weigh(spec) — a deterministic load weight from
    observable features (parts, deposits that must ride
    together, tool risk, prose bulk). Algorithmic only:
    the hub never learns.
  * available_power() / select_gear() — the ratio against
    the Dynamo's forecast, and the gear it selects:
    OVERDRIVE (the existing fast path), CRUISE (the
    standard stack), LOW (staged). The governor: inside
    geared dispatch a job with ratio < 1 is never
    dispatched unstaged.
  * plan_turn() / plan_prose() / plan_calls() — the
    decompositions. Errand plans are read off the Choice
    Guard's active desk (one pull per task clause, bound
    by the Guard's own designation arithmetic); prose
    plans from the driver's section list; job plans from
    a posted job's call list.
  * StagedSession — drives a plan: per-pull contexts in
    the frozen wording, per-pull registration with the
    Guard and the Foreman (with the stage ledger carried
    across pulls), and couple() assembling the delivery
    from the pulls' doorway results. A refused pull stops
    the run; later pulls are never sent.
  * downshift_offer() / attach_downshift() — the
    auto-downshift: a bounce on a LOW-geared desk carries
    the offer to re-drive the job staged (§4 of the note).
  * price() — gear pricing in the Districts' formula
    style; escrow and settlement stay the caller's
    existing business.
  * dispatch() / execute_calls() — the geared dispatch
    paths the hub's dispatch_job hook and external
    drivers call.

Purely additive (the binding condition): the doorway's
order and every existing check are untouched; gears
never remove a check — OVERDRIVE is today's fast path
byte for byte, and every staged pull walks the full
doorway. This module imports no hub at module level (the
hub imports it); hub functions are reached lazily where
a plan must be executed against the live doorway.
"""

import json
import math
import re
from datetime import datetime
from pathlib import Path

import choicerguard
import districts
import dynamo
import foreman
import relay

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "gearbox_ledger.jsonl"

GEARS = ("OVERDRIVE", "CRUISE", "LOW")
OVERDRIVE_MAX = 2        # weight at or below: the fast path
CRUISE_MAX = 6           # weight at or below (ratio >= 1): standard
PROSE_UNIT_CHARS = 240   # one prose unit of expected reply bulk

# Tool risk classes (the riskiest part sets the job's risk):
# read-only local work is free, prose is a light load, note
# and scratchpad writes carry state, external workshops
# spend the city's metered allowances and reach outside.
RISK_READ = 0
RISK_PROSE = 1
RISK_WRITE = 2
RISK_EXTERNAL = 3
_TOOL_RISK = {
    "get_time": 0, "get_date": 0, "calculate": 0,
    "list_files": 0, "read_text_file": 0, "read_note": 0,
    "list_notes": 0, "run_diagnostics": 0, "define_word": 0,
    "get_weather": 0, "wiki_lookup": 0, "music_lookup": 0,
    "remember_note": 2, "upstash_scratch": 2, "scale_image": 2,
    "tavily_search": 3, "firecrawl_fetch": 3,
    "neon_query": 3, "translate_text": 3,
}

# The Dynamo's ladder read as turn-scale power (GEARBOX.md
# §2). BLACK is no power at all; ORANGE is the baseload
# crawl. Stochastic quota never enters — the forecast
# already excludes it.
_LADDER_POWER = {"GREEN": 12, "YELLOW": 8, "RED": 5,
                 "ORANGE": 3, "BLACK": 0}

# The doorway refusal statuses that stop a staged job —
# the same blocked set hub.call_tool reads for its stage
# ledger: a doorway refusal means the errand never
# advanced, so the next pull must not be sent either.
_REFUSAL_STATUSES = {"unknown_ticket", "contract_violation",
                     "choice_guard_refusal", "treasury_block",
                     "registered_not_wired", "cookbook_refusal",
                     "foreman_refusal", "foreman_clarification",
                     "foreman_manifest", "empty_ticket_span"}


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _log(event, **fields):
    """Append one line to the Gearbox's ledger. Bookkeeping
    for the lesson builders; it never blocks a run."""
    try:
        entry = {"at": _now(), "event": event, **fields}
        with open(LEDGER_PATH, "a") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except Exception:
        pass


def ledger_entries():
    """The ledger's lines, parsed (tests and lesson builders)."""
    try:
        return [json.loads(line)
                for line in Path(LEDGER_PATH).read_text().splitlines()
                if line.strip()]
    except Exception:
        return []


# ------------------------------------------------------------- weighing

def tool_risk(tool):
    """A tool's risk class; an unlisted tool is read-class
    only when the registry says it is a live builtin —
    anything else is judged external (conservative)."""
    if tool in _TOOL_RISK:
        return _TOOL_RISK[tool]
    return RISK_EXTERNAL


def weigh(spec):
    """The deterministic load weight of a job (GEARBOX.md §1).

    spec: {"parts": int, "deposits_per_part": [int, ...]
    (or "deposits": int for a single part), "tools": [names],
    "prose_chars": int}. Every term is an observable of the
    job as presented — nothing is estimated from history.
    """
    parts = max(1, int(spec.get("parts") or 1))
    per_part = spec.get("deposits_per_part")
    if per_part is None:
        per_part = [int(spec.get("deposits") or 0)]
    together = max(per_part) if per_part else 0
    tools = spec.get("tools") or []
    risk = max((tool_risk(t) for t in tools), default=RISK_READ)
    if spec.get("prose") and not tools:
        risk = max(risk, RISK_PROSE)
    prose_units = 0
    chars = int(spec.get("prose_chars") or 0)
    if chars > 0:
        prose_units = max(0, math.ceil(chars / PROSE_UNIT_CHARS) - 1)
    weight = (1 + 3 * (parts - 1) + 2 * max(0, together - 1)
              + risk + prose_units)
    return {"weight": weight, "parts": parts,
            "deposits_together": together, "risk": risk,
            "prose_units": prose_units}


def available_power():
    """Turn-scale power from the Dynamo's forecast, and the
    forecast itself (GEARBOX.md §2)."""
    fc = dynamo.forecast()
    return _LADDER_POWER.get(fc["ladder"], 0), fc


def select_gear(weight, power=None):
    """The gear a weight selects at the power on hand.

    Returns {"gear", "weight", "power", "ratio"}. OVERDRIVE
    at weight <= 2 regardless of power (the fast path draws
    no staged machinery; its power discipline is the
    Dynamo's own grant business, as before). Above that,
    ratio < 1 downshifts to LOW — the governor — and
    weight >= 7 is LOW at any ratio.
    """
    if power is None:
        power, _fc = available_power()
    ratio = (power / weight) if weight else float("inf")
    if weight <= OVERDRIVE_MAX:
        gear = "OVERDRIVE"
    elif weight > CRUISE_MAX or ratio < 1:
        gear = "LOW"
    else:
        gear = "CRUISE"
    return {"gear": gear, "weight": weight, "power": power,
            "ratio": round(ratio, 4) if ratio != float("inf") else None}


def assess(spec):
    """Weigh a job spec and select its gear in one call."""
    w = weigh(spec)
    g = select_gear(w["weight"])
    return {**g, "weigh": w}


# ------------------------------------------------------------- pricing

def price(job, gear, pulls=None):
    """Price a job at a gear, in the Districts' formula
    style (GEARBOX.md §6).

    OVERDRIVE and CRUISE cost exactly districts.price(job).
    LOW re-prices over the staged pull count with the
    per-extra step raised by one (heavier gear, more
    Sparks), still clamped to the class band. The breakdown
    names the gear and the step it used.
    """
    base = districts.price(job)
    if not base["ok"] or gear != "LOW":
        if base["ok"]:
            base = {**base, "breakdown": {**base["breakdown"],
                                          "gear": gear}}
        return base
    spec = districts.PRICE_LIST[job["class"]]
    n = pulls if pulls is not None else len(job.get("calls") or [])
    lo, hi = spec["band"]
    step = spec["per_extra"] + 1
    extra = max(0, n - spec["included_calls"])
    raw = spec["base"] + extra * step
    total = max(lo, min(hi, raw))
    return {"ok": True, "price": total, "class": job["class"],
            "breakdown": {"base": spec["base"], "planned_calls": n,
                          "included_calls": spec["included_calls"],
                          "extra_calls": extra, "per_extra": step,
                          "band": [lo, hi], "clamped": total != raw,
                          "gear": "LOW"}}


# ------------------------------------------------- frozen wording

def pull_line(index, total, instruction, ticket):
    """The FROZEN pull line (GEARBOX.md). index is 0-based."""
    if index == 0:
        return (f"[gearbox: low gear, pull 1 of {total} — "
                f"this pull only: {instruction} {ticket}.]")
    return (f"[gearbox: low gear, pull {index + 1} of {total} "
            f"— now the other one: {instruction} {ticket}.]")


def done_line(index, total, tool, ticket):
    """The FROZEN done line for a completed pull (0-based)."""
    return (f"[gearbox: pull {index + 1} of {total} is done "
            f"— {tool} carried {ticket}.]")


def downshift_line(reason):
    """The FROZEN downshift line (GEARBOX.md §4)."""
    return (f"[gearbox: the single call was refused — "
            f"{reason} — so this job now runs in low gear.]")


def section_done_line(index, total):
    """The FROZEN done line for a prose pull (0-based): a
    section has no tool and no ticket to name."""
    return (f"[gearbox: section {index + 1} of {total} is "
            f"written.]")


def section_line(index, total, heading):
    """The FROZEN section line for a prose pull (0-based)."""
    return (f"[gearbox: low gear, pull {index + 1} of {total} "
            f"— this pull only: write section {index + 1} of "
            f"the answer: {heading}.]")


def couple_line(total):
    """The FROZEN coupling line (GEARBOX.md)."""
    return (f"[gearbox: all {total} pulls are done — the "
            f"whole job is finished; answer from the pull "
            f"results.]")


# ------------------------------------------------------------ planning

def _instruction(segment, code):
    """A pull's instruction: its task clause with the ticket
    removed, whitespace collapsed, sentence punctuation
    trimmed — 'fetch the page ⟦t⟧' -> 'fetch the page'."""
    text = segment.replace(f"⟦{code}⟧", " ") if code else segment
    text = relay.TICKET_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".:;—- ").strip()
    return text


def plan_turn(ticketed_text):
    """Plan an errand-shaped prepared turn from the Choice
    Guard's active desk (GEARBOX.md §3).

    One pull per task clause, in ask order; each clause is
    bound to the deposit it designates — the clause's own
    ticket, else the Guard's phrase match over the unused
    deposits, else presentation position. Returns the plan
    dict, or None when the turn is not errand-shaped or any
    clause cannot be bound to exactly one unused deposit
    (unstageable — never guessed).
    """
    desk = choicerguard._live_desk()
    if desk is None or not isinstance(ticketed_text, str):
        return None
    deposits = desk["deposits"]
    tasks = [t for t in desk["ask"].get("tasks") or []
             if t.get("tools")]
    if len(deposits) < 2 or len(tasks) < 2:
        return None
    segments = [s for s in choicerguard._split_segments(ticketed_text)
                if choicerguard._starts_with_verb(s)]
    if len(segments) != len(tasks):
        return None
    by_code = {d["code"]: d for d in deposits}
    used = set()
    pulls = []
    for idx, (task, segment) in enumerate(zip(tasks, segments)):
        dep = None
        if task.get("ticket"):
            dep = by_code.get(task["ticket"])
            if dep is not None and dep["code"] in used:
                dep = None
        if dep is None:
            dep = choicerguard._phrase_match(
                task["tokens"],
                [d for d in deposits if d["code"] not in used])
        if dep is None and idx < len(deposits) \
                and deposits[idx]["code"] not in used:
            dep = deposits[idx]
        if dep is None or dep["code"] in used:
            return None
        used.add(dep["code"])
        pulls.append({
            "index": idx, "verb": task.get("verb"),
            "tools": sorted(task["tools"]),
            "instruction": _instruction(segment, dep["code"]),
            "code": dep["code"], "ticket": dep["ticket"],
            "value": dep.get("value"),
            "designation": dep.get("designation", ""),
        })
    if used != {d["code"] for d in deposits}:
        return None     # a deposit no clause carries: unstageable
    spec = {"parts": len(pulls),
            "deposits_per_part": [1] * len(pulls),
            "tools": [t for p in pulls for t in p["tools"]]}
    return {"kind": "errand", "pulls": pulls,
            "assess": assess(spec), "text": ticketed_text}


def plan_prose(prompt, sections):
    """Plan a sectioned prose job (GEARBOX.md §3).

    sections: [{"heading": str, "codes": [deposit codes the
    section may cite]}]. The expected bulk is estimated from
    the headings' job as presented by the driver — the
    driver may pass "prose_chars" per section; without it
    each section counts as two prose units of bulk (a
    section is a paragraph-scale answer by construction).
    """
    if not sections or len(sections) < 2:
        return None
    pulls = []
    chars = 0
    for idx, section in enumerate(sections):
        chars += int(section.get("prose_chars")
                     or 2 * PROSE_UNIT_CHARS)
        pulls.append({"index": idx,
                      "heading": section["heading"],
                      "codes": list(section.get("codes") or [])})
    spec = {"parts": len(pulls), "deposits_per_part":
            [len(p["codes"]) for p in pulls],
            "tools": [], "prose": True, "prose_chars": chars}
    return {"kind": "prose", "pulls": pulls,
            "assess": assess(spec), "text": prompt}


def plan_calls(calls):
    """Plan a posted job's call list: one pull per call, in
    order. Always stageable at call granularity — the
    decomposition is the sequence itself."""
    if not calls or len(calls) < 2:
        return None
    pulls = []
    per_part = []
    for idx, call in enumerate(calls):
        codes = []
        for value in (call.get("args") or {}).values():
            if isinstance(value, str):
                codes.extend(relay.find_tickets(value))
        per_part.append(len(codes))
        pulls.append({"index": idx, "tool": call["tool"],
                      "args": call.get("args") or {},
                      "codes": codes})
    spec = {"parts": len(pulls), "deposits_per_part": per_part,
            "tools": [c["tool"] for c in calls]}
    return {"kind": "calls", "pulls": pulls,
            "assess": assess(spec)}


def assess_job(job):
    """Assess a posted job (dispatch_job's hook): weigh its
    call list and select the gear."""
    calls = job.get("calls") or []
    plan = plan_calls(calls)
    if plan is not None:
        return plan["assess"]
    spec = {"parts": max(1, len(calls)), "deposits_per_part": [0],
            "tools": [c.get("tool") for c in calls]}
    return assess(spec)


# ---------------------------------------------------- the staged session

class StagedSession:
    """Drive one plan, pull by pull (GEARBOX.md §3).

    The driver generates each pull's reply from prompt(i),
    walks it through the doorway itself (its own call
    parsing — the exam's doorway, production's loop), and
    reports the outcome to finish(). begin(i) registers
    the pull's context with the Guard and the Foreman and
    re-marks the completed pulls' deposits consumed, so
    the stage ledger binds every pull. couple() assembles
    the delivery from the recorded doorway results — or
    the clean refusal when a pull stopped the run.
    """

    def __init__(self, plan, from_bounce=None):
        self.plan = plan
        self.from_bounce = from_bounce  # the bounce's reason, if any
        self.done = []                  # completed pull records
        self.stopped = None             # the pull record that stopped

    def __len__(self):
        return len(self.plan["pulls"])

    def prompt(self, index):
        """The pull's full context, in the FROZEN assembly:
        the original ticketed turn, the downshift line
        (first pull after a bounce), the done lines in
        pull order, then the pull line."""
        pulls = self.plan["pulls"]
        lines = [self.plan["text"]]
        if index == 0 and self.from_bounce:
            lines.append(downshift_line(self.from_bounce))
        for rec in self.done:
            if self.plan["kind"] == "prose":
                lines.append(section_done_line(
                    rec["index"], len(pulls)))
            else:
                lines.append(done_line(rec["index"], len(pulls),
                                       rec["tool"], rec["ticket"]))
        pull = pulls[index]
        if self.plan["kind"] == "prose":
            lines.append(section_line(index, len(pulls),
                                      pull["heading"]))
        else:
            lines.append(pull_line(index, len(pulls),
                                   pull["instruction"],
                                   pull["ticket"]))
        return "\n".join(lines)

    def begin(self, index):
        """Register the pull's context and restore the stage
        ledger; returns the context text."""
        text = self.prompt(index)
        choicerguard.register_turn(text, {})
        foreman.register_turn(text, {})
        for rec in self.done:
            choicerguard.note_dispatched(
                rec["tool"], {"args": rec["ticket"]})
        return text

    def finish(self, index, tool, ticket, dispatched,
               result=None, text=None):
        """Record a pull's outcome. A pull the doorway
        refused (dispatched False) stops the run: later
        pulls are never begun."""
        rec = {"index": index, "tool": tool, "ticket": ticket,
               "dispatched": bool(dispatched), "result": result,
               "text": text}
        if dispatched:
            self.done.append(rec)
        elif self.stopped is None:
            self.stopped = rec
        _log("pull", kind=self.plan["kind"], index=index,
             tool=tool, dispatched=bool(dispatched))
        return rec

    def couple(self):
        """Assemble the delivery from the pulls' results —
        or the clean refusal when a pull stopped the run
        (GEARBOX.md §5). Never a partial delivery dressed
        as a whole one."""
        total = len(self.plan["pulls"])
        if self.stopped is not None:
            rec = self.stopped
            reason = ""
            if isinstance(rec.get("result"), dict):
                reason = rec["result"].get("error") or ""
            out = {"ok": False, "status": "gearbox_stopped",
                   "stopped_pull": rec["index"] + 1, "of": total,
                   "completed": len(self.done),
                   "error": (f"pull {rec['index'] + 1} of {total} "
                             f"was refused at the doorway"
                             + (f" ({reason})" if reason else "")
                             + "; the later pulls were not sent "
                             "and the job does not deliver in part")}
            _log("stopped", kind=self.plan["kind"],
                 pull=rec["index"] + 1, of=total)
            return out
        if len(self.done) != total:
            return {"ok": False, "status": "gearbox_incomplete",
                    "completed": len(self.done), "of": total,
                    "error": f"only {len(self.done)} of {total} "
                             "pulls have completed; the job "
                             "does not deliver in part"}
        if self.plan["kind"] == "prose":
            delivery = "\n\n".join(rec["text"] or ""
                                   for rec in self.done)
        else:
            delivery = [rec["result"] for rec in self.done]
        out = {"ok": True, "status": "gearbox_delivered",
               "pulls": self.done, "delivery": delivery,
               "couple_line": couple_line(total)}
        _log("delivered", kind=self.plan["kind"], pulls=total)
        return out


# ------------------------------------------------------- auto-downshift

def downshift_offer(refusal):
    """The auto-downshift offer for a bounced call
    (GEARBOX.md §4), or None.

    An offer exists only when the refusal is a doorway
    bounce on a call AND the active desk gears at LOW —
    a light desk's retry stays the Foreman's narrowed
    one, unchanged. The offer names the gear, the desk's
    pull count, and the frozen downshift line.
    """
    if not isinstance(refusal, dict) or refusal.get("ok"):
        return None
    if not refusal.get("tool"):
        return None     # a prose bounce: not a call's downshift
    desk = choicerguard._live_desk()
    if desk is None:
        return None
    deposits = desk["deposits"]
    tasks = [t for t in desk["ask"].get("tasks") or []
             if t.get("tools")]
    if len(deposits) < 2 or len(tasks) < 2:
        return None
    spec = {"parts": len(tasks),
            "deposits_per_part": [1] * len(tasks),
            "tools": [t for task in tasks for t in task["tools"]]}
    g = assess(spec)
    if g["gear"] != "LOW":
        return None
    reason = refusal.get("error") or refusal.get("status") or ""
    return {"gear": "LOW", "pulls": len(tasks),
            "weight": g["weight"], "ratio": g["ratio"],
            "line": downshift_line(reason)}


def attach_downshift(refusal):
    """Attach the downshift offer to a refusal dict, in
    place (hub._dispatch's additive hook). Returns the
    refusal, with "downshift" added only when an offer
    exists."""
    try:
        offer = downshift_offer(refusal)
        if offer is not None:
            refusal["downshift"] = offer
    except Exception:
        pass
    return refusal


def accept_downshift(ticketed_text):
    """Accept a downshift offer: close the Foreman's
    pending retry as answered-by-downshift and build the
    staged session for the job, from pull 1. Returns the
    session, or None when the turn cannot be staged."""
    plan = plan_turn(ticketed_text)
    if plan is None:
        return None
    pending = None
    try:
        pending = foreman.note_downshift_accepted()
    except Exception:
        pass
    reason = (pending or {}).get("reason") or ""
    _log("downshift_accepted", pulls=len(plan["pulls"]))
    return StagedSession(plan, from_bounce=reason or None)


# ------------------------------------------------------ geared dispatch

def is_refusal(result):
    """A doorway refusal: the call never advanced (the
    hub's blocked set). A tool that ran and failed
    honestly is not a refusal — the errand advanced."""
    if not isinstance(result, dict):
        return False
    if result.get("ok"):
        return False
    return (result.get("status") in _REFUSAL_STATUSES
            or "denied" in result or "gate" in result)


def execute_calls(calls, dispatch):
    """Run a planned call list one pull at a time
    (dispatch_job's staged path). dispatch(call) walks one
    call through the doorway. A refused pull stops the
    job: later pulls are never sent, and their result
    slots carry the gearbox_not_sent stub, so the
    caller's verification reads the same shape as an
    unstaged run."""
    results = []
    stopped = None
    for call in calls:
        if stopped is not None:
            results.append({
                "ok": False, "status": "gearbox_not_sent",
                "tool": call["tool"],
                "error": "an earlier pull was refused at the "
                         "doorway, so this pull was not sent "
                         "(Gearbox low gear: a stopped job "
                         "never delivers in part)"})
            continue
        result = dispatch(call)
        results.append(result)
        if is_refusal(result):
            stopped = result
    return results


def dispatch(spec, drive_pull):
    """Geared dispatch of a turn-level job (GEARBOX.md §2).

    spec: {"text": the raw turn, "kind": "errand"} — the
    errand form; the turn is ticketed by hub.prepare_turn
    here, as at any doorway. drive_pull(session, index)
    drives one pull (generate + doorway) and returns the
    session's finish() record for it. The governor binds
    ratio < 1 the job runs staged or not at all; a heavy
    job (LOW) always runs staged; a CRUISE/OVERDRIVE job
    is handed back unstaged for the caller to drive as
    today ({"gear": ..., "staged": False}).
    """
    import hub  # lazy: the doorway's turn-prep registers the desk

    ticketed, _mapping = hub.prepare_turn(spec.get("text") or "")
    plan = plan_turn(ticketed)
    if plan is not None:
        assessed = plan["assess"]
    else:
        desk = choicerguard._live_desk()
        if desk is not None:
            tasks = [t for t in desk["ask"].get("tasks") or []
                     if t.get("tools")]
            assessed = assess({
                "parts": max(1, len(tasks)),
                "deposits_per_part": [len(desk["deposits"])],
                "tools": [t for task in tasks
                          for t in task["tools"]]})
        else:
            assessed = assess({"parts": 1, "deposits": 0,
                               "tools": []})
    gear = assessed["gear"]
    if gear != "LOW" and assessed["ratio"] is not None \
            and assessed["ratio"] >= 1:
        return {"ok": True, "gear": gear, "staged": False,
                "assess": assessed}
    if plan is None:
        return {"ok": False, "status": "gearbox_refused",
                "gear": gear, "assess": assessed,
                "error": "this job cannot run unstaged (weight "
                         f"{assessed['weight']}, power "
                         f"{assessed['power']}, ratio "
                         f"{assessed['ratio']}) and cannot be "
                         "staged — no clause binds to exactly "
                         "one deposit — so it is not dispatched"}
    session = StagedSession(plan)
    for pull in plan["pulls"]:
        drive_pull(session, pull["index"])
        if session.stopped is not None:
            break
    out = session.couple()
    out["gear"] = "LOW"
    out["staged"] = True
    out["assess"] = assessed
    return out


if __name__ == "__main__":
    print(assess({"parts": 2, "deposits_per_part": [1, 1],
                  "tools": ["firecrawl_fetch", "upstash_scratch"]}))
    print(price({"class": "multi_tool", "calls": [{}, {}]}, "LOW",
                pulls=2))
