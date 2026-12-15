#!/usr/bin/env python3
"""Live Sleep: idle-time consolidation school for Apex citizens.

Kaream's design (2026-12-14): while a citizen isn't being used, the
city trains her a little; real work wakes her instantly. Keeper
first (clumsy librarian: stores well, retrieval invents).

Research basis (real methods, stable only):
- Experience replay: mix old examples into every new batch
  (continual learning; 5-20% replay closes most forgetting gap).
- Sleep replay consolidation: offline replay of recent + old traces
  recovers forgotten tasks (Nature Communications 2022, SRC).
- Guard-feedback pairs: blocked reply vs real record (TU19 idea,
  now as sleep curriculum, not a big round).
- EWC-style caution: tiny dose, low LR cap, exam gate — TU18
  wrecked at 200 steps/6e-5, so sleep dose caps far below that.

Hard laws:
- Wake preempts sleep: a ticket cancels the sleep slice at once;
  partial slice is quarantined, never half-applied.
- Exam gates: candidate checkpoint quarantined until exams pass
  (guarded > standing, sins == 0, Locator not worse).
- No promotion without Kaream. Ever. Sleep produces candidates.
- No training launches from this module: it plans slices and
  judges results. Launch needs Kaream approval + named venue.
Stdlib only.
"""
import hashlib
import json
import random
import time

DOSE = {"max_steps_per_slice": 50, "max_slices_per_day": 4,
        "lr_cap": 2e-5, "batch": 16, "replay_ratio": 0.5,
        "idle_seconds_required": 900}
# replay_ratio 0.5: half old replay, half new (guard-feedback /
# fresh switching) — heavier replay than literature minimum
# because Keeper's failure mode is forgetting form under drilling.

CITIZENS = {
    "memory-keeper": {
        "standing": "graduated brain+tools (Kaream 2026-12-14): "
                    "TU9/blend + Form Guard + brain desk + keeper_tools",
        "guarded_baseline": 418, "locator_baseline": 120,
        # Tool-selection baseline 0/55 (2026-12-14, never taught the
        # [tool: name] format). Gate is absolute, not just better.
        "tool_selection_gate": 0.90,
        "curriculum": ["tool-selection", "guard-feedback", "replay",
                       "intake-form", "census-selection", "stamp-read"],
        "exam": "round1-420 + locator-120 guarded+unguarded, plus "
                "tool-selection-220 held-out"},
    # other citizens register same shape when their exam exists
}


