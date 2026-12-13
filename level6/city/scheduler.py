"""Phantom City citizen scheduler (Flagship 1, W2).

The hub is the city's government (W-P2): citizens do not pick
their own work — this scheduler plans each citizen's day as
blocks (work / practice / consolidation / idle / rest), moves
them between districts, and assigns posted jobs. A citizen is
in exactly one district at a time, and the block they are in is
their current context.

Assignment rule: among the citizens the router admits to a
job's district and class, the job goes to the best Standing in
that class (the Ledger Hall's book, sparks.standing); ties go
to the citizen carrying the fewest active jobs, then to name
order — deterministic, so a day's plan can be replayed and
audited. Standing is the scheduler's signal: routing quality
rises as verified history replaces round-robin.

Rest is a meter, not a currency (E7): work draws a citizen's
capacity down, rest restores it, and a citizen too drawn down
to take a job is scheduled rest instead — rest cannot be sold,
converted, or farmed into Sparks.

Owner preemption: owner messages preempt Phantom only. An
owner job interrupts Phantom's current deferrable block
(practice / idle / consolidation) and takes his place; amigos
are never preempted — their blocks run to their planned end.
"""

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE_PATH = HERE / "scheduler_state.json"

BLOCK_KINDS = ("work", "practice", "consolidation", "idle", "rest")
DEFERRABLE = ("practice", "idle", "consolidation")
WORK_DRAW = 0.25       # capacity spent per work assignment
PRACTICE_DRAW = 0.10   # capacity spent per practice block

