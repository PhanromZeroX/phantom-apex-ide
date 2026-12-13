"""Phantom City Dynamo — one power ledger, one dial, the Boost.

Flagship 3, built as the single machine the redesign specifies
(power-grid-flagship.md points at the canonical redo): Meter,
Boost, and Crawl share ONE power state, so they can never
disagree about how much power the city has.

  * The PowerLedger (power_ledger.json): every source, battery,
    and reservation is a row in it. Metering (metering.py,
    Phase 0) still owns the measured ratings — a source's
    rating is the median of its real jobs' steps/second — and
    this module reads them; it never invents a rating. Sources
    carry the generation registry's honesty: Kaggle is
    PREDICTABLE (quota and reset known), Colab GPU is
    STOCHASTIC (remaining quota UNKNOWN, never counted in the
    reserve), CPU is BASELOAD (always leasable, slow, priced by
    its rating in time).

  * NO RATING -> NO DISPATCH. A source with no measured rating
    cannot be granted to any job except a calibration job
    itself. An unrated source is not a slow source; it is an
    unknown one, and the Grid does not spend on unknowns.

  * One dispatcher dial D in [0,1] per job, from the redesign's
    single scoring function (importance, deadline pressure,
    surplus, expiry pressure, battery cover, contention — the
    starting weights are the design's). Bands: D < 0.33 CRAWL,
    0.33-0.66 CRUISE, D > 0.66 BOOST. The old load ladder
    (GREEN..BLACK) is a read-out of dial + surplus, never a
    second controller. Every dial decision is logged with its
    inputs, so a grant can be audited back to its reasons.

  * The Two-Key Rule: a dispatch needs BOTH a power
    reservation (real GU against a rated, available source)
    AND the Sparks key (escrow held, or an owner job's price
    authorized — sparks.py). Either key failing names itself
    in the refusal. Affordable but powerless -> QUEUED_NO_POWER:
    the Sparks stay reserved, not spent, and the job waits.
    Power without Sparks -> refused. Sparks are settled from
    delivered work; GU is settled from measured consumption —
    a job that burned power but failed verification refunds
    its Sparks and never its GU. The asymmetry is deliberate.

  * The Boost (Phase 3): a citizen formally requests a surge
    for a job (request_boost) and the Grid grants or denies by
    rule. Levers, in the roadmap's build order: queue priority
    (grants are scored in one cycle, contention resolved by
    score, not by race), adaptive best-of-N (N scales with
    estimated difficulty and band — never a fixed large N),
    strongest-source routing (the boost gets the best rated
    live source, whole), and memory warm-up (the job district's
    current note titles ride with the grant). Boost while the
    battery is low is denied for training (BATTERY_LOW — a
    recharge is queued instead) and capped at CRUISE for tasks:
    the Grid never spends its last sealed recovery point to go
    faster.

Batteries: only sealed + verified packs count as charge
(batteries.py). charge_steps = newest sealed step - last
promoted step; an unsealed checkpoint is a hope, not power.

Phase 4 (Installment 6) completes the machine: the
forecaster's outlook (forecast_outlook — refill times,
expiry-at-risk, per-source training cover, STOCHASTIC quota
still never counted), the School interlock
(training_start_gate — a training round starts only when the
forecast supports completion or the round plans to land on a
sealed battery; exams and practice are brownout loads and
never pass this gate), the switch-up rule as arithmetic
(switch_up_decision — >=3x rating and >=5x time saved, or the
crawl stays put), and the joint failure cases as runnable
kill-drills (drill_blackout_during_boost, drill_switch_up)
that drive the real state machine on pointed-at state.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "power_ledger.json"

SOURCE_STATES = ("AVAILABLE", "LEASED", "EXHAUSTED", "UNKNOWN", "COOLDOWN")
PREDICTABILITY = ("PREDICTABLE", "STOCHASTIC", "BASELOAD")
RESERVE_MARGIN = 1.25          # reservations hold estimate * 1.25
BOOST_TIMEBOX_MIN = 30         # a boost grant's default window
# The dial's scoring weights — the redesign's starting values.
W_IMPORTANCE, W_DEADLINE, W_SURPLUS = 0.35, 0.20, 0.20
W_EXPIRY, W_COVER, W_CONTENTION = 0.10, 0.10, 0.15


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _empty():
    return {
        "about": "Phantom City PowerLedger: sources, batteries, "
                 "reservations, and the dial log — the Dynamo's "
                 "one power state. Written by dynamo.py only; "
                 "ratings live in metering.py's book.",
        "sources": {},
        "batteries": [],
        "promoted_step": 0,
        "reservations": {},
        "reservation_seq": 0,
        "dial_log": [],
        "boost_queue": [],
    }


def _load():
    if not LEDGER_PATH.exists():
        data = _empty()
        _save(data)
        return data
    return json.loads(LEDGER_PATH.read_text())


def _save(data):
    LEDGER_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _meter():
    import metering  # lazy: the meter is read, never re-implemented

    return metering


# --------------------------------------------------------------- sources

def register_source(source_id, kind, predictability, quota_total_s=None,
                    quota_used_s=0, resets_at=None, at=None):
    """Register a power source. It starts UNKNOWN: a source is
    not dispatchable until a probe says it answered."""
    if predictability not in PREDICTABILITY:
        return {"ok": False, "status": "bad_predictability",
                "error": f"predictability must be one of {PREDICTABILITY}"}
    data = _load()
    data["sources"][source_id] = {
        "id": source_id, "kind": kind, "predictability": predictability,
        "quota_total_s": quota_total_s, "quota_used_s": quota_used_s,
        "resets_at": resets_at, "state": "UNKNOWN",
        "registered_at": at or _now(), "last_probe_at": None,
    }
    _save(data)
    return {"ok": True, "source": data["sources"][source_id]}


def probe(source_id, outcome, steps=None, seconds=None, at=None):
    """Record a probe of a source; a measured job earns its rating.

    outcome: granted -> AVAILABLE, refused -> COOLDOWN,
    exhausted -> EXHAUSTED. When the probe carried a real job
    (steps + seconds), the job is folded into metering's
    ratings — the only way a rating comes to exist.
    """
    data = _load()
    source = data["sources"].get(source_id)
    if source is None:
        return {"ok": False, "status": "unknown_source", "source": source_id}
    state = {"granted": "AVAILABLE", "refused": "COOLDOWN",
             "exhausted": "EXHAUSTED"}.get(outcome)
    if state is None:
        return {"ok": False, "status": "bad_outcome", "outcome": outcome}
    source["state"] = state
    source["last_probe_at"] = at or _now()
    if outcome == "exhausted" and source["quota_total_s"] is not None:
        source["quota_used_s"] = source["quota_total_s"]
    _save(data)
    _meter().record_generation_check(source_id, outcome)
    if steps and seconds:
        _meter().record_job(source_id, steps, seconds, tool="probe")
    return {"ok": True, "source": source_id, "state": state,
            "rating": _meter().rating(source_id)}


def source_state(source_id):
    data = _load()
    source = data["sources"].get(source_id)
    if source is None:
        return None
    out = dict(source)
    out["rating_steps_per_s"] = _meter().rating(source_id)
    return out


def rating(source_id):
    """A source's measured rating (steps/second), or None."""
    return _meter().rating(source_id)


