"""Phantom City Notary's Desk — notes with a chain of currency.

The memory shelves (level5/memory_tools.py) store what a note SAYS;
they do not track which version of a fact is current. The Notary
does. On top of the shelves it keeps note_index.json — one entry
per filed note:

    {id, title, subject, claim, valid_from, invalid_at,
     superseded_by, source}

A subject (defaulting to the note's title) names the fact the note
is about; the claim is the note's text. Filing works like a
notary's ledger:

  * same subject, same claim already current -> ALREADY NOTED,
    and no duplicate is written;
  * same subject, a different claim -> the new note is written,
    the old entry is marked invalid_at and superseded_by the new
    one, and the receipt says so: "NOTE #4 SUPERSEDES #3";
  * a new subject -> written fresh: "NOTE #id SAVED".

The index is the source of truth for currency: current(subject)
answers "what is the live version of this fact?" and status(id)
answers "is this note current, and if not, what replaced it?".
The note files themselves stay exactly as memory_tools stores
them — the Notary files receipts, it does not move the shelves.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEVEL5 = HERE.parents[1] / "level5"
sys.path.insert(0, str(LEVEL5))

import memory_tools  # noqa: E402  the real memory system (level5/memory_tools.py)

INDEX_PATH = HERE / "note_index.json"
WHO = "phantom"  # the city's notes live on Phantom's shelf


def _empty():
    return {
        "about": "Notary's Desk index: one entry per filed note, "
                 "tracking which claim about each subject is current.",
        "entries": [],
        "next_id": 1,
    }


def _load():
    if not INDEX_PATH.exists():
        return _empty()
    data = json.loads(INDEX_PATH.read_text())
    data.setdefault("entries", [])
    data.setdefault("next_id", len(data["entries"]) + 1)
    return data


def _save(data):
    INDEX_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def current(subject):
    """The current index entry for a subject, or None."""
    for entry in _load()["entries"]:
        if entry["subject"] == subject and entry["invalid_at"] is None:
            return entry
    return None


def status(entry_id):
    """CURRENT / SUPERSEDED BY #n / UNKNOWN for one index entry."""
    for entry in _load()["entries"]:
        if entry["id"] == entry_id:
            if entry["invalid_at"] is None:
                return "CURRENT"
            if entry["superseded_by"] is not None:
                return f"SUPERSEDED BY #{entry['superseded_by']}"
            return "SUPERSEDED"
    return "UNKNOWN"


def file_note(title, text, subject=None, source=""):
    """File a note on the shelf and record it in the index.

    Returns the receipt dict. The claim recorded is the note's
    text; the subject defaults to the title.
    """
    subject = subject if subject is not None else title
    claim = (text or "").strip()
    data = _load()
    old = None
    for entry in data["entries"]:
        if entry["subject"] == subject and entry["invalid_at"] is None:
            old = entry
            break
    if old is not None and old["claim"] == claim:
        return {
            "ok": True,
            "receipt": "ALREADY NOTED",
            "id": old["id"],
            "subject": subject,
            "note": "the current note already says exactly this; "
                    "no duplicate was written",
        }
    written = memory_tools.remember(WHO, title, text)
    if written.startswith("error"):
        return {"ok": False, "receipt": "NOT FILED", "error": written}
    entry = {
        "id": data["next_id"],
        "title": title,
        "subject": subject,
        "claim": claim,
        "valid_from": _now(),
        "invalid_at": None,
        "superseded_by": None,
        "source": source,
    }
    data["next_id"] += 1
    data["entries"].append(entry)
    if old is not None:
        old["invalid_at"] = _now()
        old["superseded_by"] = entry["id"]
        _save(data)
        return {
            "ok": True,
            "receipt": f"NOTE #{entry['id']} SUPERSEDES #{old['id']}",
            "id": entry["id"],
            "supersedes": old["id"],
            "subject": subject,
            "result": written,
        }
    _save(data)
    return {
        "ok": True,
        "receipt": f"NOTE #{entry['id']} SAVED",
        "id": entry["id"],
        "subject": subject,
        "result": written,
    }


if __name__ == "__main__":
    print(file_note("Demo", "the demo fact is one", subject="demo"))
    print(current("demo"))
    print(status(1))
