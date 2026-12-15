"""Phantom City Factory floor, jobs 3-7 — Category 1 finished.

Kaream's ruling (2026-12-11, finish ordered 2026-12-15): the
Factory runs 20 jobs as equipment, never as a citizen.
factory.py already holds job 1 (exam foundry), job 2 (lesson
press) and job 8 (quality inspector). This module builds the
five missing Category 1 jobs:

  3. Repair bay      — diagnostics over Learn rows. Reports
                       only what verified rows prove; with too
                       little evidence it says so instead of
                       guessing a diagnosis.
  4. Continuing ed   — top-up scheduler over the Live Sleep
                       exam gate (live_sleep.py). Plans only;
                       it never launches training, never
                       promotes. Launch/promotion stay Kaream's.
  5. Data refinery   — JSONL cleaner: malformed lines, exact
                       duplicates, kind conflicts and prefix
                       inconsistencies dropped with named
                       reasons; every kept row md5-fingerprinted.
  6. Husk shop       — body-plan generator. Specs only, no
                       weights, no pretrained adoption; every
                       plan is checked against the size law
                       (amigo husk <= ~2x Phantom, ~19.2M).
  7. Equipment forge — guard registry + conformance checker
                       for the doorway guards (Copy-Lock, Form
                       Guard, Choice Guard). A guard spec that
                       does not conform is refused by name.

Equipment law, same as the rest of the floor: never speaks to
Kaream, never mints Sparks, never invents a grade or a fact.
Ledgers are caller-supplied paths only — this module has no
HERE defaults, so wiring decides where receipts land (the
tenant dir in the CLI wire).
"""

import ast
import hashlib
import json
from datetime import datetime
from pathlib import Path

import live_sleep

# Size law: every amigo husk caps at ~2x Phantom (~19.2M params).
HUSK_CAP_PARAMS = 19_200_000
PHANTOM_PARAMS_APPROX = 9_600_000

REFUSAL_STATUSES = (
    "insufficient_evidence",
    "no_exam_registered",
    "not_idle_enough",
    "daily_dose_cap",
    "malformed_spec",
    "over_husk_cap",
    "unknown_guard",
    "guard_nonconformant",
    "same_path_refused",
)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _refusal(status, error, **extra):
    result = {"ok": False, "status": status, "error": error}
    result.update(extra)
    return result


def _canonical(value):
    return json.dumps(value, sort_keys=True, default=str)


def _fingerprint(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()[:16]


def _md5(value):
    if isinstance(value, (dict, list)):
        raw = _canonical(value)
    else:
        raw = str(value)
    return hashlib.md5(raw.encode()).hexdigest()


def _is_number(value):
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool)


class _Receipts:
    """Optional append-only receipt ledger (caller path only)."""

    def __init__(self, ledger_path=None):
        self.ledger_path = Path(ledger_path) if ledger_path else None

    def record(self, kind, payload):
        if self.ledger_path is None:
            return None
        row = {"at": _now(), "kind": kind, "payload": payload}
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a") as handle:
            handle.write(json.dumps(row, sort_keys=True,
                                    default=str) + "\n")
        return row


# ---------------------------------------------------------------
# 3. Repair bay
# ---------------------------------------------------------------

# What a verified failure code routes to next. Closed map over
# the pipeline's failure codes; an unknown code is reported as
# unknown, never routed by guesswork.
REPAIR_ROUTES = {
    "verify_failed": "lesson-press + targeted exam re-check",
    "worker_error": "lesson-press; inspect the failing step",
    "no_worker_registered": "register a worker for the label",
    "no_verifier_registered": "register a verifier for the label",
    "self_dealing": "dispatch paid work to another citizen",
    "insufficient_sparks": "fund the payer or lower the price",
    "bad_intake": "fix the ticket cargo at intake",
}