# -------------------------------------------------------------- batteries

def register_battery(pack_dir, at=None):
    """Register a battery pack. Only a pack whose seal verifies
    (batteries.verify: hash + size against its manifest) counts
    as charge; anything else is recorded as unsealed and weighs
    nothing."""
    import batteries  # lazy: verification is the batteries module's job

    verdict = batteries.verify(pack_dir)
    data = _load()
    if not verdict["ok"]:
        data["batteries"].append({"pack": str(pack_dir), "sealed": False,
                                  "step": None, "registered_at": at or _now(),
                                  "error": verdict.get("error")})
        _save(data)
        return {"ok": False, "status": "unsealed_battery", "pack": str(pack_dir),
                "error": verdict.get("error"),
                "note": "an unsealed checkpoint is a hope, not power; "
                        "it counts as zero charge"}
    manifest = verdict["manifest"]
    entry = {"pack": str(pack_dir), "sealed": True,
             "step": manifest["step"], "registered_at": at or _now()}
    data["batteries"].append(entry)
    _save(data)
    return {"ok": True, "battery": entry}


def set_promoted_step(step):
    data = _load()
    data["promoted_step"] = int(step)
    _save(data)
    return {"ok": True, "promoted_step": data["promoted_step"]}


def charge_steps():
    """Sealed charge: newest sealed battery step - last promoted step."""
    data = _load()
    sealed = [b["step"] for b in data["batteries"] if b.get("sealed")]
    if not sealed:
        return 0
    return max(0, max(sealed) - data["promoted_step"])


def battery_cover(steps_at_risk):
    """Sealed charge over the steps a job puts at risk (1.0+ = covered)."""
    if not steps_at_risk:
        return 1.0
    return round(charge_steps() / steps_at_risk, 4)


# --------------------------------------------------------------- forecast

def _committed_gu(data):
    return sum(r["gu_budget"] - r.get("gu_settled", 0)
               for r in data["reservations"].values()
               if r["state"] in ("HELD", "ACTIVE", "QUEUED"))


