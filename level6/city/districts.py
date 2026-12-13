"""Phantom City — the Seven Districts (Flagship 1, W1–W2).

Districts are routing contexts, not scenery (W-P1): a district
is a named bundle of {allowed tools, note shelves, job classes}
— the registry's "districts" section is that data, and this
module is the machinery that enforces it. A citizen is in
exactly one district at a time; the hub's scheduler moves them;
entering a district is the hub loading that bundle as the
citizen's context.

This module holds three things:

  * Permission profiles (the registry's "citizens" section):
    which districts a citizen may enter, whether they hold the
    owner channel (Phantom alone, W-P3), and whether their role
    is senior. Tier-2 job classes are gated: senior roles carry
    access; everyone else earns it through Standing — verified
    successes / attempts in that class, at 0.5 or better over
    at least 2 attempts (sparks.standing). Standing gates
    access; Sparks gate volume (A6).

  * The task router: route(job) resolves a job to its district
    (the class's home district, unless the job names another
    district that also hosts the class), checks the citizen's
    profile against the district and the class tier, checks
    every planned tool against the district bundle, and prices
    the job by formula. Any failure is an honest refusal naming
    the failed check.

  * The job board: jobs are posted here first (the board lives
    at the Gate, per W1), with their route and price attached.
    Posting a funded job whose requester and worker are the
    same citizen is self-dealing and refused (A2). The board
    records state transitions; the hub's dispatch_job drives
    them.

Prices are owner law (A7): PRICE_LIST below is the owner's
price list — base per job class, the tool calls included in
the base, the per-extra-call step, and the class band the
formula clamps to. Citizens never set mint prices; a Market
micro-job's posted price is the one exception the design
allows, and even it is clamped to its band.
"""

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOARD_PATH = HERE / "districts_board.json"

# ------------------------------------------------------------ price list
# Owner law (A7). price = clamp(base + max(0, calls - included)
# * per_extra, band). Class starting values are the design's:
# fetch 4, calculate-with-check 3, multi-tool 8-15.
PRICE_LIST = {
    "fetch":       {"base": 4, "included_calls": 1, "per_extra": 1, "band": (3, 6),  "tier": 1, "district": "gate_plaza"},
    "search":      {"base": 4, "included_calls": 1, "per_extra": 1, "band": (3, 6),  "tier": 1, "district": "gate_plaza"},
    "lookup":      {"base": 2, "included_calls": 1, "per_extra": 1, "band": (1, 4),  "tier": 1, "district": "library"},
    "file_note":   {"base": 2, "included_calls": 1, "per_extra": 1, "band": (1, 4),  "tier": 1, "district": "library"},
    "recall":      {"base": 2, "included_calls": 1, "per_extra": 1, "band": (1, 4),  "tier": 1, "district": "library"},
    "calculate":   {"base": 3, "included_calls": 1, "per_extra": 1, "band": (2, 5),  "tier": 1, "district": "workshop"},
    "diagnostics": {"base": 5, "included_calls": 1, "per_extra": 1, "band": (4, 8),  "tier": 2, "district": "workshop"},
    "multi_tool":  {"base": 8, "included_calls": 2, "per_extra": 1, "band": (8, 15), "tier": 2, "district": "workshop"},
    "ledger_work": {"base": 2, "included_calls": 1, "per_extra": 0, "band": (2, 2),  "tier": 2, "district": "ledger_hall"},
    "clinic":      {"base": 2, "included_calls": 1, "per_extra": 0, "band": (2, 2),  "tier": 2, "district": "ledger_hall"},
    "micro_job":   {"base": 0, "included_calls": 0, "per_extra": 0, "band": (1, 10), "tier": 1, "district": "market"},
    "practice":    {"base": 0, "included_calls": 0, "per_extra": 0, "band": (0, 0),  "tier": 1, "district": "schoolhouse"},
    "exam":        {"base": 0, "included_calls": 0, "per_extra": 0, "band": (0, 0),  "tier": 1, "district": "schoolhouse"},
    "rest":        {"base": 0, "included_calls": 0, "per_extra": 0, "band": (0, 0),  "tier": 1, "district": "dormitory"},
    "commons":     {"base": 0, "included_calls": 0, "per_extra": 0, "band": (0, 0),  "tier": 1, "district": "dormitory"},
}

