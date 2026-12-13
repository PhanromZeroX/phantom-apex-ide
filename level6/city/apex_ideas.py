"""Apex idea installs — Ghost City, compression intelligence,
Global Workspace, Counterfactual Engine, Delta Engine (2026-12-13).

Kaream: "finish all the installs on the ideas and Aios".
Machinery only, generalized, stable. NO mutation / self-rewriting,
no training, no checkpoints, no citizen brains copied or changed.

All five systems are read-only over live data (snapshot dict +
real ledger entries handed in). Ghost runs simulate on a deep copy
and never touch real state or files. Unsourced values stay None
(rendered — by displays), never invented.
"""

import copy
import hashlib
import json
import math
import os
import zlib
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))


# --------------------------------------------------------------- live data
def load_entries(city_dir):
    """Real Sparks ledger entries from city_dir, or [] honestly."""
    try:
        with open(os.path.join(city_dir, "sparks_ledger.json")) as fh:
            return json.load(fh).get("entries", [])
    except Exception:
        return []


def replay_balances(entries):
    """Same replay rules as sparks.py / apex_persist."""
    bal, escrow = {}, {}
    for e in entries:
        kind, amt, who = e["kind"], int(e["amount"]), e["citizen"]
        if kind in ("mint", "escrow_release", "escrow_refund"):
            bal[who] = bal.get(who, 0) + amt
            if kind in ("escrow_release", "escrow_refund"):
                escrow[e.get("job_id")] = \
                    escrow.get(e.get("job_id"), 0) - amt
        elif kind in ("burn", "escrow_hold"):
            bal[who] = bal.get(who, 0) - amt
            if kind == "escrow_hold":
                escrow[e.get("job_id")] = \
                    escrow.get(e.get("job_id"), 0) + amt
        elif kind == "transfer":
            bal[who] = bal.get(who, 0) - amt
            cp = e.get("counterparty")
            if cp:
                bal[cp] = bal.get(cp, 0) + amt
    escrow = {k: v for k, v in escrow.items() if v}
    return bal, escrow


def state_hash(obj):
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, default=str).encode()).hexdigest()


# ------------------------------------------------------------- a) Ghost City
class GhostCity:
    """What-if simulator over a COPY of city state.

    Copies jobs/Sparks/tools/laws/counters — never citizen brains.
    Plans run only in the ghost; weaknesses come back as Factory
    exam/lesson candidates. Real state is never mutated (the ghost
    holds a deep copy; callers can hash-verify)."""

    def __init__(self, snapshot, entries):
        city = snapshot.get("city", {})
        bal, escrow = replay_balances(entries)
        self.state = {
            "balances": bal,
            "escrow_open": escrow,
            "citizens": [c["id"] for c in city.get("citizens") or []],
            "tools_registered": city.get("tools_registered"),
            "jobs": city.get("jobs"),
            "laws": list(snapshot.get("kernel", {}).get("laws", [])),
            "generation": snapshot.get("generation"),
            "components": sorted(snapshot.get("fabric", {})
                                 .get("components", {})),
        }
        self.source_hash = state_hash(self.state)

    def run_plan(self, plan):
        """plan: [{payer, worker, price, tool, fail?}, ...]"""
        ghost = copy.deepcopy(self.state)
        weaknesses, steps = [], []
        for i, step in enumerate(plan):
            payer, worker = step.get("payer"), step.get("worker")
            price = int(step.get("price", 0))
            bal = ghost["balances"]
            problems = []
            if ghost["citizens"] and payer not in ghost["citizens"] \
                    and payer != "outside-caller":
                problems.append(f"unknown payer {payer!r}")
            if ghost["citizens"] and worker not in ghost["citizens"]:
                problems.append(f"worker {worker!r} is not a citizen")
            if bal.get(payer, 0) < price:
                problems.append(
                    f"insufficient Sparks: {payer} holds "
                    f"{bal.get(payer, 0)}, price {price}")
            if problems:
                weaknesses.append({"step": i, "problems": problems,
                                   "exam_candidate":
                                   f"ghost plan step {i}: "
                                   + "; ".join(problems)})
                steps.append({"step": i, "ok": False,
                              "problems": problems})
                continue
            bal[payer] = bal.get(payer, 0) - price
            if step.get("fail"):
                # failed delivery: escrow refunds payer in ghost too
                bal[payer] += price
                weaknesses.append({
                    "step": i,
                    "problems": ["delivery failed in ghost; "
                                 "escrow refunded"],
                    "exam_candidate":
                    f"verify-before-pay drill for {step.get('tool')}"})
                steps.append({"step": i, "ok": False,
                              "refunded": price})
            else:
                bal[worker] = bal.get(worker, 0) + price
                steps.append({"step": i, "ok": True, "paid": price})
        return {"ok": True, "ghost_balances": ghost["balances"],
                "steps": steps, "weaknesses": weaknesses,
                "exam_candidates": [w["exam_candidate"]
                                    for w in weaknesses],
                "source_hash": self.source_hash,
                "note": "ghost copy only; real state untouched, "
                        "no citizen brains copied"}


