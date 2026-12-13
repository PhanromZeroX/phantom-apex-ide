"""Phantom City Verification Window — a note is read through glass.

read_note used to hand back the note's raw text and leave Phantom
to guess whether it was still true. The Verification Window
(Installment 4) wraps every read in the Notary's chain of currency:

    {title, status, note, stamp, index_id}

  * status — CURRENT when the Notary's current entry for the
    note's title is this note and it carries a source receipt;
    SUPERSEDED BY #id on <date> when a newer filing replaced it
    (the old text may then only be reported as history);
    NO SOURCE RECEIPT when no Notary entry backs the note, or the
    entry's source was never recorded — the note exists, but
    nothing vouches for where it came from.
  * stamp — the answer stamp, inserted by the hub, never retyped
    by Phantom: "From note #id, saved <date>, source <receipt>".
  * claim_match — the Window's standing re-check: whether the
    claim the Notary recorded at filing still appears in the note
    file as it stands today. A note edited behind the Notary's
    back fails it. Reads flagged important carry the re-check as
    an explicit verdict block (the design's independent re-ask,
    in the form this city's receipts support — see INSTALL4.md).

Every read is logged to window_reads.json (title, index id, status,
when) — the Window's own ledger, which the Notary's hearings can
consult. State stays local, like the rest of the city's books.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEVEL5 = HERE.parents[1] / "level5"
sys.path.insert(0, str(LEVEL5))
sys.path.insert(0, str(HERE))

import memory_tools  # noqa: E402
import notary  # noqa: E402

READS_PATH = HERE / "window_reads.json"
WHO = "phantom"
_MAX_READS_KEPT = 200


def _entries():
    return notary._load()["entries"]


def _entry_for(title):
    """The Notary entry backing a shelf title, or None.

    A title may have been filed more than once (an old filing
    superseded by a newer one under a different title for the same
    subject): the entry whose title matches and whose id is the
    one that title's filing produced — the latest filing under
    this exact title is the note's own receipt.
    """
    matches = [e for e in _entries() if e["title"] == title]
    return matches[-1] if matches else None


def _log_read(title, index_id, status):
    try:
        data = {"reads": []}
        if READS_PATH.exists():
            data = json.loads(READS_PATH.read_text())
        data.setdefault("reads", [])
        data["reads"].append({
            "title": title,
            "index_id": index_id,
            "status": status,
            "at": datetime.now().isoformat(timespec="seconds"),
        })
        data["reads"] = data["reads"][-_MAX_READS_KEPT:]
        READS_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    except Exception:
        pass  # the log serves the Window; it never blocks a read


def read(title, important=False):
    """Read one note through the Window. Returns the wrapped dict.

    A title that is not on the shelf at all keeps the memory
    system's honest error, wrapped with status NOT ON SHELF.
    """
    text = memory_tools.read_note(WHO, title)
    if text.startswith("error"):
        return {"title": title, "status": "NOT ON SHELF", "note": text,
                "stamp": None, "index_id": None}
    entry = _entry_for(title)
    if entry is None:
        status = "NO SOURCE RECEIPT"
        stamp = ("From the shelf (no Notary entry — nothing records "
                 "where this note came from)")
        wrapped = {"title": title, "status": status, "note": text,
                   "stamp": stamp, "index_id": None, "claim_match": None}
        _log_read(title, None, status)
        return wrapped
    if entry["invalid_at"] is not None:
        status = f"SUPERSEDED BY #{entry['superseded_by']} on {entry['invalid_at'][:10]}"
    elif not (entry.get("source") or "").strip():
        status = "NO SOURCE RECEIPT"
    else:
        status = "CURRENT"
    claim_match = entry["claim"] in text
    stamp = (f"From note #{entry['id']}, saved {entry['valid_from'][:10]}, "
             f"source {entry.get('source') or 'none recorded'}")
    wrapped = {
        "title": title,
        "status": status,
        "note": text,
        "stamp": stamp,
        "index_id": entry["id"],
        "claim_match": claim_match,
    }
    if important:
        wrapped["re_check"] = {
            "claim_matches_file": claim_match,
            "verdict": (
                "the note on the shelf still says what the Notary filed"
                if claim_match else
                "the note on the shelf no longer matches the claim the "
                "Notary filed — treat it as unverified"
            ),
        }
    _log_read(title, entry["id"], status)
    return wrapped


if __name__ == "__main__":
    print(read("Foundation Day"))
