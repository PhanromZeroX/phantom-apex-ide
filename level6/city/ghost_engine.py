"""Ghost City Engine — full what-if simulation (2026-12-15).

Kaream ordered the shelved installs finished. The old GhostCity
copied balances/citizens/tools/jobs/laws/components but run_plan
only used citizens+balances. This engine simulates the whole
copied city on a deep copy — real state is never mutated:

  * tools + permissions: registry tools (live status, worker
    district tool lists), AIOS ticket tools + required capability,
    custom-function capabilities, revoked keys, fabric component
    existence/enabled/permissions;
  * escrow holds: pay steps hold then release/refund; explicit
    hold/release/refund actions settle named jobs; escrow opened
    by the plan and left open is a weakness;
  * Sparks daily budget: AIOS cap + today's spent per payer,
    counted before money, released on failed delivery, day_offset
    rolls the day;
  * laws: standing city laws derived from real config (daily
    budget cap, kernel mint cap, no self-dealing, verify-before-
    pay, registered-tools-only). Named kernel laws whose function
    is not in the snapshot are reported laws_unchecked, honestly —
    a name alone is not simulated as if its rule were known;
  * components/generation: min_generation gates, install actions
    bump the ghost generation and add/update components
    (downgrades refused);
  * jobs board: steps naming a settled/refused board job are
    weaknesses; new job ids join the ghost board.

Weaknesses come back structured, one per problem, and exam
candidates are {weakness, subject, source_step, ...} where the
subject is a real Factory foundry template the weakness selects
(SUBJECT_FOR_WEAKNESS) — the wire casts that subject, never a
hardcoded one. Multi-plan compare ranks by weakness count, then
settled Sparks volume, then Sparks delta.

Equipment only: no training, no citizen brains copied, no money
moves outside the ghost. Persistence is an append-only tenant
ledger (ghost_runs.jsonl) written by callers after verification.
"""

import copy
import hashlib
import json
import os
import uuid
from datetime import datetime
from pathlib import Path

# Weakness kind -> Factory foundry subject it selects. Money-math
# weaknesses drill arithmetic; registry/permission ordering drills
# sorting; a failed delivery drills ordered sequence checking;
# unknown names drill careful reading (word_length); self-dealing
# drills even/odd separation of payer vs worker (even_sum).
SUBJECT_FOR_WEAKNESS = {
    "insufficient_sparks": "arithmetic",
    "daily_budget_exceeded": "arithmetic",
    "escrow_over_release": "arithmetic",
    "escrow_unknown_job": "arithmetic",
    "escrow_left_open": "arithmetic",
    "mint_cap_exceeded": "arithmetic",
    "invalid_price": "arithmetic",
    "delivery_failed": "sequence",
    "unknown_tool": "sorting",
    "tool_not_live": "sorting",
    "tool_not_in_worker_districts": "sorting",
    "permission_denied": "sorting",
    "component_missing": "sorting",
    "component_disabled": "sorting",
    "component_downgrade": "sorting",
    "generation_too_low": "sorting",
    "job_not_open": "sorting",
    "unknown_action": "sorting",
    "unknown_payer": "word_length",
    "worker_not_citizen": "word_length",
    "self_dealing": "even_sum",
    "law_violation": "sorting",
}

# Weakness kinds whose shape fits a Factory lesson-press row
# (factory.FAILURE_LESSONS closed list). Anything else is skipped
# by name — never force-pressed into a shape it does not fit.
LESSON_FAILURE_CODE = {
    "delivery_failed": "verify_failed",
    "self_dealing": "self_dealing",
    "worker_not_citizen": "no_worker_registered",
}

STANDING_LAWS = (
    "daily_sparks_budget_cap",
    "kernel_mint_cap",
    "no_self_dealing",
    "verify_before_pay",
    "registered_tools_only",
)

GHOST_LEDGER_NAME = "ghost_runs.jsonl"


def state_hash(obj):
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, default=str).encode()).hexdigest()