STANDING_GATE_SCORE = 0.5    # tier-2 access by Standing (A6)
STANDING_GATE_ATTEMPTS = 2


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _registry():
    return json.loads((HERE / "registry.json").read_text())


def districts():
    """The seven district bundles, from the registry."""
    return {d["id"]: d for d in _registry()["districts"]["list"]}


def citizens():
    """The citizen permission profiles, from the registry."""
    return {c["id"]: c for c in _registry()["citizens"]["list"]}


def district_of(job_class):
    spec = PRICE_LIST.get(job_class)
    return spec["district"] if spec else None


def price(job):
    """Price a job by the owner's formula; returns the breakdown.

    price = clamp(base + max(0, planned_calls - included_calls)
    * per_extra, band_lo, band_hi). A micro_job carries its
    requester's posted price instead of a formula base — the
    design's one citizen-priced class — still clamped to band.
    """
    job_class = job.get("class")
    spec = PRICE_LIST.get(job_class)
    if spec is None:
        return {"ok": False, "status": "unknown_class", "class": job_class,
                "error": f"no job class {job_class!r} on the owner's price list"}
    calls = job.get("calls") or []
    n_calls = len(calls) if isinstance(calls, list) else int(job.get("planned_calls", 0))
    lo, hi = spec["band"]
    if job_class == "micro_job":
        posted = int(job.get("posted_price") or 0)
        total = max(lo, min(hi, posted))
        return {"ok": True, "price": total, "class": job_class,
                "breakdown": {"posted": posted, "band": [lo, hi],
                              "clamped": total != posted}}
    extra = max(0, n_calls - spec["included_calls"])
    raw = spec["base"] + extra * spec["per_extra"]
    total = max(lo, min(hi, raw))
    return {"ok": True, "price": total, "class": job_class,
            "breakdown": {"base": spec["base"], "planned_calls": n_calls,
                          "included_calls": spec["included_calls"],
                          "extra_calls": extra, "per_extra": spec["per_extra"],
                          "band": [lo, hi], "clamped": total != raw}}


def _tier_access(citizen_profile, job_class):
    """May this citizen take this class, by tier and Standing?"""
    spec = PRICE_LIST[job_class]
    if spec["tier"] <= 1 or citizen_profile.get("senior"):
        return True, None
    import sparks  # lazy: the gate reads the Ledger Hall's book

    s = sparks.standing(citizen_profile["id"], job_class)
    if (s["score"] is not None and s["score"] >= STANDING_GATE_SCORE
            and s["attempts"] >= STANDING_GATE_ATTEMPTS):
        return True, None
    return False, {
        "ok": False, "status": "standing_gate", "class": job_class,
        "citizen": citizen_profile["id"], "standing": s,
        "error": f"{job_class} is a tier-{spec['tier']} class and "
                 f"{citizen_profile['id']}'s Standing in it "
                 f"({s['score']} over {s['attempts']} attempts) has not "
                 f"reached the gate ({STANDING_GATE_SCORE} over "
                 f"{STANDING_GATE_ATTEMPTS}+ attempts); senior roles "
                 "carry access, everyone else earns it",
    }