def forecast():
    """The Grid's honest picture: what power exists, on what terms.

    Finite-quota AVAILABLE sources contribute their remaining
    seconds. STOCHASTIC sources are never counted (their quota
    is UNKNOWN by design). BASELOAD sources are unbounded but
    slow: they make power available without making it plentiful,
    which the surplus figure says out loud (0.2, the brownout
    world) when they are all the city has.
    """
    data = _load()
    finite_available = 0
    baseload_live = False
    stochastic_live = []
    for source in data["sources"].values():
        if source["state"] != "AVAILABLE":
            continue
        if source["predictability"] == "BASELOAD":
            baseload_live = True
        elif source["predictability"] == "STOCHASTIC":
            stochastic_live.append(source["id"])
        elif source["quota_total_s"] is not None:
            finite_available += max(0, source["quota_total_s"] - source["quota_used_s"])
    committed = _committed_gu(data)
    if finite_available > 0:
        surplus_norm = max(0.0, min(1.0, (finite_available - committed)
                                    / (finite_available + committed + 1)))
    elif baseload_live:
        surplus_norm = 0.2
    else:
        surplus_norm = 0.0
    # Expiry pressure: quota on the nearest-resetting PREDICTABLE
    # source that will be lost unused if not spent.
    expiry = 0.0
    for source in data["sources"].values():
        if source["predictability"] == "PREDICTABLE" and source["quota_total_s"]:
            remaining = max(0, source["quota_total_s"] - source["quota_used_s"])
            expiry = max(expiry, remaining / source["quota_total_s"])
    if finite_available > 0:
        surplus_fraction = finite_available / (finite_available + committed + 1)
    else:
        surplus_fraction = 0.0
    if not any(s["state"] == "AVAILABLE" for s in data["sources"].values()) \
            and charge_steps() == 0:
        ladder = "BLACK"
    elif surplus_fraction < 0.10 and finite_available > 0:
        ladder = "RED"
    elif finite_available == 0 and baseload_live:
        ladder = "ORANGE"   # CPU brownout: baseload only
    elif surplus_fraction < 0.25:
        ladder = "ORANGE"
    elif surplus_fraction < 0.50:
        ladder = "YELLOW"
    else:
        ladder = "GREEN"
    return {"gu_available_now": finite_available,
            "gu_committed": committed,
            "surplus_norm": round(surplus_norm, 4),
            "surplus_fraction": round(surplus_fraction, 4),
            "expiry_pressure": round(expiry, 4),
            "baseload_live": baseload_live,
            "stochastic_live": stochastic_live,
            "ladder": ladder,
            "charge_steps": charge_steps()}


# ------------------------------------------------------------------- dial

def _band(d):
    return "CRAWL" if d < 0.33 else ("CRUISE" if d <= 0.66 else "BOOST")


def dial(job, at=None):
    """The one scoring function. Returns D, its band, and the inputs.

    job: {id, kind, importance (0-1), deadline_pressure (0-1),
    est_steps (training steps at risk, for battery cover)}.
    Per-kind caps: verify/practice never exceed CRUISE; training
    is capped at CRAWL when the ladder reads ORANGE or worse;
    owner-flagged jobs are uncapped. Every computation is
    written to the dial log with its inputs — a grant must be
    auditable back to its reasons.
    """
    data = _load()
    fc = forecast()
    kind = job.get("kind", "task")
    cover = battery_cover(job.get("est_steps")) if kind == "train" else 1.0
    contention = min(1.0, sum(
        r.get("importance", 0) for r in data["reservations"].values()
        if r["state"] in ("HELD", "ACTIVE")))
    score = (W_IMPORTANCE * float(job.get("importance", 0.5))
             + W_DEADLINE * float(job.get("deadline_pressure", 0.0))
             + W_SURPLUS * fc["surplus_norm"]
             + W_EXPIRY * fc["expiry_pressure"]
             + W_COVER * cover
             - W_CONTENTION * contention)
    d = max(0.0, min(1.0, score))
    cap = None
    if kind in ("verify", "practice"):
        cap = 0.66
    elif kind == "train" and fc["ladder"] in ("ORANGE", "RED", "BLACK"):
        cap = 0.33
    if job.get("owner_flagged"):
        cap = None
    if cap is not None and d > cap:
        d = cap
    entry = {"at": at or _now(), "job_id": job.get("id"), "kind": kind,
             "dial": round(d, 4), "band": _band(d), "cap": cap,
             "inputs": {"importance": job.get("importance", 0.5),
                        "deadline_pressure": job.get("deadline_pressure", 0.0),
                        "surplus_norm": fc["surplus_norm"],
                        "expiry_pressure": fc["expiry_pressure"],
                        "battery_cover": cover, "contention": contention,
                        "ladder": fc["ladder"]}}
    data["dial_log"].append(entry)
    _save(data)
    try:
        _meter().log_event("dial", job_id=job.get("id"), dial=entry["dial"],
                           band=entry["band"])
    except Exception:
        pass
    return entry


# --------------------------------------------------------- two-key grants