def ghost_report(snapshot, entries, plan=None):
    ghost = GhostCity(snapshot, entries)
    if plan is None:
        # Default live plan: cheapest citizen pays checker 5 for
        # calculate — derived from real balances, not invented.
        bal = ghost.state["balances"]
        citizens = [c for c in ghost.state["citizens"]
                    if bal.get(c, 0) >= 5]
        payer = citizens[0] if citizens else "phantom"
        worker = "checker" if payer != "checker" else "phantom"
        plan = [{"payer": payer, "worker": worker, "price": 5,
                 "tool": "calculate"}]
    return ghost.run_plan(plan)


# ------------------------------------------------- b) Compression intelligence
def _compressed_len(text):
    return len(zlib.compress(text.encode(), 9))


def keeper_storage_score(text):
    """Memory Keeper storage hook: how compressible a record is.
    Higher ratio = more redundant = cheaper to store compressed.
    Scoring only — never changes Keeper brain/gates."""
    if not text:
        return {"ok": False, "reason": "empty_record"}
    raw, comp = len(text.encode()), _compressed_len(text)
    return {"ok": True, "raw_bytes": raw, "compressed_bytes": comp,
            "ratio": round(comp / raw, 4) if raw else None,
            "savings_bytes": raw - comp}


def compression_report(entries, alerts=None):
    """Lesson-picking by compression gain + anomaly warning.

    Patterns = bigrams of ledger event kinds. A pattern lesson's
    gain = bytes saved encoding the kind-stream with that pattern
    in the codebook, minus codebook cost. Picking the top pattern
    is the lesson Factory should teach next. Anomalies: seq gaps,
    amount outliers (z>3), unseen kinds vs the known set."""
    kinds = [e["kind"] for e in entries]
    stream = " ".join(kinds)
    base = _compressed_len(stream) if stream else 0
    bigrams = Counter(zip(kinds, kinds[1:]))
    candidates = []
    # MDL gain in symbols: each occurrence encodes 2 symbols as 1
    # (saves n symbols), codebook entry costs 2 symbols. Convert
    # with the stream's real average symbol size. (Raw zlib delta
    # on a tiny stream is all header noise — measured, rejected.)
    avg_symbol = (len(stream.encode()) / len(kinds)) if kinds else 0
    for (a, b), n in bigrams.most_common():
        gain = round((n - 2) * avg_symbol, 1)
        candidates.append({"lesson": f"pattern {a} -> {b}",
                           "occurrences": n, "gain_bytes": gain})
    candidates.sort(key=lambda c: -c["gain_bytes"])
    anomalies = []
    seqs = [e.get("seq") for e in entries if e.get("seq")]
    for prev, cur in zip(seqs, seqs[1:]):
        if cur != prev + 1:
            anomalies.append(f"seq gap {prev} -> {cur}")
    amounts = [int(e["amount"]) for e in entries]
    if len(amounts) >= 4:
        mean = sum(amounts) / len(amounts)
        var = sum((x - mean) ** 2 for x in amounts) / len(amounts)
        sd = math.sqrt(var)
        if sd:
            for e in entries:
                z = abs(int(e["amount"]) - mean) / sd
                if z > 3:
                    anomalies.append(
                        f"amount outlier seq={e.get('seq')} "
                        f"amount={e['amount']} z={z:.1f}")
    known = {"mint", "burn", "escrow_hold", "escrow_release",
             "escrow_refund", "transfer"}
    for kind in sorted(set(kinds) - known):
        anomalies.append(f"unseen event kind {kind!r}")
    return {"ok": True, "entries": len(entries),
            "stream_bytes": len(stream.encode()),
            "compressed_bytes": base,
            "lesson_candidates": candidates[:5],
            "picked_lesson": candidates[0] if candidates else None,
            "anomalies": anomalies,
            "alerts_seen": len(alerts or []),
            "note": "scoring only; no brain/personality/gate "
                    "changes"}