class RepairBay(_Receipts):
    """Diagnostics over Learn rows — evidence in, report out.

    Only verified rows (``lesson_eligible`` — verification
    actually ran) count as evidence. Unverified rows are
    counted and excluded, never diagnosed from. A skill
    (worker+label) is only named weakest with at least
    ``min_samples`` verified rows; below that the report says
    ``insufficient_evidence`` for that call instead of guessing.
    """

    def diagnose(self, rows, citizen=None, min_samples=3):
        if not isinstance(rows, (list, tuple)):
            return _refusal("insufficient_evidence",
                            "repair bay reads a list of Learn rows")
        verified, unverified = [], 0
        for row in rows:
            if isinstance(row, dict) \
                    and row.get("lesson_eligible") is True \
                    and _is_number(row.get("grade")) \
                    and row.get("worker") and row.get("label"):
                if citizen is None or row["worker"] == citizen:
                    verified.append(row)
            elif isinstance(row, dict) and (
                    citizen is None or row.get("worker") == citizen):
                unverified += 1

        skills = {}
        failure_codes = {}
        unknown_codes = {}
        for row in verified:
            key = (row["worker"], row["label"])
            skill = skills.setdefault(key, {
                "citizen": row["worker"], "label": row["label"],
                "samples": 0, "wins": 0, "grade_sum": 0.0,
                "failure_codes": {}})
            skill["samples"] += 1
            skill["grade_sum"] += float(row["grade"])
            if row.get("outcome") == "completed":
                skill["wins"] += 1
            code = row.get("failure_code")
            if code and row.get("outcome") == "failed":
                skill["failure_codes"][code] = \
                    skill["failure_codes"].get(code, 0) + 1
                if code in REPAIR_ROUTES:
                    failure_codes[code] = \
                        failure_codes.get(code, 0) + 1
                else:
                    unknown_codes[code] = \
                        unknown_codes.get(code, 0) + 1

        skill_list = []
        for skill in skills.values():
            skill = dict(skill)
            skill["avg_grade"] = round(
                skill.pop("grade_sum") / skill["samples"], 4)
            skill["pass_rate"] = round(
                skill["wins"] / skill["samples"], 4)
            skill_list.append(skill)
        skill_list.sort(key=lambda s: (s["avg_grade"],
                                       -s["samples"],
                                       s["citizen"], s["label"]))

        eligible = [s for s in skill_list
                    if s["samples"] >= min_samples]
        weakest = eligible[0] if eligible else None
        recommendations = []
        for code, count in sorted(failure_codes.items(),
                                  key=lambda kv: -kv[1]):
            recommendations.append({
                "failure_code": code, "count": count,
                "route": REPAIR_ROUTES[code]})
        if weakest is not None and weakest["avg_grade"] < 1.0:
            recommendations.append({
                "citizen": weakest["citizen"],
                "label": weakest["label"],
                "route": "continuing-ed top-up plan + "
                         "targeted exams for this label"})

        report = {
            "ok": True,
            "status": "diagnosed" if weakest is not None
                      else "insufficient_evidence",
            "citizen": citizen,
            "min_samples": min_samples,
            "verified_rows": len(verified),
            "unverified_rows_excluded": unverified,
            "skills": skill_list,
            "weakest": weakest,
            "failure_codes": failure_codes,
            "unknown_failure_codes": unknown_codes,
            "recommendations": recommendations,
            "guessed": False,
        }
        report["fingerprint"] = _fingerprint({
            "verified": [(r.get("ticket_id"), r["worker"],
                          r["label"], r["grade"],
                          r.get("failure_code"))
                         for r in verified],
            "citizen": citizen, "min_samples": min_samples})
        self.record("repair_diagnosis", {
            "fingerprint": report["fingerprint"],
            "status": report["status"],
            "verified_rows": len(verified)})
        return report


# ---------------------------------------------------------------
# 4. Continuing ed (top-up scheduler over the Live Sleep gate)
# ---------------------------------------------------------------