def _choose_source(data, job, band):
    """The cheapest source that can carry the job at this band.

    CRAWL takes the slowest rated live source (save the best);
    CRUISE and BOOST take the strongest rated live source. A
    job may pin a source (job['source']); a pinned source is
    checked, never assumed. Returns (source, refusal_reason).
    """
    meter = _meter()
    pinned = job.get("source")
    ids = [pinned] if pinned else list(data["sources"])
    candidates = []
    for sid in ids:
        source = data["sources"].get(sid)
        if source is None:
            return None, f"source {sid} is not registered in the PowerLedger"
        if source["state"] != "AVAILABLE":
            continue
        rate = meter.rating(sid)
        if rate is None and job.get("kind") != "calibration":
            if pinned:
                return None, (f"source {sid} has no measured rating: "
                              "NO RATING -> NO DISPATCH")
            continue
        candidates.append((sid, rate or 0.0))
    if not candidates:
        if pinned:
            source = data["sources"][pinned]
            return None, f"source {pinned} is {source['state']}, not AVAILABLE"
        return None, "no rated AVAILABLE source: NO RATING -> NO DISPATCH"
    if band == "CRAWL" and not pinned:
        candidates.sort(key=lambda c: c[1])
    else:
        candidates.sort(key=lambda c: -c[1])
    return candidates[0][0], None


def request_grant(job, at=None):
    """Ask the Grid for a dispatch: the Two-Key Rule, enforced.

    job: {id, citizen, kind, importance, deadline_pressure,
    est_gu, est_steps?, price, payer ('owner' or a citizen id),
    source?, owner_flagged?}.

    Both keys are attempted and both report:
      power key  — a rated AVAILABLE source and forecast GU for
                   estimate * 1.25, held as a reservation;
      sparks key — the price escrowed from the payer, or, for
                   owner work, authorized against the future E1
                   mint (sparks.py).
    Power fails, Sparks hold -> QUEUED_NO_POWER (the Sparks stay
    reserved, not spent). Sparks fail -> the power reservation
    is voided and the refusal names the sparks key. Both fail ->
    the refusal names both.
    """
    import sparks  # lazy: the bank is a separate book

    data = _load()
    entry = dial(job, at=at)
    band = entry["band"]
    source_id, power_reason = _choose_source(_load(), job, band)
    est_gu = float(job.get("est_gu", 0))
    budget = round(est_gu * RESERVE_MARGIN, 2)
    fc = forecast()
    power_ok = source_id is not None
    if power_ok:
        # The budget check binds every finite-quota source,
        # pinned or chosen: pinning names the source, it does
        # not waive the reservation's cost.
        source = _load()["sources"][source_id]
        if source["predictability"] != "BASELOAD" \
                and source["quota_total_s"] is not None \
                and fc["gu_available_now"] - fc["gu_committed"] < budget:
            power_ok, power_reason = False, (
                f"forecast GU {fc['gu_available_now'] - fc['gu_committed']} "
                f"cannot cover the reservation {budget} (estimate "
                f"{est_gu} x {RESERVE_MARGIN} margin)")
    # The Sparks key.
    payer = job.get("payer", "owner")
    price = int(job.get("price", 0))
    if payer == "owner":
        sparks_res = sparks.authorize(job["id"], price, at=at) if price \
            else {"ok": True, "authorized": 0}
    else:
        fee = 1 if job.get("district") == "market" else 0
        sparks_res = sparks.escrow_hold(job["id"], payer, price, fee=fee, at=at) \
            if price else {"ok": True, "escrowed": 0}
    sparks_ok = bool(sparks_res.get("ok"))

    data = _load()
    if power_ok and sparks_ok:
        data["reservation_seq"] += 1
        rid = f"res-{data['reservation_seq']:04d}"
        data["reservations"][rid] = {
            "id": rid, "job_id": job["id"], "citizen": job.get("citizen"),
            "kind": job.get("kind", "task"), "source": source_id,
            "gu_budget": budget, "gu_settled": 0, "state": "HELD",
            "dial": entry["dial"], "band": band,
            "importance": job.get("importance", 0.5),
            "created_at": at or _now(),
            "transitions": [{"state": "HELD", "at": at or _now()}],
        }
        _save(data)
        return {"ok": True, "status": "granted", "reservation_id": rid,
                "source": source_id, "dial": entry["dial"], "band": band,
                "gu_budget": budget, "sparks": sparks_res}
    if sparks_ok and not power_ok:
        # Affordable but powerless: the Sparks stay RESERVED, not
        # spent, and the job waits for power (Engine 1's rule).
        data["reservation_seq"] += 1
        rid = f"res-{data['reservation_seq']:04d}"
        data["reservations"][rid] = {
            "id": rid, "job_id": job["id"], "citizen": job.get("citizen"),
            "kind": job.get("kind", "task"), "source": None,
            "gu_budget": budget, "gu_settled": 0, "state": "QUEUED",
            "dial": entry["dial"], "band": band,
            "importance": job.get("importance", 0.5),
            "created_at": at or _now(),
            "transitions": [{"state": "QUEUED", "at": at or _now(),
                             "note": power_reason}],
        }
        _save(data)
        return {"ok": False, "status": "queued_no_power",
                "reservation_id": rid, "key": "power",
                "error": f"the power key fails: {power_reason}. The "
                         "Sparks stay reserved, not spent, and the "
                         "job waits for power",
                "sparks": sparks_res, "dial": entry["dial"], "band": band}
    # Sparks failed: nothing is held, and the refusal names the key.
    keys = ["sparks"] if power_ok else ["power", "sparks"]
    return {"ok": False, "status": "refused", "keys": keys,
            "key": "sparks",
            "error": "the sparks key fails: "
                     + (sparks_res.get("error") or str(sparks_res))
                     + ("" if power_ok else f"; the power key also fails: {power_reason}"),
            "sparks": sparks_res, "dial": entry["dial"], "band": band}