def route(job):
    """Resolve a job to a district, with permission checks and price.

    job: {class, citizen, district?, calls?: [{tool, args}], ...}.
    Returns {ok, district, district_name, price, breakdown, tier}
    or an honest refusal naming the failed check.
    """
    job_class = job.get("class")
    if job_class not in PRICE_LIST:
        return {"ok": False, "status": "unknown_class", "class": job_class,
                "error": f"no job class {job_class!r} on the owner's price list"}
    profile = citizens().get(job.get("citizen"))
    if profile is None:
        return {"ok": False, "status": "unknown_citizen", "citizen": job.get("citizen"),
                "error": f"no citizen {job.get('citizen')!r} in the city's profiles"}
    bundles = districts()
    district_id = job.get("district") or district_of(job_class)
    bundle = bundles.get(district_id)
    if bundle is None:
        return {"ok": False, "status": "unknown_district", "district": district_id,
                "error": f"no district {district_id!r} in the city"}
    if job_class not in bundle["job_classes"]:
        return {"ok": False, "status": "class_not_in_district",
                "class": job_class, "district": district_id,
                "error": f"{bundle['name']} does not host {job_class} jobs; "
                         f"its classes are {', '.join(bundle['job_classes'])}"}
    if district_id not in profile["districts"]:
        return {"ok": False, "status": "district_denied",
                "citizen": profile["id"], "district": district_id,
                "error": f"{profile['name']}'s permission profile does not "
                         f"admit them to {bundle['name']}"}
    allowed, refusal = _tier_access(profile, job_class)
    if not allowed:
        return refusal
    for call in job.get("calls") or []:
        tool = call.get("tool")
        if tool not in bundle["tools"]:
            return {"ok": False, "status": "tool_out_of_scope",
                    "tool": tool, "district": district_id,
                    "error": f"{tool} is not in {bundle['name']}'s bundle; "
                             "a job's tools must belong to its district"}
    priced = price(job)
    return {"ok": True, "district": district_id, "district_name": bundle["name"],
            "price": priced["price"], "breakdown": priced["breakdown"],
            "tier": PRICE_LIST[job_class]["tier"], "citizen": profile["id"],
            "class": job_class}


# -------------------------------------------------------------- job board

def _empty_board():
    return {
        "about": "Phantom City job board: every posted job with its "
                 "route, price, funding key, and state history. "
                 "Written by districts.py; the hub's dispatch_job "
                 "drives the states.",
        "jobs": {},
        "seq": 0,
    }


def _load_board():
    if not BOARD_PATH.exists():
        data = _empty_board()
        _save_board(data)
        return data
    return json.loads(BOARD_PATH.read_text())


def _save_board(data):
    BOARD_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def post_job(job, at=None):
    """Post a job to the board: routed, priced, and state 'posted'.

    job: {id?, class, citizen, requester ('owner' or a citizen
    id), funding ('owner' | 'escrow'), calls?, posted_price?,
    district?, ...}. A funded (escrow) job whose requester and
    worker are the same citizen is self-dealing (A2) and is
    refused before it reaches the board.
    """
    job = dict(job)
    if job.get("funding") == "escrow" and job.get("requester") not in (None, "owner") \
            and job.get("requester") == job.get("citizen"):
        return {"ok": False, "status": "self_dealing",
                "error": "a citizen cannot post a funded job it will be "
                         "paid to complete itself: that is self-dealing, "
                         "and the board refuses it (A2)"}
    routed = route(job)
    if not routed["ok"]:
        return routed
    data = _load_board()
    if not job.get("id"):
        data["seq"] += 1
        job["id"] = f"job-{data['seq']:04d}"
    if job["id"] in data["jobs"]:
        return {"ok": False, "status": "duplicate_job", "job_id": job["id"],
                "error": f"job {job['id']} is already on the board"}
    entry = {
        **job,
        "district": routed["district"],
        "price": routed["price"],
        "breakdown": routed["breakdown"],
        "state": "posted",
        "posted_at": at or _now(),
        "history": [{"state": "posted", "at": at or _now(),
                     "note": f"routed to {routed['district_name']} at "
                             f"{routed['price']} Sparks"}],
    }
    data["jobs"][job["id"]] = entry
    _save_board(data)
    return {"ok": True, "job": entry}


def set_state(job_id, state, note="", at=None):
    data = _load_board()
    entry = data["jobs"].get(job_id)
    if entry is None:
        return {"ok": False, "status": "unknown_job", "job_id": job_id}
    entry["state"] = state
    entry["history"].append({"state": state, "at": at or _now(), "note": note})
    _save_board(data)
    return {"ok": True, "job": entry}


def get_job(job_id):
    entry = _load_board()["jobs"].get(job_id)
    return dict(entry) if entry else None


def list_jobs(state=None):
    jobs = list(_load_board()["jobs"].values())
    if state is not None:
        jobs = [j for j in jobs if j["state"] == state]
    return jobs


if __name__ == "__main__":
    print(route({"class": "calculate", "citizen": "phantom",
                 "calls": [{"tool": "calculate", "args": {"expression": "1+1"}}]}))
    print(route({"class": "diagnostics", "citizen": "librarian",
                 "calls": [{"tool": "run_diagnostics", "args": {}}]}))
