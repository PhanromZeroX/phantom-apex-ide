"""Phantom City Card Catalogue — the index of what Phantom knows.

"Do I know anything about X?" used to be a vibe. The Card
Catalogue (Installment 4) makes it a lookup: the hub derives the
catalogue from the Notary's index (one row per subject: how many
notes, which is current, when the latest was filed, how many are
superseded, how many carry no source), reconciled with the shelf
itself so a note the Notary never filed still appears — marked
sourceless, because nothing vouches for it.

With a topic, the Catalogue also computes the verdict Phantom is
taught to answer with, one of exactly three:

    I have a current note     — a matched subject has a live entry
    I only have an old note   — matched entries exist, all superseded
    I have no note            — nothing matches; the verdict then
                                carries a gap ticket: numbered
                                follow-up options (search / fetch)
                                that turn ignorance into a route.

Without a topic, list_notes returns the whole catalogue (subject
rows, newest first). Matching is the hub's arithmetic, never the
brain's inference: a topic matches a subject when either contains
the other, case-insensitively.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEVEL5 = HERE.parents[1] / "level5"
sys.path.insert(0, str(LEVEL5))
sys.path.insert(0, str(HERE))

import memory_tools  # noqa: E402
import notary  # noqa: E402

WHO = "phantom"

VERDICT_CURRENT = "I have a current note"
VERDICT_OLD = "I only have an old note"
VERDICT_NONE = "I have no note"


def _slug(title):
    return memory_tools._slugify(title)


def build(topic=None):
    """The catalogue card: rows for every subject, plus the verdict
    when a topic is named."""
    entries = notary._load()["entries"]
    by_subject = {}
    for entry in entries:
        row = by_subject.setdefault(entry["subject"], {
            "subject": entry["subject"],
            "slug": _slug(entry["title"]),
            "notes": 0,
            "current": False,
            "current_id": None,
            "latest": None,
            "superseded": 0,
            "sourceless": 0,
        })
        row["notes"] += 1
        if entry["invalid_at"] is None:
            row["current"] = True
            row["current_id"] = entry["id"]
        else:
            row["superseded"] += 1
        if not (entry.get("source") or "").strip():
            row["sourceless"] += 1
        if row["latest"] is None or entry["valid_from"] > row["latest"]:
            row["latest"] = entry["valid_from"]

    # Reconcile with the shelf: a note the Notary never filed is
    # still something Phantom holds — as a sourceless row of its own.
    filed_titles = {e["title"] for e in entries}
    shelf = memory_tools.list_notes(WHO)
    if shelf.startswith("notes in "):
        for slug in shelf.split(": ", 1)[1].split(", "):
            slug = slug.strip()
            if not slug:
                continue
            if any(_slug(t) == slug for t in filed_titles):
                continue
            if slug not in {r["slug"] for r in by_subject.values()}:
                by_subject[f"shelf:{slug}"] = {
                    "subject": slug, "slug": slug, "notes": 1,
                    "current": False, "current_id": None,
                    "latest": None, "superseded": 0, "sourceless": 1,
                    "unfiled": True,
                }

    rows = sorted(by_subject.values(),
                  key=lambda r: (r["latest"] or "", r["subject"]),
                  reverse=True)
    card = {"catalogue": rows, "subjects": len(rows)}
    if topic:
        card["topic"] = topic
        card["verdict"] = verdict(topic, rows)
        if card["verdict"] == VERDICT_NONE:
            card["gap_ticket"] = {
                "options": [
                    f"1. search the web for {topic}",
                    f"2. fetch a page about {topic}",
                ],
                "note": "a 'no note' verdict offers a route, not a shrug",
            }
    return card


def _matches(topic, subject):
    t = topic.strip().lower()
    s = subject.strip().lower()
    return bool(t) and (t in s or s in t)


def verdict(topic, rows=None):
    """One of the three computed verdicts for a topic."""
    if rows is None:
        rows = build()["catalogue"]
    matched = [r for r in rows if _matches(topic, r["subject"])]
    if any(r["current"] for r in matched):
        return VERDICT_CURRENT
    if matched:
        return VERDICT_OLD
    return VERDICT_NONE


if __name__ == "__main__":
    import json

    print(json.dumps(build(), indent=1))
    print(build("harbor")["verdict"])