class ContinuingEd(_Receipts):
    """Schedules top-up plans; never launches training.

    Wraps live_sleep.LiveSleep with an injected clock so idle
    time and slices-today are explicit inputs, not wall-clock
    luck. The exam gate is live_sleep's own judge_candidate —
    a passing candidate is still only a candidate; promotion
    is Kaream's call, and launching needs his approval plus a
    named venue. Citizens with no registered exam are refused
    honestly (``no_exam_registered``), never planned blind.
    """

    def __init__(self, ledger_path=None):
        super().__init__(ledger_path)
        self._clock = [1_000_000.0]

    def plan(self, citizen, idle_seconds=0, slices_today=0,
             guard_blocked=(), replay_pool=(), focus=None,
             candidate_scores=None, seed=0):
        sleep = live_sleep.LiveSleep(clock=lambda: self._clock[0])
        sleep.register(
            citizen,
            last_ticket_at=self._clock[0] - float(idle_seconds))
        sleep.state[citizen]["slices_today"] = int(slices_today)
        planned = sleep.plan_slice(
            citizen, guard_blocked=list(guard_blocked),
            replay_pool=list(replay_pool), seed=seed)
        if not planned.get("ok"):
            return _refusal(
                planned.get("reason", "no_exam_registered"),
                f"continuing ed cannot plan a top-up for "
                f"{citizen}: {planned.get('reason')}",
                citizen=citizen, plan_only=True,
                launches_training=False,
                dose=dict(live_sleep.DOSE))
        result = {
            "ok": True,
            "citizen": citizen,
            "focus": focus,
            "plan": planned["plan"],
            "plan_only": True,
            "launches_training": False,
            "launch": "requires Kaream approval + named venue",
            "promotion": "Kaream only",
            "dose": dict(live_sleep.DOSE),
        }
        if candidate_scores is not None:
            # Exam gate judgement only; promoted stays False.
            result["exam_gate"] = sleep.judge_candidate(
                citizen,
                guarded=candidate_scores["guarded"],
                sins=candidate_scores["sins"],
                locator=candidate_scores["locator"],
                tool_selection=candidate_scores.get(
                    "tool_selection"))
        self.record("continuing_ed_plan", {
            "citizen": citizen, "focus": focus,
            "plan_hash": planned["plan"]["plan_hash"]})
        return result

    def schedule(self, requests):
        """Plan for several citizens, longest-idle first."""
        ordered = sorted(
            requests,
            key=lambda r: -float(r.get("idle_seconds", 0)))
        plans = [self.plan(**request) for request in ordered]
        return {"ok": True, "plans": plans,
                "planned": sum(1 for p in plans if p["ok"]),
                "refused": sum(1 for p in plans if not p["ok"]),
                "launches_training": False}


# ---------------------------------------------------------------
# 5. Data refinery
# ---------------------------------------------------------------