def settle(reservation_id, actual_gu, at=None):
    """Settle a reservation's power side from measured consumption.

    The source's used quota grows by what was actually burned;
    unspent budget simply stops being committed. (The Sparks
    side settles separately, from delivered work — sparks.py.)
    """
    data = _load()
    res = data["reservations"].get(reservation_id)
    if res is None:
        return {"ok": False, "status": "unknown_reservation",
                "reservation_id": reservation_id}
    if res["state"] == "SETTLED":
        return {"ok": False, "status": "already_settled",
                "reservation_id": reservation_id}
    res["state"] = "SETTLED"
    res["gu_settled"] = float(actual_gu)
    res["transitions"].append({"state": "SETTLED", "at": at or _now(),
                               "actual_gu": float(actual_gu)})
    source = data["sources"].get(res.get("source") or "")
    if source is not None and source["quota_total_s"] is not None:
        source["quota_used_s"] = min(
            source["quota_total_s"],
            source["quota_used_s"] + float(actual_gu))
    _save(data)
    return {"ok": True, "reservation_id": reservation_id,
            "actual_gu": float(actual_gu), "budget": res["gu_budget"]}


def release(reservation_id, at=None):
    """Void a reservation: its unspent GU stops being committed."""
    data = _load()
    res = data["reservations"].get(reservation_id)
    if res is None:
        return {"ok": False, "status": "unknown_reservation",
                "reservation_id": reservation_id}
    res["state"] = "VOID"
    res["transitions"].append({"state": "VOID", "at": at or _now()})
    _save(data)
    return {"ok": True, "reservation_id": reservation_id}


def reservation(reservation_id):
    res = _load()["reservations"].get(reservation_id)
    return dict(res) if res else None


def source_lost(source_id, at=None):
    """A source dies mid-flight (the blackout case, redesign 4.1).

    The source goes UNKNOWN; its held/active reservations are
    SUSPENDED with their unspent GU returned (reservations hold
    budget, they do not consume it, so nothing is lost but the
    plan). Suspended jobs are NOT silently restarted on another
    source — they are re-scored, or they degrade in the open.
    """
    data = _load()
    source = data["sources"].get(source_id)
    if source is None:
        return {"ok": False, "status": "unknown_source", "source": source_id}
    source["state"] = "UNKNOWN"
    affected = []
    for res in data["reservations"].values():
        if res.get("source") == source_id and res["state"] in ("HELD", "ACTIVE"):
            res["state"] = "SUSPENDED"
            res["transitions"].append({"state": "SUSPENDED", "at": at or _now(),
                                        "note": f"source {source_id} lost"})
            affected.append(res["job_id"])
    _save(data)
    return {"ok": True, "source": source_id, "suspended_jobs": affected}


# ------------------------------------------------------------------ boost

def adaptive_n(difficulty, d):
    """Best-of-N, adapted: by band and estimated difficulty.

    Never a fixed large N (the economics of test-time compute
    are difficulty-dependent): CRAWL runs once, CRUISE at most
    twice and only for real difficulty, BOOST scales 2..8 with
    difficulty.
    """
    difficulty = max(0.0, min(1.0, float(difficulty)))
    if d < 0.33:
        return 1
    if d <= 0.66:
        return 2 if difficulty >= 0.4 else 1
    return 2 + round(difficulty * 6)


def warm_up_for(district_id):
    """The note titles a boosted job in a district starts warm with.

    The district bundle's shelves name the memory that matters;
    the warm set is the Notary index's current (never
    superseded) note titles, capped — real titles from the
    city's own book, read at grant time.
    """
    import notary  # lazy: the index path follows notary's constant

    try:
        index = json.loads(Path(notary.INDEX_PATH).read_text())
        titles = [e["title"] for e in index.get("entries", [])
                  if not e.get("superseded_by")]
    except Exception:
        titles = []
    return titles[:5]


