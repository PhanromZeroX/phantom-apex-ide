"""Phantom City Rehearsal Stage — practice workshops that spend nothing.

Kaream's design (approved 2026-12-03): Phantom practices tool calls
against FAKE workshops that replay REAL captured response shapes —
the Wave 1 live proofs' payloads, stored in rehearsal_fixtures.json —
so he can drill two-turn work (call the tool, then USE what came
back) without burning live credits. The Treasury law made this a
necessity: never drill on live calls.

How it runs: hub.set_stage_mode(True) flips the hub's dispatch for
API tools from workshops.run to stage_dispatch here. The doorway is
unchanged — registry check, the real Data Gate, and the Glove
Fitting contract all still run first; only the final dispatch is
rehearsed. Failure fixtures (empty result, quota error, garbage
payload) rehearse the honest-failure paths too.

run_two_turn() is the drill runner: it stages one scripted scenario
— Phantom calls the tool, the stage returns the named fixture, and
the caller's follow-up checker judges what Phantom does with the
result — then restores the hub's previous stage state.
"""

import copy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = json.loads((HERE / "rehearsal_fixtures.json").read_text())
TOOLS = FIXTURES["tools"]

SCENARIOS = ("success", "empty", "quota_error", "garbage")


def fixture(tool_name, scenario="success"):
    """The raw fixture for one tool + scenario, or None if not staged."""
    return TOOLS.get(tool_name, {}).get(scenario)


def stage_dispatch(name, args=None):
    """The hub's stage-mode dispatch for API tools.

    Returns the fixture for the scenario named in
    args["_stage_scenario"] (default "success"), in the same shape
    workshops.run returns, marked as a stage replay. A tool or
    scenario with no fixture fails honestly instead of improvising.
    """
    args = args or {}
    scenario = str(args.get("_stage_scenario") or "success")
    staged = fixture(name, scenario)
    if staged is None:
        return {
            "ok": False,
            "tool": name,
            "stage": True,
            "error": f"rehearsal: no '{scenario}' fixture staged for {name}",
        }
    out = copy.deepcopy(staged)
    out.update({"tool": name, "stage": True, "scenario": scenario})
    return out


def run_two_turn(tool_name, args, scenario, followup_check):
    """Run one scripted two-turn drill through the real hub doorway.

    Turn 1: hub.call_tool with stage mode on — the call walks the
    registry, the Gate, and the contract, then the stage answers.
    Turn 2: followup_check(result) judges the follow-up (a reply, a
    summary, a next call — whatever the drill scripted). The hub's
    previous stage state is restored afterwards, whatever happens.
    """
    import hub  # lazy: the hub imports this module at its top

    previous = hub.STAGE_MODE
    hub.set_stage_mode(True)
    try:
        call_args = dict(args or {})
        call_args["_stage_scenario"] = scenario
        result = hub.call_tool(tool_name, call_args)
    finally:
        hub.set_stage_mode(previous)
    try:
        followup_ok = bool(followup_check(result))
        followup_error = None
    except Exception as exc:  # a broken checker fails the drill honestly
        followup_ok = False
        followup_error = f"{type(exc).__name__}: {exc}"
    # A drill passes when the follow-up judgment passes; the raw call
    # result rides along so a failed first turn is visible, not hidden.
    out = {
        "tool": tool_name,
        "scenario": scenario,
        "result": result,
        "followup_ok": followup_ok,
        "ok": followup_ok,
    }
    if followup_error:
        out["followup_error"] = followup_error
    return out


if __name__ == "__main__":
    print(stage_dispatch("tavily_search", {}))
    print(stage_dispatch("neon_query", {"_stage_scenario": "empty"}))
    print(stage_dispatch("tavily_search", {"_stage_scenario": "quota_error"}))
