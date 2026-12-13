"""Phantom City Night Inspector's Round — diagnostics with a memory.

run_diagnostics used to report each run and forget it: a failure
seen for the tenth time looked exactly like a failure seen for
the first. The Night Inspector's Round (Installment 4) keeps a
fault ledger over the suite:

  * Fingerprint Bench — every failed check is fingerprinted
    (check name + the failure's class, read from its detail with
    numbers and dates stripped) so the same root cause is one
    issue, however often it recurs.
  * Issue Ledger — diag_ledger.json holds every issue:
    fingerprint, check, first seen, last seen, count, and status —
    NEW (first sighting), RECURRING (seen before, still failing),
    REGRESSION (was passing after a recorded failure, failing
    again), RESOLVED (the check passes on a complete round).
  * Verdict Discipline — the round returns verdict cards, and
    ALL CLEAR (N/N checks) is issued ONLY on a complete round
    where every check passed. A scoped run is a PARTIAL RUN and
    never clears anything; it also never touches the ledger's
    statuses — a partial look proves nothing about the rest.
  * Trend Slip — every round (complete or partial) is appended to
    the ledger's run history with its per-check outcomes, so a
    degrading check is visible over time.

The diagnostics suite itself (diagnostics.py) is untouched — the
Inspector wraps its results. State is a local JSON book, like the
treasury ledger and the Notary's index (the design's Neon trend
tables are noted in INSTALL4.md).
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import diagnostics  # noqa: E402

LEDGER_PATH = HERE / "diag_ledger.json"
_MAX_RUNS_KEPT = 100


def _empty():
    return {"about": "Night Inspector's fault ledger: fingerprinted "
                     "diagnostic issues and the run history.",
            "runs": [], "issues": {}}


def _load():
    if not LEDGER_PATH.exists():
        return _empty()
    data = json.loads(LEDGER_PATH.read_text())
    data.setdefault("runs", [])
    data.setdefault("issues", {})
    return data


def _save(data):
    LEDGER_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def fingerprint(check):
    """check-name + failure class: the same root cause, one print.

    The class is the check's detail with digits and dates stripped
    (counts and timestamps change every run; the failure's shape
    does not), lowercased and cut to its first five words.
    """
    detail = re.sub(r"\d{4}-\d{2}-\d{2}([ t]\d{2}:\d{2}(:\d{2})?)?", " ", check.get("detail", ""))
    detail = re.sub(r"\d+", " ", detail)
    words = re.findall(r"[a-z']+", detail.lower())[:5]
    return f"{check['name']}:" + "-".join(words)


def run_round(args=None):
    """Run the suite through the Inspector. The hub's entry point.

    Returns the diagnostics result ({all_ok, checks}) extended
    with the round's bookkeeping: {round, issues, verdict}.
    """
    args = args or {}
    result = diagnostics.run_diagnostics(args)
    checks = result["checks"]
    total = len(diagnostics.CHECKS)
    complete = len(checks) == total and all(
        c["name"] != "scope" for c in checks
    )
    passed = sum(1 for c in checks if c["ok"])
    at = _now()

    data = _load()
    data["runs"].append({
        "at": at,
        "complete": complete,
        "passed": passed,
        "total": len(checks),
        "checks": {c["name"]: bool(c["ok"]) for c in checks},
    })
    data["runs"] = data["runs"][-_MAX_RUNS_KEPT:]

    cards = []
    if complete:
        failing_now = set()
        for check in checks:
            if check["ok"]:
                continue
            fp = fingerprint(check)
            failing_now.add(fp)
            issue = data["issues"].get(fp)
            if issue is None:
                issue = {"fingerprint": fp, "check": check["name"],
                         "first_seen": at, "last_seen": at, "count": 0,
                         "status": "NEW"}
                data["issues"][fp] = issue
                status = "NEW"
            elif issue["status"] == "RESOLVED":
                status = "REGRESSION"
            else:
                status = "RECURRING"
            issue["count"] += 1
            issue["last_seen"] = at
            issue["status"] = status
            cards.append({**issue, "status": status})
        # A complete round that passes a check retires its open issues.
        for fp, issue in data["issues"].items():
            if issue["status"] != "RESOLVED" and fp not in failing_now:
                issue["status"] = "RESOLVED"
                issue["last_seen"] = at
    _save(data)

    if not complete:
        verdict = (f"PARTIAL RUN ({passed}/{len(checks)} checks) — "
                   "no all-clear is issued on a partial round")
    elif result["all_ok"]:
        verdict = f"ALL CLEAR ({passed}/{len(checks)} checks)"
    else:
        verdict = (f"FAULTS OPEN: {len(cards)} issue(s) on a complete "
                   f"round ({passed}/{len(checks)} checks passed)")
    return {
        **result,
        "round": {"at": at, "complete": complete,
                  "passed": passed, "total": len(checks)},
        "issues": cards,
        "verdict": verdict,
    }


def open_issues():
    """The ledger's unresolved issues, newest first."""
    data = _load()
    issues = [i for i in data["issues"].values() if i["status"] != "RESOLVED"]
    return sorted(issues, key=lambda i: i["last_seen"], reverse=True)


if __name__ == "__main__":
    print(json.dumps(run_round(), indent=1))
