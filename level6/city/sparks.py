"""Phantom City Sparks — the Ledger Hall's bank (Flagship 1, W1).

Sparks (⚡) are the city's internal credit: intentional and
impermeable — created and destroyed only by hub code, never
convertible to anything outside the city, spendable only on
city-internal goods. This module is the ledger that makes the
economy's laws enforceable rather than aspirational:

  * Append-only, hub-only writes. Every mint / authorize /
    escrow / transfer / burn is one ledger row; balances are
    derived by replaying the rows, never stored as truth. Only
    this module writes sparks_ledger.json.
  * Minting is a faucet with a short list of taps (the design's
    E-rules): E1 owner job completed, E3 sparring win-or-improve,
    E4 confirmed ledger work, E5 sealed exam pass. Every mint
    names its verifier — no verification, no mint — and obeys
    the caps: 40⚡ minted per citizen per day, 300⚡ balance;
    what would overflow the balance cap is converted to a
    cosmetic badge instead (a hard ceiling sink, by design).
  * Escrow before work (A3): a funded job's price is held in
    escrow at posting; it is released only on verification,
    refunded on failure. Market postings also burn a 1⚡
    listing fee (S4) — gone even on refund.
  * Owner jobs carry no citizen payer, so their price is
    AUTHORIZED at posting (a reservation row, no balance moves)
    and paid by the E1 mint on verified completion; the
    authorization clears either way. Authorization is the
    Sparks key of the Dynamo's Two-Key Rule for owner work.
  * No self-dealing (A2): a transfer to oneself, or an escrow
    release back to its own payer, is refused outright.
  * Standing is NOT money (A6): per-citizen, per-job-class
    reputation — recency-weighted verified successes over
    attempts — recorded as its own event stream in the same
    file. It has no spend, transfer, or mint function at all;
    nothing in this module will ever move it.

Fail-closed (A5): the ledger replays with a non-negativity
invariant on every write; a corrupt or inconsistent ledger
raises instead of paying out on a guess.
"""

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "sparks_ledger.json"

ESCROW = "escrow"   # the escrow account's name in ledger rows
SINK = "sink"       # burned Sparks' counterparty

FAUCETS = ("E1", "E3", "E4", "E5")          # the only mint rules
SINKS = ("S1", "S2", "S3", "S5", "S6", "S7", "S8", "listing_fee")
DAILY_MINT_CAP = 40                          # per citizen per day (A4)
BALANCE_CAP = 300                            # per citizen (A4)
STANDING_HALF_LIFE_DAYS = 14.0               # recency weighting (A6)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _empty():
    return {
        "about": "Phantom City Sparks ledger: append-only rows "
                 "(mint / authorize / escrow / transfer / burn / "
                 "badge), balances derived by replay. Written by "
                 "sparks.py only. Standing events live here too "
                 "and are never spendable.",
        "entries": [],
        "standing_events": [],
    }


def _load():
    if not LEDGER_PATH.exists():
        data = _empty()
        _save(data)
        return data
    return json.loads(LEDGER_PATH.read_text())


def _save(data):
    LEDGER_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _replay(data):
    """Derive balances, escrow holds, authorizations, and badges.

    Raises ValueError if any prefix of the ledger drives a
    balance or an escrow hold negative — the fail-closed
    invariant every write is checked against.
    """
    balances = {}
    escrow = {}
    authorized = {}
    badges = {}

    def move(citizen, delta):
        balances[citizen] = balances.get(citizen, 0) + delta
        if balances[citizen] < 0:
            raise ValueError(f"ledger invariant broken: {citizen} went negative")

    for row in data["entries"]:
        kind = row["kind"]
        amount = int(row["amount"])
        if kind == "mint":
            move(row["citizen"], amount)
        elif kind == "badge":
            badges.setdefault(row["citizen"], []).append(amount)
        elif kind == "authorize":
            authorized[row["job_id"]] = amount
        elif kind == "authorize_clear":
            authorized.pop(row["job_id"], None)
        elif kind == "escrow_hold":
            move(row["citizen"], -amount)
            hold = escrow.setdefault(row["job_id"], {"payer": row["citizen"], "amount": 0})
            if hold["payer"] != row["citizen"]:
                raise ValueError(f"ledger invariant broken: two payers for {row['job_id']}")
            hold["amount"] += amount
        elif kind == "escrow_release":
            hold = escrow.get(row["job_id"])
            if hold is None or hold["amount"] < amount:
                raise ValueError(f"ledger invariant broken: release exceeds escrow for {row['job_id']}")
            hold["amount"] -= amount
            move(row["citizen"], amount)
        elif kind == "escrow_refund":
            hold = escrow.get(row["job_id"])
            if hold is None or hold["amount"] < amount:
                raise ValueError(f"ledger invariant broken: refund exceeds escrow for {row['job_id']}")
            hold["amount"] -= amount
            move(row["citizen"], amount)
        elif kind == "transfer":
            move(row["citizen"], -amount)
            move(row["counterparty"], amount)
        elif kind == "burn":
            move(row["citizen"], -amount)
        else:
            raise ValueError(f"ledger invariant broken: unknown row kind {kind!r}")
    escrow = {job: hold for job, hold in escrow.items() if hold["amount"] > 0}
    return {"balances": balances, "escrow": escrow,
            "authorized": authorized, "badges": badges}