# The default day loop (design §"A citizen's day"), as blocks:
# (start, kind, district) — work blocks take their district from
# the job assigned into them; the rest are fixed by kind.
DAY_TEMPLATE = (
    ("06:00", "consolidation", "dormitory"),
    ("07:00", "work", None),
    ("11:00", "practice", "schoolhouse"),
    ("13:00", "work", None),
    ("16:00", "idle", "dormitory"),
    ("17:00", "consolidation", "dormitory"),
    ("21:00", "rest", "dormitory"),
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _empty():
    return {
        "about": "Phantom City scheduler state: per-citizen day "
                 "plans, current blocks, and rest capacity. "
                 "Written by scheduler.py only.",
        "days": {},
        "current": {},
        "capacity": {},
        "active_jobs": {},
    }


def _load():
    if not STATE_PATH.exists():
        data = _empty()
        _save(data)
        return data
    return json.loads(STATE_PATH.read_text())


def _save(data):
    STATE_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def plan_day(citizen, date=None):
    """Lay out a citizen's day from the template; returns the blocks."""
    import districts  # lazy: profiles live in the districts module

    profile = districts.citizens().get(citizen)
    if profile is None:
        return {"ok": False, "status": "unknown_citizen", "citizen": citizen}
    date = date or datetime.now().strftime("%Y-%m-%d")
    blocks = [
        {"start": start, "kind": kind,
         "district": district or profile["home_district"], "job_id": None}
        for start, kind, district in DAY_TEMPLATE
    ]
    data = _load()
    data["days"].setdefault(citizen, {})[date] = blocks
    data["capacity"].setdefault(citizen, 1.0)
    _save(data)
    return {"ok": True, "citizen": citizen, "date": date, "blocks": blocks}


def current(citizen):
    """A citizen's current block (district + kind + job), or None."""
    cur = _load()["current"].get(citizen)
    return dict(cur) if cur else None


def capacity(citizen):
    return _load()["capacity"].get(citizen, 1.0)


def set_current(citizen, district, kind, job_id=None, at=None):
    data = _load()
    data["current"][citizen] = {"district": district, "kind": kind,
                                "job_id": job_id, "since": at or _now()}
    _save(data)
    return dict(data["current"][citizen])


def rest(citizen, at=None):
    """Send a citizen to rest: capacity restored, block set to rest.

    Rest accrues on the citizen's own meter (E7) — it restores
    job capacity and converts to nothing else.
    """
    data = _load()
    data["capacity"][citizen] = 1.0
    data["current"][citizen] = {"district": "dormitory", "kind": "rest",
                                "job_id": None, "since": at or _now()}
    _save(data)
    return {"ok": True, "citizen": citizen, "capacity": 1.0}


def eligible(job):
    """Citizens the router admits to this job, best Standing first.

    Returns [{citizen, standing, active_jobs, route}] sorted by
    (standing desc, active jobs asc, citizen id) — a citizen
    with no attempts (score None) sorts as 0.0: no reputation
    is not a bad reputation, but a proven one wins the job.
    """
    import districts
    import sparks

    out = []
    for citizen_id in districts.citizens():
        routed = districts.route({**job, "citizen": citizen_id})
        if not routed["ok"]:
            continue
        s = sparks.standing(citizen_id, job["class"])
        data = _load()
        out.append({
            "citizen": citizen_id,
            "standing": s["score"],
            "attempts": s["attempts"],
            "active_jobs": len(data["active_jobs"].get(citizen_id, [])),
            "route": routed,
        })
    out.sort(key=lambda e: (-(e["standing"] or 0.0), e["active_jobs"], e["citizen"]))
    return out


def assign(job, only=None, at=None):
    """Assign a posted job to its best-eligible citizen.

    Sets the citizen's current block to the work and draws
    their capacity. A citizen whose capacity cannot cover the
    draw is rested instead and the next citizen is tried; if
    nobody can take it, the refusal says why. `only` restricts
    the assignment to one named citizen (a job posted for a
    specific worker still walks the same eligibility path).
    """
    candidates = eligible(job)
    if only is not None:
        candidates = [c for c in candidates if c["citizen"] == only]
    if not candidates:
        return {"ok": False, "status": "no_eligible_citizen",
                "job_id": job.get("id"), "class": job.get("class"),
                "error": "no citizen's profile admits them to this job's "
                         "district and class"}
    data = _load()
    for cand in candidates:
        citizen = cand["citizen"]
        cap = data["capacity"].get(citizen, 1.0)
        if cap < WORK_DRAW:
            rest(citizen, at=at)
            continue
        data = _load()
        data["capacity"][citizen] = round(cap - WORK_DRAW, 4)
        data["active_jobs"].setdefault(citizen, []).append(job.get("id"))
        data["current"][citizen] = {
            "district": cand["route"]["district"], "kind": "work",
            "job_id": job.get("id"), "since": at or _now(),
        }
        _save(data)
        return {"ok": True, "citizen": citizen, "route": cand["route"],
                "standing": cand["standing"], "capacity": data["capacity"][citizen]}
    return {"ok": False, "status": "all_citizens_rested",
            "job_id": job.get("id"),
            "error": "every eligible citizen is too drawn down to work; "
                     "they have been scheduled rest instead"}


def complete(job_id, at=None):
    """Mark a citizen's active job done; their block goes idle."""
    data = _load()
    for citizen, jobs in data["active_jobs"].items():
        if job_id in jobs:
            jobs.remove(job_id)
            cur = data["current"].get(citizen)
            if cur and cur.get("job_id") == job_id:
                data["current"][citizen] = {
                    "district": cur["district"], "kind": "idle",
                    "job_id": None, "since": at or _now(),
                }
            _save(data)
            return {"ok": True, "citizen": citizen, "job_id": job_id}
    return {"ok": False, "status": "job_not_active", "job_id": job_id}


def owner_preempt(job, at=None):
    """An owner job takes Phantom's place; amigos are never preempted.

    The owner outranks everything Phantom is doing: the owner
    job becomes his current block either way, and when the
    block it replaced was a deferrable one (practice / idle /
    consolidation), that block is returned as interrupted so
    the day can be re-planned around the interruption. Only
    Phantom's block is ever touched by this function.
    """
    data = _load()
    cur = data["current"].get("phantom")
    interrupted = None
    if cur and cur["kind"] in DEFERRABLE:
        interrupted = dict(cur)
    data["current"]["phantom"] = {
        "district": job.get("district") or "gate_plaza", "kind": "work",
        "job_id": job.get("id"), "since": at or _now(),
    }
    data["active_jobs"].setdefault("phantom", []).append(job.get("id"))
    data["capacity"]["phantom"] = round(
        max(0.0, data["capacity"].get("phantom", 1.0) - WORK_DRAW), 4)
    _save(data)
    return {"ok": True, "citizen": "phantom", "preempted": interrupted,
            "job_id": job.get("id")}


if __name__ == "__main__":
    print(plan_day("phantom"))
    print(assign({"id": "job-demo", "class": "calculate",
                  "calls": [{"tool": "calculate", "args": {}}]}))
