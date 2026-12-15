#!/usr/bin/env python3
"""Memory Keeper tool registry + desk routing.

GEN13 hookup (graduated brain+tools, Kaream 2026-12-14), superseded
2026-12-15 by Kaream's decision: the algorithm takes the desk job,
she stays a graduated citizen off-duty. route()/intake() now delegate
to keeper_mechanical_desk (420/420 router + Form Guard); her brain is
never loaded for desk work and training/school is closed. The tool
registry + selector remain as the desk's named equipment record.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEEPER_DIR = HERE.parent.parent / "amigos" / "memory-keeper"

TOOLS = {
    "lookup_title": "index title->NOTE id, focused record (bring by title)",
    "lookup_id": "full desk, bring/locate by NOTE id (focus hurts)",
    "locate_title": "full desk locate by title (focus hurts locate)",
    "current_subject": "retrieved current record for a subject",
    "card_subject": "retrieved subject card",
    "verdict_subject": "full catalogue yes/old/no verdict",
    "census_lookup": "full census survey entry/count/size/date",
    "intake_translate": "plain sentences -> exact desk form, brain files",
    "file_exact": "exact desk-form filing / duplicate discipline",
    "stamp_read": "notary receipt date/source read",
    "full_desk": "full desk / exact form, no focus (default safe route)",
}

# Minimal-pair core: same surface, different tool. These distinctions
# are the curriculum, because evidence showed focus helps some routes
# and hurts others (brain-desk report 2026-12-14).
SELECTION_RULES = [
    (r'bring me the note titled "', "lookup_title"),
    (r'locate the note titled "', "locate_title"),
    (r"(bring me|locate) NOTE #\d+", "lookup_id"),
    (r"bring me the current note on ", "current_subject"),
    (r"bring me the card for subject ", "card_subject"),
    (r"do you have a current note about .+\?$", "verdict_subject"),
    (r"(bring me the entry for|which entry in the|how many bytes is|"
     r"what is the (first|second) file in the survey|"
     r"how many files are in the|when was the \w+ folder surveyed)",
     "census_lookup"),
    (r"^(remember this|record this|note this)[:\s]", "intake_translate"),
    (r"file this note exactly as given:", "file_exact"),
    (r"(on what date was NOTE #\d+ filed\?|where did NOTE #\d+ come from\?)",
     "stamp_read"),
]


def select_tool(prompt):
    """Teacher selector: last request line decides. Deterministic."""
    lines = [l.strip() for l in prompt.strip().splitlines() if l.strip()]
    last = lines[-1] if lines else ""
    # Plain intake may be multi-sentence with no desk header.
    if not prompt.lstrip().startswith("[") and len(lines) >= 1 and \
            not any(last.startswith(p) for p in
                    ("bring me", "locate", "file this", "do you have",
                     "which", "how many", "what is", "when was",
                     "on what date", "where did")):
        # Only treat as intake if it reads like information to store,
        # not a question.
        if not last.endswith("?"):
            return "intake_translate"
    for pattern, tool in SELECTION_RULES:
        if re.search(pattern, last):
            return tool
    return "full_desk"


def parse_tool_pick(reply):
    m = re.search(r"\[tool:\s*([a-z_]+)\]", reply or "")
    return m.group(1) if m and m.group(1) in TOOLS else None


def score_picks(rows):
    """rows: dicts with expected + reply. Returns exact counts."""
    correct = sum(1 for r in rows
                  if parse_tool_pick(r.get("reply", "")) == r["expected"])
    return {"correct": correct, "total": len(rows),
            "accuracy": (correct / len(rows)) if rows else 0.0}


class KeeperToolDesk:
    """Desk entry point. Since 2026-12-15 this is the mechanical
    desk; the Keeper citizen is off-duty and her brain is untouched.
    ``brain`` arg kept only for call-site compatibility, never used."""

    citizen = "memory-keeper"
    graduated = "brain+tools (Kaream, 2026-12-14)"
    status = "graduated citizen, off-duty (Kaream, 2026-12-15)"
    tools = TOOLS

    def __init__(self, brain=None):
        self._brain = None  # deliberately never loaded
        from keeper_mechanical_desk import MechanicalKeeperDesk
        self._desk_impl = MechanicalKeeperDesk()

    def route(self, prompt):
        tool = select_tool(prompt)
        result = self._desk_impl.route(prompt)
        return {"citizen": self.citizen, "duty": "off-duty",
                "desk": "mechanical", "tool": tool,
                "tool_description": TOOLS[tool],
                "reply": result["reply"]}

    def intake(self, text, store, source="kaream", valid_from=None):
        return self._desk_impl.intake(text, store, source, valid_from)

    def manifest(self):
        return {"citizen": self.citizen, "graduated": self.graduated,
                "status": self.status, "tools": sorted(TOOLS),
                "desk_authority": "algorithm", "brain_in_loop": False,
                "guard": "keeper_form_guard", "school": "closed",
                "selection_authority": "mechanical desk"}


def _selftest():
    cases = [
        ('[desk: x]\nbring me the note titled "Fern Harbor"',
         "lookup_title"),
        ('[desk: x]\nlocate the note titled "Fern Harbor"',
         "locate_title"),
        ("[desk: x]\nbring me NOTE #206", "lookup_id"),
        ("[desk: x]\nlocate NOTE #206", "lookup_id"),
        ("[desk: x]\nbring me the current note on dog feeding",
         "current_subject"),
        ("[desk: x]\nbring me the card for subject dog feeding",
         "card_subject"),
        ("[desk: x]\ndo you have a current note about dog feeding?",
         "verdict_subject"),
        ("[result list_files: census]\nhow many files are in the "
         "harbor survey?", "census_lookup"),
        ("remember this: Mom feeds the dogs at 05:14 PM.",
         "intake_translate"),
        ("file this note exactly as given: id #206; title: Fern Harbor",
         "file_exact"),
        ("[notary receipt: NOTE #260 SAVED]\non what date was "
         "NOTE #260 filed?", "stamp_read"),
        ("[desk: x]\nwhich NOTE number is titled \"Fern Harbor\"?",
         "full_desk"),
    ]
    for prompt, expected in cases:
        got = select_tool(prompt)
        assert got == expected, (prompt, expected, got)
    assert parse_tool_pick("[tool: lookup_title]") == "lookup_title"
    assert parse_tool_pick("[tool: invent_everything]") is None
    m = KeeperToolDesk(brain=object()).manifest()
    assert not m["brain_in_loop"] and m["desk_authority"] == "algorithm" and len(m["tools"]) == len(TOOLS)
    print("keeper_tools selftest PASS")


if __name__ == "__main__":
    _selftest()
