"""Phantom City treasury — the metered workshops' call ledger.

Kaream's rule: Phantom never trains or drills on live calls until a
workshop's monthly credits are gone. The treasury is the bookkeeping
that makes the rule enforceable — a purely local ledger
(treasury_ledger.json, created on first use) counting calls per
metered tool per month, and a check() the city can ask before a
metered call fires:

    check("tavily_search") -> {"decision": "allow" | "warn" | "block", ...}

Only two tools are metered — the 1000-credit workshops named in the
registry: tavily_search and firecrawl_fetch, 1000 calls/month each.
Soft threshold at 80% of the limit (warn), hard at 100% (block).
Every other tool is free and the treasury never rations it.

Pure local bookkeeping: no network, no keys, no live quota lookups.
The counts are the city's own record of the calls it made, not the
providers' balances — if the two ever disagree, the provider wins
and the ledger gets corrected by hand.
"""

import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "treasury_ledger.json"

# Monthly limits for the metered tools (registry allowances).
LIMITS = {"tavily_search": 1000, "firecrawl_fetch": 1000}
SOFT_FRACTION = 0.8   # at 80% of the limit, check() warns
HARD_FRACTION = 1.0   # at 100% of the limit, check() blocks
METERED = tuple(LIMITS)


def _month(month=None):
    return month or datetime.now().strftime("%Y-%m")


def _empty():
    return {
        "about": "Phantom City treasury ledger: calls counted per metered "
                 "tool per month (YYYY-MM). Written by treasury.py only.",
        "months": {},
    }


def _load():
    if not LEDGER_PATH.exists():
        data = _empty()
        _save(data)
        return data
    return json.loads(LEDGER_PATH.read_text())


def _save(data):
    LEDGER_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def is_metered(tool_name):
    return tool_name in LIMITS


def count(tool_name, month=None):
    """Calls recorded for one tool in one month (0 if none / unmetered)."""
    if not is_metered(tool_name):
        return 0
    return int(_load()["months"].get(_month(month), {}).get(tool_name, 0))


def counts(month=None):
    """This month's counts for every metered tool (0s included)."""
    m = _month(month)
    recorded = _load()["months"].get(m, {})
    return {name: int(recorded.get(name, 0)) for name in LIMITS}


def record(tool_name, month=None):
    """Record one call against a metered tool's month.

    Unmetered tools are not counted; the result says so honestly
    instead of pretending a count happened.
    """
    m = _month(month)
    if not is_metered(tool_name):
        return {
            "ok": True,
            "tool": tool_name,
            "month": m,
            "counted": False,
            "note": "not a metered tool; the treasury does not count it",
        }
    data = _load()
    bucket = data["months"].setdefault(m, {})
    bucket[tool_name] = int(bucket.get(tool_name, 0)) + 1
    _save(data)
    return {
        "ok": True,
        "tool": tool_name,
        "month": m,
        "counted": True,
        "count": bucket[tool_name],
        "limit": LIMITS[tool_name],
    }


def check(tool_name, month=None):
    """May this metered tool fire right now? allow / warn / block.

    warn at the soft threshold (80% of the monthly limit), block at
    the hard threshold (100%). Unmetered tools always allow — the
    treasury only guards the metered workshops.
    """
    m = _month(month)
    if not is_metered(tool_name):
        return {
            "tool": tool_name,
            "decision": "allow",
            "metered": False,
            "month": m,
            "note": "not a metered tool; the treasury does not ration it",
        }
    limit = LIMITS[tool_name]
    used = count(tool_name, m)
    soft_at = int(limit * SOFT_FRACTION)
    hard_at = int(limit * HARD_FRACTION)
    if used >= hard_at:
        decision = "block"
    elif used >= soft_at:
        decision = "warn"
    else:
        decision = "allow"
    return {
        "tool": tool_name,
        "decision": decision,
        "metered": True,
        "month": m,
        "count": used,
        "limit": limit,
        "soft_at": soft_at,
        "hard_at": hard_at,
        "remaining": max(0, limit - used),
    }


if __name__ == "__main__":
    print(check("tavily_search"))
    print(check("get_time"))
    print(counts())