def request_boost(citizen, job, reason, at=None):
    """A citizen's formal surge request — the Boost's front door.

    job: {id, kind, importance, deadline_pressure, est_steps?,
    difficulty (0-1), district?}. Granted by rule, never by
    asking twice: the strongest rated live source, the dial's
    band, adaptive N, and a warm memory set, time-boxed. Denied
    with a reason code when the battery is low (training),
    when the dial sits in CRAWL (power too scarce to surge),
    or when no rated source is live.
    """
    data = _load()
    kind = job.get("kind", "task")
    # Cover is measured against the steps this boost puts at
    # risk: a training job's own steps; a task only has steps
    # at risk when it names them (est_steps) — otherwise the
    # battery is not what the boost spends, and cover is 1.0.
    cover = battery_cover(job.get("est_steps"))
    if kind == "train" and cover < 1.0:
        data["boost_queue"].append({
            "citizen": citizen, "job_id": job.get("id"), "reason": reason,
            "queued_at": at or _now(), "reason_code": "BATTERY_LOW",
            "note": "a recharge job runs first; the request is "
                    "queued, not rejected-and-forgotten"})
        _save(data)
        return {"ok": False, "status": "denied", "reason_code": "BATTERY_LOW",
                "error": "the sealed battery does not cover the steps "
                         "this training boost puts at risk; a recharge "
                         "runs first and the request stays queued"}
    entry = dial(job, at=at)
    d = entry["dial"]
    if kind != "train" and cover < 1.0:
        d = min(d, 0.66)   # task boosts are capped while the battery is low
    source_id, why = _choose_source(_load(), {**job, "kind": kind}, "BOOST")
    if source_id is None:
        return {"ok": False, "status": "denied", "reason_code": "NO_SOURCE",
                "error": f"no source can carry a boost: {why}"}
    if d < 0.33:
        return {"ok": False, "status": "denied", "reason_code": "LOW_DIAL",
                "error": f"the dial reads {d} (CRAWL): power is too "
                         "scarce to surge; the job replans at crawl"}
    expires = (datetime.fromisoformat(at) if at else datetime.now()) \
        + timedelta(minutes=BOOST_TIMEBOX_MIN)
    return {"ok": True, "status": "granted", "citizen": citizen,
            "job_id": job.get("id"), "source": source_id, "dial": round(d, 4),
            "band": _band(d), "n": adaptive_n(job.get("difficulty", 0.5), d),
            "warm_up": warm_up_for(job.get("district") or "workshop"),
            "reason": reason, "expires_at": expires.isoformat(timespec="seconds")}


def allocate(requests, at=None):
    """Resolve contention in one cycle (redesign 4.4).

    Every request is scored by the same dial in the same cycle
    — no first-come advantage inside a cycle. Grants go in
    score order (ties: the cheaper estimate wins; a job deferred
    3+ times outranks a fresh job of equal importance). The
    first request that no longer fits is granted partially
    (band capped at CRUISE) if any power remains, else queued
    with its deferral counted.
    """
    scored = []
    for req in requests:
        entry = dial(req, at=at)
        deferrals = int(req.get("deferrals", 0))
        effective = entry["dial"] + (0.05 if deferrals >= 3 else 0.0)
        scored.append((effective, float(req.get("est_gu", 0)), req, entry))
    scored.sort(key=lambda s: (-s[0], s[1]))
    results = []
    partial_used = False
    for _eff, _gu, req, entry in scored:
        grant = request_grant(req, at=at)
        if grant["ok"]:
            results.append({"job_id": req["id"], "result": "granted",
                            "grant": grant})
        elif grant["status"] == "queued_no_power" and not partial_used:
            partial_used = True
            results.append({"job_id": req["id"], "result": "queued_no_power",
                            "grant": grant,
                            "note": "first in line when power lands"})
        else:
            results.append({"job_id": req["id"], "result": grant["status"],
                            "grant": grant,
                            "deferrals": int(req.get("deferrals", 0)) + 1})
    return results


# --------------------------------------- phase 4: forecast & interlock
#
# Installment 6 completes the redesign's Phase 4: the forecaster
# speaks in refill terms (what lands, when, and what expires
# unused before it lands), the School interlock gates training
# starts, the switch-up rule is arithmetic, and the joint
# failure cases are runnable kill-drills, not prose.

_WEEKDAY_NAMES = {"monday": 0, "tuesday": 1, "wednesday": 2,
                  "thursday": 3, "friday": 4, "saturday": 5,
                  "sunday": 6}


def _next_reset_instant(resets_at, now_utc):
    """When a source's quota next refills, as an aware UTC
    datetime — or None when the schedule is not knowable.

    Two honest forms exist in the book: an ISO instant, and a
    weekly schedule string like "Saturday 00:00 UTC" (the
    Kaggle row). Anything else (None, prose) is UNKNOWN, and
    UNKNOWN is carried as None, never guessed into a number.
    """
    from datetime import timezone

    if not resets_at:
        return None
    text = str(resets_at).strip()
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed if parsed > now_utc else None
    except ValueError:
        pass
    parts = text.replace("UTC", "").strip().split()
    if len(parts) == 2 and parts[0].lower() in _WEEKDAY_NAMES:
        try:
            hour, minute = (int(x) for x in parts[1].split(":"))
        except ValueError:
            return None
        target = now_utc.replace(hour=hour, minute=minute, second=0,
                                 microsecond=0)
        delta_days = (_WEEKDAY_NAMES[parts[0].lower()]
                      - now_utc.weekday()) % 7
        target += timedelta(days=delta_days)
        if target <= now_utc:
            target += timedelta(days=7)
        return target
    return None