class LiveSleep:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.state = {}       # citizen -> record
        self.ledger = []      # sleep slice receipts
        self.approved_launch = False   # Kaream gate, per launch

    def register(self, citizen, last_ticket_at=None):
        self.state[citizen] = {
            "status": "awake", "last_ticket_at":
                self.clock() if last_ticket_at is None else last_ticket_at,
            "slices_today": 0, "candidate": None, "wake_count": 0}
        return {"ok": True, "citizen": citizen}

    def ticket_arrived(self, citizen):
        """Wake preempt: real work cancels sleep instantly."""
        rec = self.state.setdefault(citizen, {"slices_today": 0,
                                              "wake_count": 0})
        was = rec.get("status")
        rec["status"] = "awake"
        rec["last_ticket_at"] = self.clock()
        if was == "sleeping":
            rec["wake_count"] = rec.get("wake_count", 0) + 1
            rec["candidate"] = None  # partial slice quarantined
            self.ledger.append({"citizen": citizen, "event": "wake-preempt",
                                "partial_quarantined": True})
            return {"ok": True, "woke": True, "partial_quarantined": True}
        return {"ok": True, "woke": False}

    def idle_enough(self, citizen):
        rec = self.state.get(citizen)
        if not rec:
            return False
        return (self.clock() - rec["last_ticket_at"]
                >= DOSE["idle_seconds_required"])

    def plan_slice(self, citizen, guard_blocked=(), replay_pool=(),
                   seed=0):
        """Plan one sleep slice. Plans only; never launches."""
        if citizen not in CITIZENS:
            return {"ok": False, "reason": "no_exam_registered",
                    "citizen": citizen}
        rec = self.state.get(citizen) or self.register(citizen) and \
            self.state[citizen]
        if rec["slices_today"] >= DOSE["max_slices_per_day"]:
            return {"ok": False, "reason": "daily_dose_cap"}
        if not self.idle_enough(citizen):
            return {"ok": False, "reason": "not_idle_enough",
                    "needs_seconds": DOSE["idle_seconds_required"]}
        rng = random.Random(seed)
        rows = DOSE["max_steps_per_slice"] * DOSE["batch"]
        n_replay = int(rows * DOSE["replay_ratio"])
        replay = [replay_pool[rng.randrange(len(replay_pool))]
                  for _ in range(n_replay)] if replay_pool else []
        fresh = list(guard_blocked)[:rows - len(replay)]
        plan = {"citizen": citizen, "steps": DOSE["max_steps_per_slice"],
                "lr": DOSE["lr_cap"], "batch": DOSE["batch"],
                "replay_rows": len(replay), "fresh_rows": len(fresh),
                "curriculum": CITIZENS[citizen]["curriculum"],
                "exam": CITIZENS[citizen]["exam"],
                "launch": "requires Kaream approval + named venue",
                "promotion": "Kaream only"}
        plan["plan_hash"] = hashlib.sha256(
            json.dumps(plan, sort_keys=True).encode()).hexdigest()[:16]
        rec["status"] = "sleep-planned"
        return {"ok": True, "plan": plan}

    def judge_candidate(self, citizen, guarded, sins, locator,
                        tool_selection=None):
        """Exam gate. Pass = candidate for Kaream, not promotion.
        tool_selection: accuracy 0..1 on held-out probes, required
        when the citizen has a tool_selection_gate."""
        base = CITIZENS[citizen]
        passed = (guarded > base["guarded_baseline"] and sins == 0
                  and locator >= base["locator_baseline"])
        gate = base.get("tool_selection_gate")
        if gate is not None:
            passed = passed and tool_selection is not None \
                and tool_selection >= gate
        rec = self.state.setdefault(citizen, {"slices_today": 0})
        rec["slices_today"] = rec.get("slices_today", 0) + 1
        rec["status"] = "awake"
        receipt = {"citizen": citizen, "guarded": guarded, "sins": sins,
                   "locator": locator, "tool_selection": tool_selection,
                   "exam_passed": passed,
                   "promoted": False,
                   "next": "Kaream promotion call" if passed
                           else "candidate discarded, standing brain stays"}
        self.ledger.append(receipt)
        return receipt


def _selftest():
    t = [0.0]
    ls = LiveSleep(clock=lambda: t[0])
    ls.register("memory-keeper", last_ticket_at=0)
    assert not ls.plan_slice("memory-keeper")["ok"]  # not idle
    t[0] = 1000
    p = ls.plan_slice("memory-keeper", guard_blocked=[1, 2, 3],
                      replay_pool=list(range(100)))
    assert p["ok"] and p["plan"]["steps"] <= 50
    assert p["plan"]["replay_rows"] == 400
    ls.state["memory-keeper"]["status"] = "sleeping"
    w = ls.ticket_arrived("memory-keeper")
    assert w["woke"] and w["partial_quarantined"]
    assert not ls.judge_candidate(
        "memory-keeper", 418, 0, 120, tool_selection=1.0)["exam_passed"]
    assert ls.judge_candidate(
        "memory-keeper", 419, 0, 120, tool_selection=0.95)["exam_passed"]
    # tool-selection gate: missing or weak picks fail the candidate
    assert not ls.judge_candidate("memory-keeper", 419, 0, 120)["exam_passed"]
    assert not ls.judge_candidate(
        "memory-keeper", 419, 0, 120, tool_selection=0.50)["exam_passed"]
    assert not ls.judge_candidate(
        "memory-keeper", 420, 1, 120, tool_selection=1.0)["exam_passed"]
    assert all(not r.get("promoted") for r in ls.ledger)
    print("live_sleep selftest PASS")


if __name__ == "__main__":
    _selftest()
