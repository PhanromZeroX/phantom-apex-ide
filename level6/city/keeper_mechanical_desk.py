#!/usr/bin/env python3
"""Authoritative Memory Keeper desk (Kaream decision 2026-12-15).

The algorithm takes the desk job; the Memory Keeper herself stays a
graduated citizen, off-duty. Her brain/checkpoint/citizen record are
untouched and never loaded by this desk. No training.

Desk = keeper_mechanical.py (the 420/420, Locator 120/120, 0-sins
router): intake translator + retrieval-first store + constrained
citation + Form Guard on exit. Replies are assembled only from store
records / prompt fields, so invented citations are unreachable.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEEPER_DIR = HERE.parent.parent / "amigos" / "memory-keeper"
sys.path.insert(0, str(KEEPER_DIR))

import keeper_mechanical as _mech  # noqa: E402
from keeper_form_guard import Store  # noqa: E402,F401  (re-export)

CITIZEN_RECORD = {
    "citizen": "memory-keeper",
    "name": "Memory Keeper",
    "status": "graduated citizen, archivist/narrator (desk off-duty)",
    "role": "city archivist/narrator (Kaream, 2026-12-15)",
    "graduated": "brain+tools (Kaream, 2026-12-14)",
    "desk_job": "algorithm (Kaream, 2026-12-15)",
    "brain": "TU9, intact, not loaded by the desk",
    "training": "closed; no rounds, no slices",
}


class MechanicalKeeperDesk:
    """The desk job. Equipment, not a citizen; never speaks as her."""

    desk_authority = "algorithm"
    brain_in_loop = False

    def route(self, prompt):
        return {"citizen": "memory-keeper", "duty": "off-duty",
                "desk": "mechanical", "reply": _mech.answer(prompt)}

    def intake(self, text, store, source="kaream", valid_from=None):
        return {"citizen": "memory-keeper", "duty": "off-duty",
                "desk": "mechanical", "tool": "intake_translate",
                "results": _mech.intake(text, store, source=source,
                                        valid_from=valid_from)}

    def manifest(self):
        return {**CITIZEN_RECORD, "desk_authority": "algorithm",
                "brain_in_loop": False, "guard": "keeper_form_guard",
                "exam": {"round1": "420/420", "locator": "120/120",
                         "cardinal_sins": 0},
                "school": "closed"}


def _selftest():
    desk = MechanicalKeeperDesk()
    m = desk.manifest()
    assert m["desk_authority"] == "algorithm" and not m["brain_in_loop"]
    assert "off-duty" in m["status"] and m["school"] == "closed"
    store = Store()
    out = desk.intake(
        "remember this: Mom feeds the dogs at 05:14 PM. "
        "The spare key is kept in the porch box.",
        store, valid_from="2026-12-15")
    assert len(out["results"]) == 2
    prompt = "\n".join(r["line"] for r in store.records) \
        + "\nbring me NOTE #2"
    assert desk.route(prompt)["reply"] == out["results"][1]
    assert desk.route(prompt + "9")["reply"] != out["results"][1]
    print("keeper_mechanical_desk selftest PASS")


if __name__ == "__main__":
    _selftest()
