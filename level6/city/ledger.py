"""Phantom City mistake ledger — Phantom's own error history.

mistake_ledger.json holds one entry per documented miss: the prompt,
what he should have said or called, what he actually produced, a
category, and a status. Entries start "open" and close only when a
later round's exam proves the miss fixed — the ledger never grades
its own homework.

The point of the book: each new round's seed is built from this
ledger FIRST, at the highest teaching weight, then the new material
goes on top. His curriculum is his own error history, burned down
round by round. Seeded with Round 47's exam report card.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "mistake_ledger.json"


def _load():
    if not LEDGER_PATH.exists():
        return {"about": "Phantom City mistake ledger.", "entries": []}
    return json.loads(LEDGER_PATH.read_text())


def _save(data):
    LEDGER_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def list_entries(open_only=False):
    """All ledger entries, or only the still-open ones."""
    entries = _load()["entries"]
    if open_only:
        entries = [e for e in entries if e.get("status") == "open"]
    return entries


def counts_by_category(open_only=False):
    """Entry counts grouped by category, e.g. {"prose": 2, ...}."""
    counts = {}
    for e in list_entries(open_only=open_only):
        counts[e["category"]] = counts.get(e["category"], 0) + 1
    return counts


def add(entry):
    """Append one miss to the ledger and return the stored entry.

    entry carries prompt, category, expected, actual, and optionally
    round / source / status (status defaults to "open"). The id is
    assigned here: one past the highest id already in the book.
    """
    data = _load()
    stored = {
        "id": max((e.get("id", 0) for e in data["entries"]), default=0) + 1,
        "prompt": entry["prompt"],
        "category": entry["category"],
        "expected": entry["expected"],
        "actual": entry["actual"],
        "round": entry.get("round"),
        "source": entry.get("source", ""),
        "status": entry.get("status", "open"),
    }
    data["entries"].append(stored)
    _save(data)
    return stored


if __name__ == "__main__":
    print(f"{len(list_entries(open_only=True))} open entries")
    print(counts_by_category())