class DataRefinery(_Receipts):
    """JSONL cleaner with named drops and md5 fingerprints.

    Rules, in input order (first occurrence wins):
      * malformed_json / not_an_object — unparseable rows.
      * missing_required — a required field absent or blank.
      * duplicate — canonical-JSON md5 already kept.
      * kind_conflict — same identity (``id`` else prompt/text)
        already kept under a different ``kind``.
      * prefix_conflict — prompt/text is a proper prefix of a
        kept row's (or vice versa) while the target differs:
        same prefix, two continuations — inconsistent training
        signal, the later row drops.
    Kept rows are whitespace-trimmed on string fields and each
    carries ``_md5``; ``dataset_md5`` fingerprints the kept set.
    """

    def refine(self, rows, required_fields=("prompt", "target"),
               identity_field=None, kind_field="kind",
               text_field="prompt", target_field="target"):
        kept, dropped = [], []
        kept_md5 = set()
        identity_kinds = {}

        def drop(index, reason, **extra):
            entry = {"index": index, "reason": reason}
            entry.update(extra)
            dropped.append(entry)

        for index, raw in enumerate(rows):
            row = raw
            if isinstance(raw, str):
                if not raw.strip():
                    drop(index, "malformed_json")
                    continue
                try:
                    row = json.loads(raw)
                except ValueError:
                    drop(index, "malformed_json")
                    continue
            if not isinstance(row, dict):
                drop(index, "not_an_object")
                continue
            row = {k: (v.strip() if isinstance(v, str) else v)
                   for k, v in row.items()}
            missing = [f for f in required_fields
                       if row.get(f) is None
                       or (isinstance(row.get(f), str)
                           and not row[f].strip())]
            if missing:
                drop(index, "missing_required", fields=missing)
                continue
            row_md5 = _md5(row)
            if row_md5 in kept_md5:
                drop(index, "duplicate", md5=row_md5)
                continue
            identity = None
            if identity_field and row.get(identity_field) is not None:
                identity = str(row[identity_field])
            elif row.get("id") is not None:
                identity = str(row["id"])
            elif isinstance(row.get(text_field), str):
                identity = row[text_field]
            kind = row.get(kind_field)
            if identity is not None and kind is not None:
                seen_kind = identity_kinds.get(identity)
                if seen_kind is not None and seen_kind != kind:
                    drop(index, "kind_conflict", identity=identity,
                         kept_kind=seen_kind, dropped_kind=kind)
                    continue
            text = row.get(text_field)
            target = row.get(target_field)
            conflict = None
            if isinstance(text, str) and text:
                for other in kept:
                    other_text = other.get(text_field)
                    if not isinstance(other_text, str) \
                            or not other_text \
                            or other_text == text:
                        continue
                    if (text.startswith(other_text)
                            or other_text.startswith(text)) \
                            and other.get(target_field) != target:
                        conflict = other
                        break
            if conflict is not None:
                drop(index, "prefix_conflict",
                     conflicts_with_md5=conflict["_md5"])
                continue
            if identity is not None and kind is not None:
                identity_kinds.setdefault(identity, kind)
            kept_md5.add(row_md5)
            kept.append(dict(row, _md5=row_md5))

        result = {
            "ok": True,
            "kept": kept,
            "kept_count": len(kept),
            "dropped": dropped,
            "dropped_count": len(dropped),
            "dataset_md5": _md5("".join(
                row["_md5"] for row in kept)),
        }
        self.record("data_refined", {
            "kept_count": len(kept),
            "dropped_count": len(dropped),
            "dataset_md5": result["dataset_md5"]})
        return result

    def refine_file(self, in_path, out_path, **kwargs):
        in_path, out_path = Path(in_path), Path(out_path)
        if in_path.resolve() == out_path.resolve():
            return _refusal(
                "same_path_refused",
                "refinery never overwrites its own input")
        lines = in_path.read_text().splitlines() \
            if in_path.exists() else []
        result = self.refine(lines, **kwargs)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w") as handle:
            for row in result["kept"]:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
        result["out_path"] = str(out_path)
        return result


# ---------------------------------------------------------------
# 6. Husk shop
# ---------------------------------------------------------------

def husk_params(d_model, layers, vocab, context=1024):
    """Parameter count of a decoder body plan (spec arithmetic).

    Token embedding vocab*d (tied head), position embedding
    context*d, per layer attention 4d^2 + MLP 8d^2 (4x hidden,
    two matrices) + norms/biases rounded as 13d. The same
    formula grades every plan, so the cap check is checkable.
    """
    d = int(d_model)
    embedding = int(vocab) * d + int(context) * d
    per_layer = 12 * d * d + 13 * d
    return embedding + int(layers) * per_layer + d


