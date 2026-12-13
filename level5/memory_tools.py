"""Memory tools for Purple Phantom (Level 5, build 2).

Hands-style stdlib tools over the IDE-first memory system in level5/memory/:

  remember(who, title, text)  -> write a note into notebooks/<who>/
                                 (or library/ when who == "library")
  read_note(who, title)       -> read a note back
  list_notes(who)             -> list note titles in that shelf
  forget(who, title)          -> move a note to that shelf's trash/
                                 (recoverable — never a hard delete)

Confinement discipline (same as hands/tools.py): every path is resolved
with os.path.realpath and must stay inside the memory root, or the call
fails cleanly with an error string. `who` names a shelf: "library", or a
notebook owner such as "phantom" or an amigo name under notebooks/.
"""

import os
import re
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
MEMORY_ROOT = os.path.realpath(os.path.join(HERE, "memory"))

_WHO_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _slugify(title):
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").strip().lower()).strip("-")
    return slug or "untitled"


def _shelf_dir(who):
    """Resolve a shelf name to its directory, confined to MEMORY_ROOT."""
    if not isinstance(who, str) or not _WHO_RE.match(who):
        return None
    if who == "library":
        path = os.path.join(MEMORY_ROOT, "library")
    else:
        path = os.path.join(MEMORY_ROOT, "notebooks", who)
    real = os.path.realpath(path)
    if real != MEMORY_ROOT and not real.startswith(MEMORY_ROOT + os.sep):
        return None
    return real


def _note_path(who, title, sub=""):
    shelf = _shelf_dir(who)
    if shelf is None:
        return None
    base = os.path.join(shelf, sub) if sub else shelf
    path = os.path.realpath(os.path.join(base, _slugify(title) + ".md"))
    root = os.path.realpath(base)
    if path != root and not path.startswith(root + os.sep):
        return None
    return path


def remember(who, title, text):
    """Write a note. Returns a confirmation string."""
    path = _note_path(who, title)
    if path is None:
        return "error: that shelf or title is not allowed."
    if not isinstance(text, str) or not text.strip():
        return "error: a note needs some text."
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    body = "# %s\n\n- noted: %s\n- shelf: %s\n\n%s\n" % (
        title.strip(), stamp, who, text.strip())
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return "remembered '%s' in %s." % (title.strip(), who)


def read_note(who, title):
    """Read a note back. Returns its full text or an error string."""
    path = _note_path(who, title)
    if path is None:
        return "error: that shelf or title is not allowed."
    if not os.path.isfile(path):
        return "error: no note called '%s' in %s." % (title.strip(), who)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def list_notes(who):
    """List the note titles on a shelf (trash excluded)."""
    shelf = _shelf_dir(who)
    if shelf is None:
        return "error: that shelf is not allowed."
    if not os.path.isdir(shelf):
        return "no notes in %s yet." % who
    titles = sorted(
        fn[:-3] for fn in os.listdir(shelf)
        if fn.endswith(".md") and fn != "README.md"
        and os.path.isfile(os.path.join(shelf, fn)))
    if not titles:
        return "no notes in %s yet." % who
    return "notes in %s: %s" % (who, ", ".join(titles))


def forget(who, title):
    """Move a note to the shelf's trash/ folder. Recoverable, never deleted."""
    path = _note_path(who, title)
    trash_path = _note_path(who, title, sub="trash")
    if path is None or trash_path is None:
        return "error: that shelf or title is not allowed."
    if not os.path.isfile(path):
        return "error: no note called '%s' in %s." % (title.strip(), who)
    os.makedirs(os.path.dirname(trash_path), exist_ok=True)
    if os.path.exists(trash_path):
        stem, ext = os.path.splitext(trash_path)
        n = 2
        while os.path.exists("%s-%d%s" % (stem, n, ext)):
            n += 1
        trash_path = "%s-%d%s" % (stem, n, ext)
    os.rename(path, trash_path)
    return "forgot '%s' in %s (moved to trash, recoverable)." % (
        title.strip(), who)