def forecast_outlook(at=None):
    """The forecaster's full picture (redesign section 1's
    `forecast` field group, completed in Phase 4).

    PREDICTABLE quota is known, so its p10 and p50 to the next
    refill are the same number — the honest uncertainty there
    is usage, not supply. STOCHASTIC sources are named and
    never counted: their remaining quota is UNKNOWN by design
    and enters no total. Expiry-at-risk is measured on the
    soonest-resetting PREDICTABLE source: quota still unspent
    after committed work is quota the reset takes back.
    """
    from datetime import timezone

    now_utc = (datetime.fromisoformat(at) if at
               else datetime.now(timezone.utc))
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    data = _load()
    base = forecast()
    committed = base["gu_committed"]
    per_source = {}
    soonest = None
    for source in data["sources"].values():
        if source["predictability"] != "PREDICTABLE" \
                or source["quota_total_s"] is None:
            continue
        remaining = max(0, source["quota_total_s"]
                        - source["quota_used_s"])
        reset = _next_reset_instant(source.get("resets_at"), now_utc)
        entry = {"remaining_gu": remaining,
                 "seconds_to_refill": round((reset - now_utc)
                                            .total_seconds())
                 if reset else None,
                 "state": source["state"]}
        per_source[source["id"]] = entry
        if reset and (soonest is None or reset < soonest[0]):
            soonest = (reset, source["id"], remaining)
    expiry_at_risk = 0
    seconds_to_refill = None
    if soonest is not None:
        expiry_at_risk = max(0, soonest[2] - committed)
        seconds_to_refill = round((soonest[0] - now_utc).total_seconds())
    meter = _meter()
    training_cover = []
    for source in data["sources"].values():
        if source["state"] != "AVAILABLE":
            continue
        rate = meter.rating(source["id"])
        if rate is None:
            continue
        if source["predictability"] == "BASELOAD" \
                or source["quota_total_s"] is None:
            max_steps = None      # unbounded in time, slow in rate
        else:
            max_steps = int(rate * max(
                0, source["quota_total_s"] - source["quota_used_s"]))
        training_cover.append({"source": source["id"], "rating": rate,
                               "max_steps_in_quota": max_steps})
    return {"gu_available_now": base["gu_available_now"],
            "gu_committed": committed,
            "gu_to_next_refill_p50": base["gu_available_now"],
            "stochastic_uncounted": base["stochastic_live"],
            "seconds_to_next_known_refill": seconds_to_refill,
            "expiry_at_risk_gu": expiry_at_risk,
            "per_predictable_source": per_source,
            "training_cover": training_cover,
            "ladder": base["ladder"],
            "charge_steps": base["charge_steps"]}


def training_start_gate(est_steps, source_id=None,
                        planned_stop_step=None, at=None):
    """The School interlock (redesign section 6): a training
    round may only START when the forecast supports completing
    it, or when it plans to land on a sealed battery at a
    planned stopping point. Crawl on baseload can always start
    (CPU cannot strand a round — it can always crawl to the
    next battery). Exams, verification, and practice never
    pass this gate: they are brownout loads by design and must
    never be what pushes the Grid to BLACK.

    Returns {"ok", "via", "reasons"} — a refusal names the
    condition that failed, in the open.
    """
    data = _load()
    meter = _meter()
    reasons = []
    candidates = []
    for source in data["sources"].values():
        if source_id and source["id"] != source_id:
            continue
        if source["state"] != "AVAILABLE":
            continue
        rate = meter.rating(source["id"])
        if rate is None:
            continue
        candidates.append((source, rate))
    if not candidates:
        return {"ok": False, "via": None,
                "reasons": ["no rated AVAILABLE source: "
                            "NO RATING -> NO DISPATCH"]}
    for source, rate in candidates:
        if source["predictability"] == "BASELOAD" \
                or source["quota_total_s"] is None:
            return {"ok": True, "via": "completion",
                    "reasons": [f"{source['id']} is baseload: a crawl "
                                "can always reach the next battery"]}
        cover = rate * max(0, source["quota_total_s"]
                           - source["quota_used_s"])
        if cover >= est_steps:
            return {"ok": True, "via": "completion",
                    "reasons": [f"{source['id']} covers {int(cover)} "
                                f"steps in quota >= {est_steps} "
                                "planned"]}
        reasons.append(f"{source['id']} covers only {int(cover)} "
                       f"steps in quota < {est_steps} planned")
    sealed = [b["step"] for b in data["batteries"] if b.get("sealed")]
    if planned_stop_step is not None and sealed \
            and planned_stop_step > data["promoted_step"]:
        return {"ok": True, "via": "battery_landing",
                "reasons": [f"planned stop at step {planned_stop_step} "
                            f"lands beyond the last promotion "
                            f"({data['promoted_step']}) with a sealed "
                            f"battery at {max(sealed)} as the fallback"]}
    reasons.append("no planned stopping point on a sealed battery")
    return {"ok": False, "via": None, "reasons": reasons}