def _append(data, kind, citizen, amount, job_id=None, counterparty=None,
            rule=None, verifier=None, note="", at=None):
    row = {
        "seq": len(data["entries"]) + 1,
        "at": at or _now(),
        "kind": kind,
        "citizen": citizen,
        "counterparty": counterparty,
        "amount": int(amount),
        "job_id": job_id,
        "rule": rule,
        "verifier": verifier,
        "note": note,
    }
    data["entries"].append(row)
    _replay(data)  # fail-closed: a bad row never reaches disk
    _save(data)
    return row


# ------------------------------------------------------------------ mint

def mint(citizen, amount, rule, job_id, verifier, at=None):
    """Create Sparks for verifier-confirmed work (the only faucet).

    rule must be one of E1/E3/E4/E5 and a verifier must be named:
    no verification, no mint. Obeys the daily mint cap and the
    balance cap; overflow past the balance cap converts to a
    cosmetic badge (recorded, never spendable).
    """
    amount = int(amount)
    if rule not in FAUCETS:
        return {"ok": False, "status": "unknown_faucet", "rule": rule,
                "error": f"{rule} is not a mint rule; Sparks are created "
                         f"only under {', '.join(FAUCETS)}"}
    if not verifier:
        return {"ok": False, "status": "unverified_mint",
                "error": "no verifier named: Sparks are minted only for "
                         "verifier-confirmed work"}
    if amount <= 0:
        return {"ok": False, "status": "bad_amount",
                "error": "a mint must be a positive number of Sparks"}
    data = _load()
    state = _replay(data)
    day = (at or _now())[:10]
    minted_today = sum(
        int(r["amount"]) for r in data["entries"]
        if r["kind"] == "mint" and r["citizen"] == citizen and r["at"][:10] == day
    )
    if minted_today + amount > DAILY_MINT_CAP:
        return {"ok": False, "status": "daily_mint_cap", "citizen": citizen,
                "minted_today": minted_today, "cap": DAILY_MINT_CAP,
                "error": f"{citizen} has minted {minted_today} of "
                         f"{DAILY_MINT_CAP} Sparks today; the daily cap "
                         "refuses the rest"}
    balance_now = state["balances"].get(citizen, 0)
    headroom = max(0, BALANCE_CAP - balance_now)
    minted = min(amount, headroom)
    badged = amount - minted
    if minted:
        _append(data, "mint", citizen, minted, job_id=job_id, rule=rule,
                verifier=verifier, at=at)
    if badged:
        _append(data, "badge", citizen, badged, job_id=job_id, rule=rule,
                verifier=verifier,
                note="balance cap reached: the excess became a cosmetic badge",
                at=at)
    return {"ok": True, "citizen": citizen, "minted": minted, "badged": badged,
            "balance": balance_now + minted, "rule": rule, "job_id": job_id}


# ------------------------------------------------- owner-job authorization

def authorize(job_id, amount, at=None):
    """Reserve an owner job's price against its future E1 mint.

    No balance moves: the authorization IS the Sparks key for
    owner work in the Two-Key Rule — the price is on the books
    before work starts, and the mint that pays it is gated on
    verification at settlement.
    """
    data = _load()
    state = _replay(data)
    if job_id in state["authorized"]:
        return {"ok": False, "status": "already_authorized", "job_id": job_id,
                "error": f"{job_id} already carries a Sparks authorization; "
                         "a price cannot be locked twice"}
    if job_id in state["escrow"]:
        return {"ok": False, "status": "already_escrowed", "job_id": job_id,
                "error": f"{job_id} is funded by escrow; one funding key per job"}
    _append(data, "authorize", "owner", int(amount), job_id=job_id,
            counterparty=ESCROW, at=at)
    return {"ok": True, "job_id": job_id, "authorized": int(amount)}


def clear_authorization(job_id, at=None):
    """Clear a job's authorization (settled or refused, either way)."""
    data = _load()
    state = _replay(data)
    if job_id not in state["authorized"]:
        return {"ok": False, "status": "not_authorized", "job_id": job_id}
    amount = state["authorized"][job_id]
    _append(data, "authorize_clear", "owner", amount, job_id=job_id,
            counterparty=ESCROW, at=at)
    return {"ok": True, "job_id": job_id, "cleared": amount}