class HuskShop(_Receipts):
    """Body-plan generator under the ~19.2M size law.

    Specs only: a plan names shapes and counts, never weights,
    and ``from_scratch`` is always True — no pretrained-brain
    adoption, body plans only. Over-cap requests are refused
    with the computed count and the largest d_model (multiple
    of 64) that would fit the same layers/vocab/context.
    """

    def design(self, name, role="amigo", d_model=384, layers=6,
               heads=6, vocab=8192, context=1024):
        problem = None
        if not isinstance(name, str) or not name.strip():
            problem = "a husk plan needs a name"
        for field, value in (("d_model", d_model),
                             ("layers", layers), ("heads", heads),
                             ("vocab", vocab), ("context", context)):
            if problem is None and (not isinstance(value, int)
                                    or isinstance(value, bool)
                                    or value < 1):
                problem = f"{field} is a positive whole number"
        if problem is None and d_model % heads != 0:
            problem = "heads must divide d_model evenly"
        if problem:
            return _refusal("malformed_spec", problem)
        params = husk_params(d_model, layers, vocab, context)
        if params > HUSK_CAP_PARAMS:
            fitting = None
            for candidate in range(d_model - d_model % 64, 63, -64):
                if candidate % heads == 0 and husk_params(
                        candidate, layers, vocab,
                        context) <= HUSK_CAP_PARAMS:
                    fitting = candidate
                    break
            return _refusal(
                "over_husk_cap",
                f"plan is {params:,} params, over the "
                f"{HUSK_CAP_PARAMS:,} husk cap (~2x Phantom)",
                params=params, cap=HUSK_CAP_PARAMS,
                suggested_d_model=fitting)
        plan = {
            "ok": True,
            "name": name.strip(),
            "role": role,
            "d_model": d_model, "layers": layers, "heads": heads,
            "head_dim": d_model // heads,
            "vocab": vocab, "context": context,
            "params": params,
            "cap": HUSK_CAP_PARAMS,
            "cap_fraction": round(params / HUSK_CAP_PARAMS, 4),
            "spec_only": True,
            "weights": None,
            "from_scratch": True,
            "pretrained_adoption": False,
            "citizen": False,
        }
        plan["fingerprint"] = _fingerprint(
            {k: plan[k] for k in ("name", "d_model", "layers",
                                  "heads", "vocab", "context")})
        self.record("husk_plan", {"name": plan["name"],
                                  "params": params,
                                  "fingerprint": plan["fingerprint"]})
        return plan


# ---------------------------------------------------------------
# 7. Equipment forge
# ---------------------------------------------------------------

HERE = Path(__file__).resolve().parent
ALLOWED_PERMISSIONS = ("syscall", "tool.call", "ledger.spend",
                       "network.door", "function.run",
                       "function.admin")

DEFAULT_GUARDS = {
    "copy-lock": {
        "module": "copylock.py",
        "entrypoints": ["CopyLock"],
        "kind": "generation",
        "interface": {"in": "deposits+logits",
                      "out": "masked-logits"},
        "permissions": ["syscall"],
        "version": "1.0.0",
        "equipment_not_citizen": True,
    },
    "form-guard": {
        "module": "formguard.py",
        "entrypoints": ["classify_turn", "check_call",
                        "check_prose"],
        "kind": "doorway",
        "interface": {"in": "ask+reply",
                      "out": "pass-or-form-mismatch"},
        "permissions": ["syscall"],
        "version": "1.0.0",
        "equipment_not_citizen": True,
    },
    "choice-guard": {
        "module": "choicerguard.py",
        "entrypoints": ["register_turn", "check_call"],
        "kind": "doorway",
        "interface": {"in": "desk+call",
                      "out": "pass-or-refusal"},
        "permissions": ["syscall"],
        "version": "1.0.0",
        "equipment_not_citizen": True,
    },
}