# ------------------------------------------------------ c) Global Workspace
WORKSPACE_WEIGHTS = {"urgency": 0.5, "relevance": 0.3, "novelty": 0.2}


def workspace_round(bids, conductor="phantom"):
    """Citizens bid for the spotlight; Phantom conducts.

    Transparent scoring: 0.5*urgency + 0.3*relevance + 0.2*novelty,
    each 0..1. Winner broadcast city-wide; every loser bid is
    recorded with its score (blackboard-style, nothing hidden)."""
    scored = []
    for bid in bids:
        parts = {k: max(0.0, min(1.0, float(bid.get(k, 0))))
                 for k in WORKSPACE_WEIGHTS}
        score = sum(WORKSPACE_WEIGHTS[k] * parts[k] for k in parts)
        scored.append({**bid, "parts": parts,
                       "score": round(score, 4)})
    scored.sort(key=lambda b: (-b["score"], b["citizen"]))
    winner = scored[0] if scored else None
    return {"ok": bool(scored), "conductor": conductor,
            "weights": dict(WORKSPACE_WEIGHTS),
            "winner": winner,
            "broadcast": (f"spotlight: {winner['citizen']} — "
                          f"{winner.get('topic', '—')}"
                          if winner else None),
            "losers_recorded": scored[1:] if scored else [],
            "all_bids": scored}


def workspace_live_bids(snapshot, entries):
    """Derive bids from live data: active alerts raise urgency,
    Sparks balance is relevance stake, jobs board is the topic."""
    city = snapshot.get("city", {})
    bal, _ = replay_balances(entries)
    alerts = snapshot.get("alerts_active") or []
    bids = []
    for c in city.get("citizens") or []:
        cid = c["id"]
        bids.append({
            "citizen": cid,
            "topic": (f"{len(alerts)} active alert(s)"
                      if alerts else
                      f"{city.get('jobs')} job(s) on city board"),
            "urgency": min(1.0, len(alerts) / 4) if alerts else 0.2,
            "relevance": min(1.0, bal.get(cid, 0) / 30),
            "novelty": 0.5 if cid == "phantom" else 0.3,
        })
    return bids


# --------------------------------------------------- d) Counterfactual Engine
def counterfactual(entries, remove_seq=None, change=None):
    """Accounting counterfactual over the real ledger.

    Structural model = the ledger replay rules themselves. Ask:
    what would balances be if entry `remove_seq` never happened,
    or entry change=(seq, new_amount)? Honest limit: this proves
    ledger mechanics, not real-world causation — removing a mint
    in the model does not prove the city would have acted the
    same without it."""
    bal_now, esc_now = replay_balances(entries)
    modified = []
    for e in entries:
        if remove_seq is not None and e.get("seq") == remove_seq:
            continue
        e2 = dict(e)
        if change and e.get("seq") == change[0]:
            e2["amount"] = int(change[1])
        modified.append(e2)
    bal_cf, esc_cf = replay_balances(modified)
    who = sorted(set(bal_now) | set(bal_cf))
    return {"ok": True, "remove_seq": remove_seq, "change": change,
            "balances_now": bal_now, "balances_counterfactual": bal_cf,
            "delta": {w: bal_cf.get(w, 0) - bal_now.get(w, 0)
                      for w in who},
            "escrow_now": esc_now, "escrow_counterfactual": esc_cf,
            "honest_limit": "ledger-mechanics counterfactual only; "
                            "not a real-world causal claim"}