def switch_up_decision(current_rating, new_rating, remaining_steps,
                       switch_cost_s):
    """Redesign 4.3 as arithmetic: switch a running crawl up to
    a faster source only when the new source is at least 3x the
    current rating AND the time saved is at least 5x the switch
    cost (seal + transfer + load-test + warm-up). Switching for
    a marginal gain is how steps get lost.
    """
    if not current_rating or not new_rating or current_rating <= 0:
        return {"switch": False, "reason": "unrated_source"}
    saved = remaining_steps * (1.0 / current_rating
                               - 1.0 / new_rating)
    ratio = new_rating / current_rating
    ok = ratio >= 3.0 and saved >= 5.0 * switch_cost_s
    return {"switch": ok, "speedup": round(ratio, 3),
            "time_saved_s": round(saved, 1),
            "switch_cost_s": switch_cost_s,
            "reason": "worth_it" if ok else
            ("too_slow" if ratio < 3.0 else "savings_too_small")}


def drill_blackout_during_boost(at=None):
    """Kill-drill, redesign 4.1: a boosted task's source dies
    mid-crawl. Drives the REAL state machine (grants, then
    source_lost) on whatever state the module paths point at —
    callers point them at temp state; the drill never runs on
    the live book uninvited. Asserts: the boosted job suspends
    in the open, the crawl's reservation is untouched, and the
    boosted job is NOT silently restarted on the crawl source.
    """
    meter = _meter()
    register_source("drill-gpu", "kaggle_gpu", "STOCHASTIC", at=at)
    register_source("drill-cpu", "local_cpu", "BASELOAD", at=at)
    probe("drill-gpu", "granted", at=at)
    probe("drill-cpu", "granted", at=at)
    meter.record_job("drill-gpu", 1000, 100)     # 10 steps/s
    meter.record_job("drill-cpu", 100, 100)      # 1 step/s
    crawl = request_grant({"id": "drill-crawl", "citizen": "phantom",
                           "kind": "train", "est_gu": 10, "price": 0,
                           "payer": "owner", "source": "drill-cpu",
                           "importance": 0.3}, at=at)
    boosted = request_grant({"id": "drill-boost", "citizen": "phantom",
                             "kind": "task", "est_gu": 10, "price": 0,
                             "payer": "owner", "source": "drill-gpu",
                             "importance": 0.9}, at=at)
    lost = source_lost("drill-gpu", at=at)
    data = _load()
    crawl_res = reservation(crawl["reservation_id"])
    boost_res = reservation(boosted["reservation_id"])
    checks = {
        "both_granted": bool(crawl.get("ok") and boosted.get("ok")),
        "boost_suspended_in_open": boost_res["state"] == "SUSPENDED",
        "crawl_untouched": crawl_res["state"] == "HELD",
        "gpu_unknown": data["sources"]["drill-gpu"]["state"] == "UNKNOWN",
        "no_silent_restart": not any(
            r["job_id"] == "drill-boost"
            and r.get("source") == "drill-cpu"
            and r["state"] in ("HELD", "ACTIVE")
            for r in data["reservations"].values()),
        "suspended_named": lost.get("suspended_jobs") == ["drill-boost"],
    }
    return {"ok": all(checks.values()), "checks": checks}


def drill_switch_up(at=None):
    """Kill-drill, redesign 4.3: the switch-up rule on the
    city's real ratings shape — Kaggle-class GPU speed against
    local CPU crawl speed, at a full round's remaining steps.
    """
    gpu = switch_up_decision(1.0, 19.23, 14000, 300)
    marginal = switch_up_decision(1.0, 2.0, 14000, 300)
    costly = switch_up_decision(1.0, 19.23, 100, 300)
    checks = {"gpu_switch_worth_it": gpu["switch"] is True,
              "marginal_refused": marginal["switch"] is False
              and marginal["reason"] == "too_slow",
              "small_job_refused": costly["switch"] is False
              and costly["reason"] == "savings_too_small"}
    return {"ok": all(checks.values()), "checks": checks,
            "gpu_case": gpu}


if __name__ == "__main__":
    print(forecast())
    print(dial({"id": "demo", "kind": "task", "importance": 0.8,
                "deadline_pressure": 0.5}))