class EquipmentForge(_Receipts):
    """Guard registry + conformance checker.

    Conformance is checked against the real module file (AST:
    entrypoints must actually be defined there — importing
    copylock would drag torch in just to check a name), the
    declared interface, the permission vocabulary, and the
    equipment-not-citizen law. Every check is named; a spec
    with any failed check is refused, never partially forged.
    """

    def __init__(self, ledger_path=None, city_dir=None):
        super().__init__(ledger_path)
        self.city_dir = Path(city_dir) if city_dir else HERE
        self.guards = {name: dict(spec)
                       for name, spec in DEFAULT_GUARDS.items()}

    def register_guard(self, name, spec):
        verdict = self.check_spec(name, spec)
        if not verdict["approved"]:
            return _refusal(
                "guard_nonconformant",
                f"guard {name!r} does not conform: "
                f"{', '.join(verdict['reasons'])}",
                reasons=verdict["reasons"])
        self.guards[name] = dict(spec)
        self.record("guard_registered", {"name": name})
        return {"ok": True, "name": name, "registered": "guard"}

    def check_spec(self, name, spec):
        reasons = []
        if not isinstance(spec, dict):
            return {"ok": True, "approved": False,
                    "reasons": ["malformed_spec"], "checks": {}}
        checks = {}
        module = spec.get("module")
        module_path = self.city_dir / module \
            if isinstance(module, str) and module else None
        checks["module_exists"] = bool(
            module_path and module_path.is_file())
        if not checks["module_exists"]:
            reasons.append("module_missing")
        defined = set()
        if checks["module_exists"]:
            try:
                tree = ast.parse(module_path.read_text())
                defined = {node.name for node in tree.body
                           if isinstance(node, (ast.ClassDef,
                                                ast.FunctionDef))}
            except (SyntaxError, OSError):
                reasons.append("module_unparseable")
        entrypoints = spec.get("entrypoints") or []
        checks["entrypoints_defined"] = bool(entrypoints) and \
            all(entry in defined for entry in entrypoints)
        if not checks["entrypoints_defined"]:
            reasons.append("entrypoint_missing")
        interface = spec.get("interface") or {}
        checks["interface_declared"] = bool(
            interface.get("in") and interface.get("out"))
        if not checks["interface_declared"]:
            reasons.append("interface_missing")
        permissions = spec.get("permissions") or []
        checks["permissions_allowed"] = bool(permissions) and \
            all(p in ALLOWED_PERMISSIONS for p in permissions)
        if not checks["permissions_allowed"]:
            reasons.append("permission_not_allowed")
        checks["equipment_not_citizen"] = \
            spec.get("equipment_not_citizen") is True
        if not checks["equipment_not_citizen"]:
            reasons.append("citizen_claim_refused")
        version = str(spec.get("version") or "")
        checks["version_declared"] = \
            len(version.split(".")) == 3 and \
            all(part.isdigit() for part in version.split("."))
        if not checks["version_declared"]:
            reasons.append("version_missing")
        return {"ok": True, "name": name,
                "approved": not reasons, "reasons": reasons,
                "checks": checks}

    def check_guard(self, name):
        spec = self.guards.get(name)
        if spec is None:
            return _refusal(
                "unknown_guard",
                f"the forge registry holds no guard {name!r}; "
                f"it holds {', '.join(sorted(self.guards))}")
        verdict = self.check_spec(name, spec)
        verdict["spec"] = spec
        return verdict

    def check_all(self):
        verdicts = {name: self.check_guard(name)
                    for name in sorted(self.guards)}
        approved = all(v.get("approved") for v in verdicts.values())
        result = {"ok": True, "approved": approved,
                  "guards": verdicts,
                  "guard_count": len(verdicts)}
        result["fingerprint"] = _fingerprint({
            name: (v.get("approved"), v.get("reasons"))
            for name, v in verdicts.items()})
        self.record("guard_conformance", {
            "approved": approved,
            "fingerprint": result["fingerprint"]})
        return result

    def forge(self, name):
        """Forge a conforming guard into a fabric component."""
        verdict = self.check_guard(name)
        if not verdict.get("ok"):
            return verdict
        if not verdict["approved"]:
            return _refusal(
                "guard_nonconformant",
                f"guard {name!r} does not conform: "
                f"{', '.join(verdict['reasons'])}",
                reasons=verdict["reasons"])
        spec = verdict["spec"]
        return {"ok": True, "component": {
            "name": name, "version": spec["version"],
            "interface": dict(spec["interface"]),
            "permissions": list(spec["permissions"])}}