def explain_balance(entries, citizen):
    """Why is this balance what it is? Contributing entries."""
    bal, _ = replay_balances(entries)
    contrib = []
    for e in entries:
        if e["citizen"] == citizen or \
                e.get("counterparty") == citizen:
            contrib.append({"seq": e.get("seq"), "kind": e["kind"],
                            "amount": e["amount"],
                            "job_id": e.get("job_id")})
    return {"ok": True, "citizen": citizen,
            "balance": bal.get(citizen, 0),
            "contributing_entries": contrib}


# ------------------------------------------------------------- e) Delta Engine
class DeltaLedger:
    """Incremental aggregates over ledger rows, by delta.

    Maintains balances/escrow/kind-counts/totals applying one
    entry at a time (including reversal of an entry), instead of
    replaying the whole ledger. `verify` proves the maintained
    aggregates equal a full recompute."""

    def __init__(self):
        self.balances, self.escrow = {}, {}
        self.kind_counts, self.rows = Counter(), 0
        self.minted = self.burned = 0

    def _apply(self, e, sign):
        kind, amt, who = e["kind"], sign * int(e["amount"]), \
            e["citizen"]
        self.kind_counts[kind] += sign
        self.rows += sign
        if kind == "mint":
            self.balances[who] = self.balances.get(who, 0) + amt
            self.minted += amt
        elif kind == "burn":
            self.balances[who] = self.balances.get(who, 0) - amt
            self.burned += amt
        elif kind == "escrow_hold":
            self.balances[who] = self.balances.get(who, 0) - amt
            j = e.get("job_id")
            self.escrow[j] = self.escrow.get(j, 0) + amt
        elif kind in ("escrow_release", "escrow_refund"):
            self.balances[who] = self.balances.get(who, 0) + amt
            j = e.get("job_id")
            self.escrow[j] = self.escrow.get(j, 0) - amt
        elif kind == "transfer":
            self.balances[who] = self.balances.get(who, 0) - amt
            cp = e.get("counterparty")
            if cp:
                self.balances[cp] = self.balances.get(cp, 0) + amt

    def add(self, entry):
        self._apply(entry, +1)
        return self.aggregates()

    def remove(self, entry):
        self._apply(entry, -1)
        return self.aggregates()

    def aggregates(self):
        return {"balances": {k: v for k, v in
                             sorted(self.balances.items())},
                "escrow_open": {k: v for k, v in
                                sorted(self.escrow.items(),
                                       key=lambda kv: str(kv[0]))
                                if v},
                "kind_counts": dict(sorted(
                    (k, v) for k, v in self.kind_counts.items() if v)),
                "rows": self.rows, "minted": self.minted,
                "burned": self.burned}

    def verify(self, entries):
        bal, esc = replay_balances(entries)
        agg = self.aggregates()
        bal = {k: v for k, v in sorted(bal.items())}
        # zero balances may exist in one view only; compare
        # nonzero-normalized
        norm = lambda d: {k: v for k, v in d.items() if v}
        return {"ok": norm(agg["balances"]) == norm(bal)
                and agg["escrow_open"] ==
                {k: v for k, v in sorted(esc.items(),
                                         key=lambda kv: str(kv[0]))
                 if v}
                and agg["rows"] == len(entries),
                "incremental": agg,
                "full_recompute_balances": bal}


def delta_report(entries):
    delta = DeltaLedger()
    for e in entries:
        delta.add(e)
    return delta.verify(entries)


# ------------------------------------------------------------ snapshot hook
def ideas_snapshot(snapshot, entries):
    """Compact live summary for displays/status. Read-only."""
    comp = compression_report(entries, snapshot.get("alerts_active"))
    ws = workspace_round(workspace_live_bids(snapshot, entries))
    dv = delta_report(entries)
    return {
        "ghost": "ready (copy-only simulator)",
        "compression_picked_lesson":
            (comp["picked_lesson"] or {}).get("lesson"),
        "compression_anomalies": len(comp["anomalies"]),
        "workspace_spotlight":
            (ws["winner"] or {}).get("citizen"),
        "counterfactual": "ready (ledger what-if)",
        "delta_verified": dv["ok"],
        "delta_rows": dv["incremental"]["rows"],
    }