def _ver(version):
    parts = []
    for piece in str(version or "0").split("."):
        digits = "".join(c for c in piece if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


class GhostEngine:
    """What-if simulator over a deep copy of city state.

    `state` is built by apex_ideas.GhostCity from a snapshot +
    ledger entries; every field is copied, so running plans can
    never mutate the caller's snapshot, entries, or real files.
    """

    def __init__(self, state):
        self.state = copy.deepcopy(state)
        self.source_hash = state_hash(self.state)

    # ---------------------------------------------------------- helpers
    def _district_tools(self, ghost, citizen_id):
        citizen = next((c for c in ghost["citizens"]
                        if c.get("id") == citizen_id), None)
        if citizen is None:
            return None
        allowed = set()
        by_id = {d.get("id"): d for d in ghost["districts"]}
        for district_id in citizen.get("districts") or []:
            allowed.update(by_id.get(district_id, {}).get("tools")
                           or [])
        return allowed

    def run_plan(self, plan):
        """Run one plan in the ghost. Plan steps are dicts:

        pay (default): {payer, worker, price, tool, fail?,
          job_id?, component?, permission?, capability?,
          capabilities?, min_generation?, day_offset?}
        {action: "hold", payer, price, job_id}
        {action: "release"|"refund", job_id, worker|payer, price?}
        {action: "mint", citizen, amount}
        {action: "install", component, version, permissions?}
        {action: "register_tool", tool, capability}
        {action: "revoke_key", holder, capability}
        """
        ghost = copy.deepcopy(self.state)
        initial_balances = dict(ghost["balances"])
        citizens = [c.get("id") for c in ghost["citizens"]]
        registry_tools = {t.get("name"): t for t in ghost["tools"]}
        budget = ghost["budget"]
        cap = budget.get("cap")
        if cap is None:
            cap = 40
        spent = dict(budget.get("spent") or {})
        day_offset = 0
        weaknesses, steps = [], []
        settled_sparks = 0
        opened_escrow = {}   # job_id -> source step (plan-opened)

        def weaken(step_i, kind, problem, step):
            weaknesses.append({
                "step": step_i, "kind": kind, "problem": problem,
                "payer": step.get("payer"),
                "worker": step.get("worker"),
                "tool": step.get("tool")})

        for i, raw_step in enumerate(plan or []):
            step = dict(raw_step) if isinstance(raw_step, dict) \
                else {}
            action = step.get("action") or "pay"
            payer, worker = step.get("payer"), step.get("worker")
            tool = step.get("tool")
            price = step.get("price", step.get("amount", 0))
            problems_before = len(weaknesses)
            record = {"step": i, "action": action, "payer": payer,
                      "worker": worker, "tool": tool,
                      "price": price}

            # Day rollover resets the daily budget (ghost only).
            step_day = step.get("day_offset")
            if isinstance(step_day, int) and step_day > day_offset:
                day_offset = step_day
                spent = {}
                record["budget_day_rolled"] = day_offset

            if not isinstance(price, int) or isinstance(price, bool) \
                    or price < 0:
                weaken(i, "invalid_price",
                       f"price {price!r} is not a non-negative "
                       f"integer", step)
                price = 0
            record["price"] = price

            # ---- generation / component gates (every action)
            min_gen = step.get("min_generation")
            if isinstance(min_gen, int) \
                    and (ghost["generation"] or 0) < min_gen:
                weaken(i, "generation_too_low",
                       f"ghost generation {ghost['generation']} "
                       f"< required {min_gen}", step)
            component = step.get("component")
            if component and action != "install":
                comp = ghost["components"].get(component)
                if comp is None:
                    weaken(i, "component_missing",
                           f"component {component!r} is not "
                           f"installed in the ghost", step)
                elif not comp.get("enabled", True):
                    weaken(i, "component_disabled",
                           f"component {component!r} is disabled",
                           step)
                elif step.get("permission") and \
                        step["permission"] not in \
                        (comp.get("permissions") or []):
                    weaken(i, "permission_denied",
                           f"component {component!r} has no "
                           f"{step['permission']!r} permission",
                           step)

            if action == "install":
                name = component or step.get("name")
                version = str(step.get("version") or "1.0.0")
                existing = ghost["components"].get(name)
                if not name:
                    weaken(i, "component_missing",
                           "install step names no component", step)
                elif existing and _ver(version) < \
                        _ver(existing.get("version")):
                    weaken(i, "component_downgrade",
                           f"{name} {version} downgrades "
                           f"{existing.get('version')}", step)
                if len(weaknesses) == problems_before and name:
                    ghost["components"][name] = {
                        "version": version, "enabled": True,
                        "permissions": list(
                            step.get("permissions") or ["syscall"])}
                    ghost["generation"] = \
                        (ghost["generation"] or 0) + 1
                    record["installed"] = {
                        "component": name, "version": version,
                        "generation": ghost["generation"]}
            elif action == "register_tool":
                if not tool:
                    weaken(i, "unknown_tool",
                           "register_tool names no tool", step)
                else:
                    ghost["aios_tools"][tool] = \
                        step.get("capability") or "tool.call"
                    record["registered_tool"] = tool
            elif action == "revoke_key":
                holder = step.get("holder") or worker
                capability = step.get("capability")
                ghost["revoked_keys"].append(
                    {"holder": holder, "capability": capability})
                record["revoked"] = {"holder": holder,
                                     "capability": capability}
            elif action == "mint":
                citizen = step.get("citizen") or worker or payer
                minted = ghost.get("sparks_minted") or 0
                sparks_cap = ghost.get("sparks_cap")
                if sparks_cap is not None and \
                        minted + price > sparks_cap:
                    weaken(i, "mint_cap_exceeded",
                           f"mint {price} would pass kernel cap "
                           f"{sparks_cap} (minted {minted})", step)
                if len(weaknesses) == problems_before:
                    ghost["sparks_minted"] = minted + price
                    ghost["balances"][citizen] = \
                        ghost["balances"].get(citizen, 0) + price
                    record["minted"] = price
            elif action in ("hold", "release", "refund"):
                job_id = step.get("job_id") or f"ghost-step-{i}"
                record["job_id"] = job_id
                if action == "hold":
                    if citizens and payer not in citizens \
                            and payer != "outside-caller":
                        weaken(i, "unknown_payer",
                               f"unknown payer {payer!r}", step)
                    if ghost["balances"].get(payer, 0) < price:
                        weaken(i, "insufficient_sparks",
                               f"insufficient Sparks: {payer} "
                               f"holds "
                               f"{ghost['balances'].get(payer, 0)},"
                               f" price {price}", step)
                    if spent.get(payer, 0) + price > cap:
                        weaken(i, "daily_budget_exceeded",
                               f"{payer} daily budget: spent "
                               f"{spent.get(payer, 0)} + {price} "
                               f"> cap {cap}", step)
                    if len(weaknesses) == problems_before:
                        ghost["balances"][payer] = \
                            ghost["balances"].get(payer, 0) - price
                        ghost["escrow_open"][job_id] = \
                            ghost["escrow_open"].get(job_id, 0) \
                            + price
                        spent[payer] = spent.get(payer, 0) + price
                        opened_escrow.setdefault(job_id, i)
                        record["escrow"] = {"held": price,
                                            "open_after":
                                            ghost["escrow_open"]
                                            [job_id]}
                else:
                    open_amt = ghost["escrow_open"].get(job_id, 0)
                    amount = price or open_amt
                    payee = worker if action == "release" else \
                        (payer or worker)
                    if job_id not in ghost["escrow_open"]:
                        weaken(i, "escrow_unknown_job",
                               f"no open escrow for job "
                               f"{job_id!r}", step)
                    elif amount > open_amt:
                        weaken(i, "escrow_over_release",
                               f"{action} {amount} > open escrow "
                               f"{open_amt} for {job_id!r}", step)
                    if len(weaknesses) == problems_before:
                        ghost["escrow_open"][job_id] = \
                            open_amt - amount
                        if not ghost["escrow_open"][job_id]:
                            del ghost["escrow_open"][job_id]
                            opened_escrow.pop(job_id, None)
                        ghost["balances"][payee] = \
                            ghost["balances"].get(payee, 0) + amount
                        if action == "release":
                            settled_sparks += amount
                        record["escrow"] = {
                            action + "d" if action == "release"
                            else "refunded": amount,
                            "open_after":
                            ghost["escrow_open"].get(job_id, 0)}
            elif action == "pay":
                job_id = step.get("job_id") or f"ghost-step-{i}"
                record["job_id"] = job_id
                # citizens / self-dealing law
                if citizens and payer not in citizens \
                        and payer != "outside-caller":
                    weaken(i, "unknown_payer",
                           f"unknown payer {payer!r}", step)
                if citizens and worker not in citizens:
                    weaken(i, "worker_not_citizen",
                           f"worker {worker!r} is not a citizen",
                           step)
                if payer is not None and payer == worker \
                        and price > 0:
                    weaken(i, "self_dealing",
                           f"paid step dispatched back to its "
                           f"own payer {payer!r}", step)
                # jobs board
                board = {j.get("id"): j for j in ghost["jobs"]}
                if step.get("job_id") in board and \
                        board[step["job_id"]].get("state") in \
                        ("settled", "settled_verified", "refused",
                         "completed", "cancelled", "failed"):
                    weaken(i, "job_not_open",
                           f"board job {step['job_id']!r} is "
                           f"{board[step['job_id']].get('state')},"
                           f" not open", step)
                # tools + permissions
                required_cap = None
                if tool is not None:
                    in_registry = tool in registry_tools
                    in_aios = tool in ghost["aios_tools"]
                    in_functions = tool in ghost["functions"]
                    if not (in_registry or in_aios or in_functions):
                        weaken(i, "unknown_tool",
                               f"tool {tool!r} is not registered "
                               f"(registered-tools-only law)",
                               step)
                    else:
                        if in_registry and registry_tools[tool] \
                                .get("status") not in (None, "live"):
                            weaken(i, "tool_not_live",
                                   f"tool {tool!r} status is "
                                   f"{registry_tools[tool].get('status')!r}",
                                   step)
                        if in_registry and worker in citizens:
                            allowed = self._district_tools(
                                ghost, worker)
                            if allowed is not None and \
                                    tool not in allowed:
                                weaken(
                                    i,
                                    "tool_not_in_worker_districts",
                                    f"tool {tool!r} is not in "
                                    f"{worker}'s districts",
                                    step)
                        if in_aios:
                            required_cap = ghost["aios_tools"][tool]
                        elif in_functions:
                            required_cap = \
                                ghost["functions"][tool].get(
                                    "capability")
                        held = step.get("capabilities")
                        presented = step.get("capability")
                        if required_cap and held is not None \
                                and required_cap not in held:
                            weaken(i, "permission_denied",
                                   f"worker holds {held}, tool "
                                   f"{tool!r} needs "
                                   f"{required_cap!r}", step)
                        if required_cap and presented is not None \
                                and presented != required_cap:
                            weaken(i, "permission_denied",
                                   f"presented capability "
                                   f"{presented!r} != required "
                                   f"{required_cap!r} for "
                                   f"{tool!r}", step)
                        revoked = {(r.get("holder"),
                                    r.get("capability"))
                                   for r in ghost["revoked_keys"]}
                        for cap_needed in (required_cap,
                                           step.get("permission")):
                            if cap_needed and \
                                    (worker, cap_needed) in revoked:
                                weaken(i, "permission_denied",
                                       f"{cap_needed!r} key for "
                                       f"{worker} is revoked",
                                       step)
                # money + budget, prechecks before escrow
                if ghost["balances"].get(payer, 0) < price:
                    weaken(i, "insufficient_sparks",
                           f"insufficient Sparks: {payer} holds "
                           f"{ghost['balances'].get(payer, 0)}, "
                           f"price {price}", step)
                if spent.get(payer, 0) + price > cap:
                    weaken(i, "daily_budget_exceeded",
                           f"{payer} daily budget: spent "
                           f"{spent.get(payer, 0)} + {price} > "
                           f"cap {cap}", step)

                if len(weaknesses) == problems_before:
                    # Escrow hold, then verify-before-pay:
                    # failed delivery refunds, never pays.
                    ghost["balances"][payer] = \
                        ghost["balances"].get(payer, 0) - price
                    ghost["escrow_open"][job_id] = \
                        ghost["escrow_open"].get(job_id, 0) + price
                    spent[payer] = spent.get(payer, 0) + price
                    ghost["escrow_open"][job_id] -= price
                    if not ghost["escrow_open"][job_id]:
                        del ghost["escrow_open"][job_id]
                    if step.get("fail"):
                        ghost["balances"][payer] += price
                        spent[payer] = max(
                            0, spent.get(payer, 0) - price)
                        weaken(i, "delivery_failed",
                               "delivery failed in ghost; "
                               "escrow refunded", step)
                        record["refunded"] = price
                        record["escrow"] = {"held": price,
                                            "refunded": price,
                                            "open_after": 0}
                    else:
                        ghost["balances"][worker] = \
                            ghost["balances"].get(worker, 0) + price
                        settled_sparks += price
                        record["paid"] = price
                        record["escrow"] = {"held": price,
                                            "released": price,
                                            "open_after": 0}
                    if step.get("job_id") and \
                            step["job_id"] not in \
                            {j.get("id") for j in ghost["jobs"]}:
                        ghost["jobs"].append(
                            {"id": step["job_id"],
                             "state": "settled"
                             if not step.get("fail") else "refused",
                             "price": price, "citizen": worker,
                             "requester": payer})
            else:
                weaken(i, "unknown_action",
                       f"unknown ghost action {action!r}", step)

            record["ok"] = len(weaknesses) == problems_before
            record["problems"] = [w["problem"] for w in
                                  weaknesses[problems_before:]]
            record["budget"] = {"cap": cap,
                                "payer_spent": spent.get(payer, 0),
                                "day_offset": day_offset}
            record["generation_after"] = ghost["generation"]
            steps.append(record)

        # Escrow the plan opened and never settled.
        for job_id, source_step in sorted(opened_escrow.items()):
            if ghost["escrow_open"].get(job_id):
                weaknesses.append({
                    "step": source_step, "kind": "escrow_left_open",
                    "problem": f"escrow for {job_id!r} left open: "
                               f"{ghost['escrow_open'][job_id]}",
                    "payer": None, "worker": None, "tool": None})

        candidates = [{
            "weakness": w["kind"],
            "subject": SUBJECT_FOR_WEAKNESS.get(w["kind"],
                                               "arithmetic"),
            "source_step": w["step"],
            "detail": w["problem"],
            "tool": w.get("tool"),
            "payer": w.get("payer"),
            "worker": w.get("worker"),
        } for w in weaknesses]

        who = sorted(set(initial_balances) | set(ghost["balances"]))
        sparks_delta = {w: ghost["balances"].get(w, 0)
                        - initial_balances.get(w, 0) for w in who}
        named_laws = list(ghost["laws"])
        return {
            "ok": True,
            "ghost_balances": ghost["balances"],
            "initial_balances": initial_balances,
            "sparks_delta": sparks_delta,
            "sparks_delta_total": sum(sparks_delta.values()),
            "settled_sparks": settled_sparks,
            "steps": steps,
            "weaknesses": weaknesses,
            "weakness_count": len(weaknesses),
            "exam_candidates": candidates,
            "ghost_escrow_open": ghost["escrow_open"],
            "ghost_budget": {"day": budget.get("day"), "cap": cap,
                             "spent": spent,
                             "day_offset": day_offset},
            "ghost_generation": ghost["generation"],
            "ghost_components": sorted(ghost["components"]),
            "components_changed": sorted(
                name for name, comp in ghost["components"].items()
                if self.state["components"].get(name) != comp),
            "laws_simulated": list(STANDING_LAWS),
            "laws_unchecked": [name for name in named_laws
                               if name not in STANDING_LAWS],
            "source_hash": self.source_hash,
            "note": "ghost copy only; real state untouched, "
                    "no citizen brains copied",
        }

    def compare_plans(self, plans):
        """Rank named plans: fewest weaknesses, then most settled
        Sparks, then largest Sparks delta, then name (stable)."""
        if isinstance(plans, dict):
            items = [{"name": name, "plan": plan}
                     for name, plan in plans.items()]
        else:
            items = [{"name": entry.get("name") or f"plan-{n}",
                      "plan": entry.get("plan") or []}
                     for n, entry in enumerate(plans or [])]
        ranking = []
        for entry in items:
            result = self.run_plan(entry["plan"])
            ranking.append({
                "name": entry["name"],
                "plan": entry["plan"],
                "weakness_count": result["weakness_count"],
                "weaknesses": result["weaknesses"],
                "exam_candidates": result["exam_candidates"],
                "ghost_balances": result["ghost_balances"],
                "sparks_delta": result["sparks_delta"],
                "sparks_delta_total": result["sparks_delta_total"],
                "settled_sparks": result["settled_sparks"],
                "ghost_escrow_open": result["ghost_escrow_open"],
                "ghost_generation": result["ghost_generation"],
                "steps": result["steps"],
            })
        ranking.sort(key=lambda r: (r["weakness_count"],
                                    -r["settled_sparks"],
                                    -r["sparks_delta_total"],
                                    r["name"]))
        for rank, entry in enumerate(ranking, 1):
            entry["rank"] = rank
        return {"ok": bool(ranking), "ranking": ranking,
                "winner": ranking[0]["name"] if ranking else None,
                "ranked_by": "weakness_count asc, settled_sparks "
                             "desc, sparks_delta_total desc, name",
                "source_hash": self.source_hash}


def lesson_rows_for_candidates(candidates, ticket_id,
                               label="ghost_factory"):
    """Split candidates into pressable Learn rows + named skips.

    Only weakness kinds whose shape fits factory.FAILURE_LESSONS
    become rows; the press itself (inspector gate, duplicate
    fingerprints) is factory.LessonPress, run by the caller only
    after the ghost ticket's Verify has passed.
    """
    rows, skipped = [], []
    for candidate in candidates or []:
        code = LESSON_FAILURE_CODE.get(candidate.get("weakness"))
        if code is None:
            skipped.append({
                "weakness": candidate.get("weakness"),
                "source_step": candidate.get("source_step"),
                "reason": "shape_not_pressable"})
            continue
        rows.append({
            "ticket_id": f"{ticket_id}-ghost-step"
                         f"{candidate.get('source_step')}-"
                         f"{candidate.get('weakness')}",
            "label": label,
            "failure_code": code,
            "grade": 0.0,
            "outcome": "failed",
            "lesson_eligible": True,
            "_candidate": candidate,
        })
    return rows, skipped


def append_ghost_run(tenant_dir, record):
    """Append one ghost run to the tenant ledger. Returns receipt."""
    tenant = Path(tenant_dir)
    tenant.mkdir(parents=True, exist_ok=True)
    path = tenant / GHOST_LEDGER_NAME
    row = dict(record)
    row.setdefault("run_id", "ghost-" + uuid.uuid4().hex[:12])
    row.setdefault("at", datetime.now().isoformat(timespec="seconds"))
    with path.open("a") as handle:
        handle.write(json.dumps(row, sort_keys=True,
                                default=str) + "\n")
    return {"persisted": True, "path": str(path),
            "run_id": row["run_id"]}


def read_ghost_runs(tenant_dir):
    path = Path(tenant_dir) / GHOST_LEDGER_NAME
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows
