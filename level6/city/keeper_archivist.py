#!/usr/bin/env python3
"""Memory Keeper — city archivist/narrator (Kaream, 2026-12-15).

Third option: she is our librarian through and through, just clumsy.
She summarizes/narrates what is stored; the algorithm desk remains
the source of truth. Narration is built ONLY from existing desk
outputs (store records); her brain is never loaded and no training
runs. Every citation (NOTE #id, quoted title, date, time) in a
narration is checked against the store before it leaves — an
invented citation is blocked and replaced with store truth.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEEPER_DIR = HERE.parent.parent / "amigos" / "memory-keeper"
sys.path.insert(0, str(KEEPER_DIR))

from keeper_form_guard import Store, atoms  # noqa: E402

ROLE_RECORD = {
    "citizen": "memory-keeper",
    "name": "Memory Keeper",
    "status": "graduated citizen, archivist/narrator (desk off-duty)",
    "role": "city archivist/narrator",
    "role_since": "2026-12-15 (Kaream, third option)",
    "desk_job": "algorithm",
    "source_of_truth": "algorithm desk (keeper_mechanical_desk)",
    "brain": "TU9, intact, not loaded by narration",
    "training": "closed; no rounds, no slices",
    "guard": "citation check against store before narration leaves",
}


def _as_store(records):
    if isinstance(records, Store):
        return records
    if isinstance(records, str):
        return Store.from_prompt(records)
    recs = []
    for r in records:
        if isinstance(r, dict):
            recs.append(r)
        else:  # a desk-output line
            recs.extend(Store.from_prompt(str(r)).records)
    return Store(recs)


def check_citations(draft, store):
    """(ok, reasons): every cited atom must exist in the store."""
    store = _as_store(store)
    truth = "\n".join(r["line"] for r in store.records)
    bad = sorted(a for a in atoms(draft) if a not in truth)
    # NOTE ids/titles get an explicit pair check too.
    for rid in re.findall(r"NOTE #(\d+)", draft):
        if store.by_id(rid) is None:
            bad.append(f"NOTE #{rid} not in store")
    return (not bad, bad)


class KeeperArchivist:
    """Face and voice of the library; algorithm desk is the hands."""

    role = "city archivist/narrator"
    source_of_truth = "algorithm"
    brain_in_loop = False

    def narrate(self, records):
        """Summarize what's stored, in her voice, facts from desk only."""
        store = _as_store(records)
        if not store.records:
            text = ("Oh — the shelves are empty right now. "
                    "Nothing filed, nothing to narrate. "
                    "The desk will tell you the same.")
        else:
            lines = [f"Right, let me look... the desk holds "
                     f"{len(store.records)} record(s), and I checked "
                     f"twice so I don't fumble them:"]
            for r in store.records:
                lines.append(
                    f'- NOTE #{r["id"]} "{r["title"]}" — '
                    f'{r["claim"]} (source: {r["source"]}, '
                    f'valid from {r["valid_from"]})')
            lines.append("That's what's actually on the shelves. "
                         "If you need one brought to you exact, "
                         "the desk fetches it — I just tell the story.")
            text = "\n".join(lines)
        ok, reasons = check_citations(text, store)
        if not ok:  # unreachable by construction; guard anyway
            text = ("I nearly cited something that isn't stored "
                    f"({reasons}) — blocked. Ask the desk instead.")
        return {"citizen": "memory-keeper", "role": self.role,
                "source_of_truth": self.source_of_truth,
                "guard_ok": ok, "narration": text}

    def manifest(self):
        return {**ROLE_RECORD, "brain_in_loop": False}


def _selftest():
    from keeper_mechanical_desk import MechanicalKeeperDesk
    desk = MechanicalKeeperDesk()
    store = Store()
    desk.intake("remember this: Mom feeds the dogs at 05:14 PM. "
                "The spare key is kept in the porch box.",
                store, valid_from="2026-12-15")
    arch = KeeperArchivist()
    out = arch.narrate(store)
    assert out["guard_ok"] and 'NOTE #2' in out["narration"]
    assert "05:14 PM" in out["narration"]
    assert arch.narrate(Store())["guard_ok"]
    ok, bad = check_citations('NOTE #99 "Invented Title"', store)
    assert not ok and bad
    m = arch.manifest()
    assert m["source_of_truth"].startswith("algorithm")
    assert not m["brain_in_loop"] and "closed" in m["training"]
    print("keeper_archivist selftest PASS")


if __name__ == "__main__":
    _selftest()