def authorized(job_id):
    """The Sparks currently authorized for a job (0 if none)."""
    return _replay(_load())["authorized"].get(job_id, 0)


# ---------------------------------------------------------------- escrow

def escrow_hold(job_id, payer, amount, fee=0, at=None):
    """Hold a job's price in escrow before work starts (A3).

    The price moves payer -> escrow; a listing fee, when charged,
    is burned payer -> sink in the same act and never comes back,
    even on refund (S4).
    """
    amount, fee = int(amount), int(fee)
    data = _load()
    state = _replay(data)
    if job_id in state["escrow"]:
        return {"ok": False, "status": "already_escrowed", "job_id": job_id,
                "error": f"{job_id} already has Sparks in escrow"}
    if job_id in state["authorized"]:
        return {"ok": False, "status": "already_authorized", "job_id": job_id,
                "error": f"{job_id} is funded by authorization; one funding key per job"}
    if state["balances"].get(payer, 0) < amount + fee:
        return {"ok": False, "status": "insufficient_sparks", "citizen": payer,
                "balance": state["balances"].get(payer, 0), "needed": amount + fee,
                "error": f"{payer} holds {state['balances'].get(payer, 0)} Sparks "
                         f"but the job needs {amount + fee} "
                         f"({amount} escrow + {fee} fee); the Sparks key fails"}
    _append(data, "escrow_hold", payer, amount, job_id=job_id,
            counterparty=ESCROW, at=at)
    if fee:
        _append(data, "burn", payer, fee, job_id=job_id, counterparty=SINK,
                rule="listing_fee", at=at)
    return {"ok": True, "job_id": job_id, "payer": payer,
            "escrowed": amount, "fee_burned": fee}


def escrow_release(job_id, payee, fraction=1.0, at=None):
    """Release escrowed Sparks to the worker on verification.

    fraction 1.0 pays in full; 0.5 is the design's partial pay
    for partial verified completion — the unreleased remainder
    refunds to the payer in the same act. A release back to the
    job's own payer is self-dealing and refused (A2).
    """
    if not 0 < fraction <= 1.0:
        return {"ok": False, "status": "bad_fraction", "job_id": job_id,
                "error": "a release fraction must be in (0, 1]"}
    data = _load()
    state = _replay(data)
    hold = state["escrow"].get(job_id)
    if hold is None:
        return {"ok": False, "status": "no_escrow", "job_id": job_id,
                "error": f"no Sparks are escrowed for {job_id}"}
    if payee == hold["payer"]:
        return {"ok": False, "status": "self_dealing", "job_id": job_id,
                "error": "an escrow cannot be released to its own payer: "
                         "that is self-dealing, and the Ledger refuses it"}
    pay = int(hold["amount"] * fraction)
    remainder = hold["amount"] - pay
    if pay:
        _append(data, "escrow_release", payee, pay, job_id=job_id,
                counterparty=ESCROW, at=at)
    if remainder:
        _append(data, "escrow_refund", hold["payer"], remainder, job_id=job_id,
                counterparty=ESCROW, note="unreleased remainder of a partial release",
                at=at)
    return {"ok": True, "job_id": job_id, "payee": payee, "paid": pay,
            "refunded": remainder}


def escrow_refund(job_id, at=None):
    """Refund a job's whole escrow to its payer (failed work, A3)."""
    data = _load()
    state = _replay(data)
    hold = state["escrow"].get(job_id)
    if hold is None:
        return {"ok": False, "status": "no_escrow", "job_id": job_id,
                "error": f"no Sparks are escrowed for {job_id}"}
    _append(data, "escrow_refund", hold["payer"], hold["amount"],
            job_id=job_id, counterparty=ESCROW, at=at)
    return {"ok": True, "job_id": job_id, "payer": hold["payer"],
            "refunded": hold["amount"]}


# -------------------------------------------------------------- transfers

def transfer(sender, payee, amount, job_id=None, at=None):
    """Move existing Sparks between citizens (a transfer, never a faucet)."""
    amount = int(amount)
    if sender == payee:
        return {"ok": False, "status": "self_dealing",
                "error": "a citizen cannot pay itself: transfers to oneself "
                         "are self-dealing, and the Ledger refuses them"}
    data = _load()
    state = _replay(data)
    if state["balances"].get(sender, 0) < amount:
        return {"ok": False, "status": "insufficient_sparks", "citizen": sender,
                "balance": state["balances"].get(sender, 0), "needed": amount,
                "error": f"{sender} holds {state['balances'].get(sender, 0)} "
                         f"Sparks, fewer than the {amount} to transfer"}
    _append(data, "transfer", sender, amount, job_id=job_id,
            counterparty=payee, at=at)
    return {"ok": True, "from": sender, "to": payee, "amount": amount}


