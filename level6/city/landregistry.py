"""Phantom City Land Registry — the dated census of the sandbox.

list_files used to answer with bare names, and Phantom was left to
remember listings and retype paths from memory — the file analogue
of carrying a dangerous string. The Land Registry (Installment 4)
surveys instead:

  * Surveyor — every list_files call walks the folder fresh and
    builds a manifest: each entry numbered, with size, mtime, type
    and a one-line hub-written descriptor.
  * Diff Stamp — the manifest is compared with the previous survey
    of the same folder and every entry is stamped NEW / CHANGED /
    GONE / SAME. GONE entries ride in their own list: a file that
    vanished is a fact, not an absence.
  * Reference-by-Number — Phantom refers to a file as `file #4`;
    the hub resolves the number back to the real path at read time
    (read_text_file accepts the reference), so a path is never
    retyped. A survey older than 15 minutes is re-taken before a
    number is resolved — a stale map is worse than none.

State: land_registry.json beside this module — one manifest per
surveyed folder, plus which folder was surveyed last. Same local
bookkeeping discipline as the Notary's index and the treasury
ledger (the design's Neon table is noted in INSTALL4.md).
"""

import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL_ROOT = HERE.parents[1]
SANDBOX = MODEL_ROOT / "sandbox"
STATE_PATH = HERE / "land_registry.json"

STALE_SECONDS = 15 * 60  # re-survey before resolving a number past this age

_DESCRIPTORS = {
    ".md": "markdown note",
    ".txt": "text file",
    ".json": "data file (JSON)",
    ".jsonl": "data file (JSON lines)",
    ".py": "python script",
    ".lua": "lua script",
    ".png": "image (PNG)",
    ".jpg": "image (JPEG)",
    ".jpeg": "image (JPEG)",
    ".wav": "audio (WAV)",
    ".mp3": "audio (MP3)",
    ".zip": "archive (ZIP)",
}


def _empty():
    return {"about": "Land Registry surveys: the latest manifest per folder.",
            "surveys": {}, "last": None}


def _load():
    if not STATE_PATH.exists():
        return _empty()
    data = json.loads(STATE_PATH.read_text())
    data.setdefault("surveys", {})
    data.setdefault("last", None)
    return data


def _save(data):
    STATE_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _now():
    return datetime.now()


def _human_size(n):
    if n is None:
        return ""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"


def _describe(entry_path, is_dir, size):
    if is_dir:
        return "folder"
    kind = _DESCRIPTORS.get(entry_path.suffix.lower(), "file")
    return f"{kind}, {_human_size(size)}" if size is not None else kind


def survey(rel, abs_path):
    """Survey one sandbox folder and return the census card.

    rel is the sandbox-relative path ("" for the root) the card is
    filed under; abs_path is the resolved directory itself. The
    card is what list_files now returns: numbered entries with
    diff stamps, the GONE list, and stamp counts.
    """
    abs_path = Path(abs_path)
    previous = _load()["surveys"].get(rel, {}).get("entries", [])
    before = {e["name"]: e for e in previous}
    entries = []
    for child in sorted(abs_path.iterdir(), key=lambda p: p.name):
        stat = child.stat()
        is_dir = child.is_dir()
        size = None if is_dir else stat.st_size
        mtime = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
        old = before.get(child.name)
        if old is None:
            stamp = "NEW"
        elif old.get("size") != size or old.get("mtime") != mtime:
            stamp = "CHANGED"
        else:
            stamp = "SAME"
        entries.append({
            "n": len(entries) + 1,
            "name": child.name,
            "type": "dir" if is_dir else (child.suffix.lower().lstrip(".") or "file"),
            "size": size,
            "mtime": mtime,
            "descriptor": _describe(child, is_dir, size),
            "stamp": stamp,
        })
    now_names = {e["name"] for e in entries}
    gone = [
        {"name": e["name"], "was_n": e["n"], "stamp": "GONE"}
        for e in previous if e["name"] not in now_names
    ]
    taken_at = _now().isoformat(timespec="seconds")
    data = _load()
    data["surveys"][rel] = {"taken_at": taken_at, "entries": entries}
    data["last"] = rel
    _save(data)
    counts = {"NEW": 0, "CHANGED": 0, "SAME": 0, "GONE": len(gone)}
    for e in entries:
        counts[e["stamp"]] += 1
    return {
        "path": rel,
        "taken_at": taken_at,
        "entries": entries,
        "gone": gone,
        "counts": counts,
        "note": "files are referred to by number (file #n); the hub "
                "resolves the number to the path at read time",
    }


_REF_RE = re.compile(r"^(?:file\s*)?#(\d+)$", re.IGNORECASE)


def parse_reference(raw):
    """The file number in a `file #4` / `#4` reference, or None."""
    if not isinstance(raw, str):
        return None
    match = _REF_RE.match(raw.strip())
    return int(match.group(1)) if match else None


def resolve_reference(number):
    """Resolve a manifest number to a sandbox-relative path.

    Uses the most recent survey; a survey older than STALE_SECONDS
    is re-taken first (the folder may have changed under the map).
    Returns None when no survey holds that number.
    """
    data = _load()
    rel = data.get("last")
    if rel is None:
        return None
    record = data["surveys"].get(rel)
    if record is None:
        return None
    taken = datetime.fromisoformat(record["taken_at"])
    if (_now() - taken).total_seconds() > STALE_SECONDS:
        survey(rel, SANDBOX / rel if rel else SANDBOX)
        record = _load()["surveys"][rel]
    for entry in record["entries"]:
        if entry["n"] == number:
            return f"{rel}/{entry['name']}" if rel else entry["name"]
    return None


if __name__ == "__main__":
    print(json.dumps(survey("", SANDBOX), indent=1))
    print(resolve_reference(1))