def burn(citizen, amount, rule, job_id=None, at=None):
    """Destroy Sparks at a named sink (S-rules). Burned is gone."""
    amount = int(amount)
    if rule not in SINKS:
        return {"ok": False, "status": "unknown_sink", "rule": rule,
                "error": f"{rule} is not a sink rule; Sparks burn only under "
                         f"{', '.join(SINKS)}"}
    data = _load()
    state = _replay(data)
    if state["balances"].get(citizen, 0) < amount:
        return {"ok": False, "status": "insufficient_sparks", "citizen": citizen,
                "balance": state["balances"].get(citizen, 0), "needed": amount,
                "error": f"{citizen} holds {state['balances'].get(citizen, 0)} "
                         f"Sparks, fewer than the {amount} to burn"}
    _append(data, "burn", citizen, amount, job_id=job_id, counterparty=SINK,
            rule=rule, at=at)
    return {"ok": True, "citizen": citizen, "burned": amount, "rule": rule}


# ----------------------------------------------------------------- reads

def balance(citizen):
    return _replay(_load())["balances"].get(citizen, 0)


def balances():
    return dict(_replay(_load())["balances"])


def escrowed(job_id):
    hold = _replay(_load())["escrow"].get(job_id)
    return dict(hold) if hold else None


def statement(citizen):
    """Every ledger row that touches a citizen, in order."""
    return [r for r in _load()["entries"]
            if r["citizen"] == citizen or r["counterparty"] == citizen]


def audit():
    """Replay the whole ledger and report its consistency (A5)."""
    try:
        data = _load()
        state = _replay(data)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "rows": len(data["entries"]),
            "balances": state["balances"],
            "escrow_open": {j: h["amount"] for j, h in state["escrow"].items()},
            "authorized_open": dict(state["authorized"])}


def supply_report():
    """The A1 balance sheet: minted (F), burned (S), and what exists."""
    data = _load()
    state = _replay(data)
    minted = sum(int(r["amount"]) for r in data["entries"] if r["kind"] == "mint")
    burned = sum(int(r["amount"]) for r in data["entries"] if r["kind"] == "burn")
    badged = sum(sum(v) for v in state["badges"].values())
    outstanding = sum(state["balances"].values())
    in_escrow = sum(h["amount"] for h in state["escrow"].values())
    return {
        "minted_total": minted,
        "burned_total": burned,
        "badged_total": badged,
        "outstanding": outstanding,
        "in_escrow": in_escrow,
        "fs_ratio": (minted / burned) if burned else None,
        "balances": state["balances"],
        "note": "weekly F/S target band is 1.00-1.10; the ratio is "
                "reported, and price steps inside the band are the "
                "owner's call (A1/A7)",
    }


# --------------------------------------------------------------- standing

def record_outcome(citizen, job_class, success, at=None):
    """Record one verified attempt's outcome in a citizen's Standing.

    Standing is reputation, not currency: it is written here and
    read by standing(); no function in this module spends,
    transfers, or mints it.
    """
    data = _load()
    data["standing_events"].append({
        "at": at or _now(), "citizen": citizen,
        "job_class": job_class, "success": bool(success),
    })
    _save(data)
    return standing(citizen, job_class, at=at)


def standing(citizen, job_class, at=None):
    """Recency-weighted verified successes / attempts (A6).

    Each attempt weighs 0.5 ** (age_days / 14): last fortnight's
    work counts in full, older work fades by half every two
    weeks. A citizen with no attempts has score None — no
    reputation is not a bad reputation.
    """
    now = datetime.fromisoformat(at) if at else datetime.now()
    events = [e for e in _load()["standing_events"]
              if e["citizen"] == citizen and e["job_class"] == job_class]
    if not events:
        return {"citizen": citizen, "job_class": job_class,
                "score": None, "attempts": 0, "successes": 0}
    weighted = 0.0
    weighted_success = 0.0
    for e in events:
        age_days = max(0.0, (now - datetime.fromisoformat(e["at"])).total_seconds() / 86400)
        w = 0.5 ** (age_days / STANDING_HALF_LIFE_DAYS)
        weighted += w
        if e["success"]:
            weighted_success += w
    return {"citizen": citizen, "job_class": job_class,
            "score": round(weighted_success / weighted, 4) if weighted else None,
            "attempts": len(events),
            "successes": sum(1 for e in events if e["success"])}


if __name__ == "__main__":
    print(supply_report())
    print(audit())
