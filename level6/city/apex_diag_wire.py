"""Apex OS diagnostics wire — seventh ticket type:
run_diagnostics (2026-12-13).

Kaream chose "Both": rollback+re-update at the permanent home,
then a seventh tool. Registry inspection (19 tools): six are
wired (calculate, get_time, get_date, read_text_file,
scale_image, list_files). Remaining builtins are the Notary
note tools (remember_note/read_note/list_notes — real memory
books, excluded as cargo) and run_diagnostics (live, builtin,
allowance "self-inspection only; reads Phantom's own systems,
changes nothing"). API tools are excluded (network/secrets).
So the seventh tool is run_diagnostics, the Night Inspector's
Round (inspector.run_round wrapping diagnostics.py).

Scope guard, BEFORE ticket/money/execution: only the four
deterministic, checkpoint-free scopes are allowed —
gate, registry, memory, tokenizer. The checkpoint and router
scopes load a model checkpoint (banned here: no checkpoints,
and heavy), and the empty scope runs the full suite including
them, so checkpoint/router/empty/unknown scopes are all
refused pre-money. The memory scope probes in its own temp
sandbox (real shelves untouched, per diagnostics.check_memory).

Verification is real and independent: the verifier re-runs
the named check itself (diagnostics.run_diagnostics) and
escrow pays ONLY if the delivered card's checks match that
independent run exactly (name/ok/detail), all_ok is
consistent, the round is honestly partial (complete=False,
passed/total matching the checks), issues is empty (a partial
round never touches issue statuses), and the verdict is the
partial-run wording. The round timestamp must parse and sit
within 10 minutes of the real clock. Unverifiable honestly:
the detail strings are the suite's own prose — they are
checked byte-exact against an independent re-run, not taken
on faith.

Honest side effect: a real run_diagnostics call appends the
round to diag_ledger.json (the Inspector's own bookkeeping,
as it always does) and to the hub power log. Ticket money
runs on the tenant ledger only; real sparks_ledger.json is
never written. No training, no checkpoints.
"""

import hashlib
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_census_wire  # noqa: E402
import apex_citizen_wire  # noqa: E402,F401  (dispatch chain)
import apex_date_wire  # noqa: E402,F401  (dispatch chain)
import apex_file_wire  # noqa: E402,F401  (dispatch chain)
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402,F401  (dispatch chain)
import apex_write_wire  # noqa: E402,F401  (dispatch chain)
import diagnostics  # noqa: E402
import hub  # noqa: E402
import sparks  # noqa: E402

LABEL_DIAG = "run_diagnostics"
DEFAULT_SCOPE = "gate"
ALLOWED_SCOPES = ("gate", "registry", "memory", "tokenizer")
CHECKPOINT_SCOPES = ("checkpoint", "router")
ROUND_WINDOW_SECONDS = 600
counters = apex_hub_wire.counters


def validate_scope(scope=DEFAULT_SCOPE):
    """Strict pre-money guard. (ok, detail)."""
    if scope is None:
        scope = DEFAULT_SCOPE
    if not isinstance(scope, str):
        return False, {"reason": "bad_scope", "scope": scope}
    norm = scope.strip().lower()
    if norm != scope:
        return False, {"reason": "bad_scope", "scope": scope}
    if norm == "":
        return False, {"reason": "full_suite_refused",
                       "scope": scope,
                       "detail": "empty scope runs the full suite "
                                 "including checkpoint scopes"}
    if norm in CHECKPOINT_SCOPES:
        return False, {"reason": "checkpoint_scope_refused",
                       "scope": scope,
                       "detail": "checkpoint/router scopes load a "
                                 "model checkpoint; banned here"}
    if norm not in ALLOWED_SCOPES:
        return False, {"reason": "unknown_scope_refused",
                       "scope": scope,
                       "allowed": list(ALLOWED_SCOPES)}
    return True, {"scope": norm}


def independent_check(scope):
    """The wire's own run of the named check, without the hub
    doorway or the Inspector ledger."""
    return diagnostics.run_diagnostics({"scope": scope})


def card_digest(card):
    payload = {k: card.get(k) for k in ("all_ok", "checks")}
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True).encode()).hexdigest()


def verify_diag(card, scope, expected=None):
    """Delivered card vs an independent re-run of the check.
    Everything run_diagnostics returns that can be checked is
    checked; round timestamp window-checked."""
    if not isinstance(card, dict):
        return False, {"reason": "card_not_a_dict"}
    if expected is None:
        expected = independent_check(scope)
    problems = []
    if card.get("checks") != expected["checks"]:
        problems.append("checks")
    if card.get("all_ok") != expected["all_ok"]:
        problems.append("all_ok")
    checks = card.get("checks") or []
    if card.get("all_ok") != all(
            c.get("ok") for c in checks):
        problems.append("all_ok_inconsistent")
    rnd = card.get("round") or {}
    passed = sum(1 for c in checks if c.get("ok"))
    if rnd.get("complete") is not False:
        problems.append("round_not_partial")
    if rnd.get("passed") != passed or \
            rnd.get("total") != len(checks):
        problems.append("round_counts")
    try:
        at = datetime.fromisoformat(rnd.get("at"))
        if abs((datetime.now() - at).total_seconds()) \
                > ROUND_WINDOW_SECONDS:
            problems.append("round_at_stale")
    except Exception:
        problems.append("round_at_unparseable")
    if card.get("issues") != []:
        problems.append("issues_not_empty")
    verdict = card.get("verdict") or ""
    if not verdict.startswith("PARTIAL RUN"):
        problems.append("verdict_not_partial")
    return (not problems), {"problems": problems,
                            "digest": card_digest(card),
                            "expected_digest":
                                card_digest(expected)}


class DiagWire(apex_census_wire.CensusWire):
    """CensusWire plus run_diagnostics (all seven tools)."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_DIAG, self._worker)
        self.pipe.register_verifier(LABEL_DIAG,
                                    self._diag_verifier)
        self.osys.aios.register_tool(LABEL_DIAG, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_DIAG:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        worker = cargo.get("worker", "checker")
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        # Defense in depth: re-validate at execution.
        ok, detail = validate_scope(cargo.get("scope",
                                              DEFAULT_SCOPE))
        if not ok:
            return {"ok": False, "tool": LABEL_DIAG,
                    "error": detail["reason"]}
        result = hub.call_tool(LABEL_DIAG,
                               {"scope": cargo.get("scope",
                                                   DEFAULT_SCOPE)},
                               source=gate_source)
        if cargo.get("sabotage") and result.get("ok"):
            # Tampered card: flip the check verdict in the
            # delivered card — verification must fail + refund.
            card = dict(result["result"])
            checks = [dict(c) for c in card["checks"]]
            if checks:
                checks[0] = {**checks[0],
                             "ok": not checks[0]["ok"],
                             "detail": checks[0]["detail"]
                             + " (tampered)"}
            card["checks"] = checks
            card["all_ok"] = all(c["ok"] for c in checks)
            result = {**result, "result": card}
        return result

    def _diag_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_diag(result.get("result"),
                                  cargo.get("scope", DEFAULT_SCOPE))
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    # ------------------------------------------------------------ route
    def route_diag_ticket(self, payer="phantom", worker="checker",
                          scope=DEFAULT_SCOPE, price=10,
                          payer_syscall_key=None,
                          worker_tool_key=None, sabotage=False):
        osys, pipe = self.osys, self.pipe
        events = []
        snap_before = osys.snapshot()
        before = counters(snap_before)
        balances_before = self.balances(payer, worker)
        minted_before = sparks.supply_report()["minted_total"]
        executions_before = self.executions

        def finish(result):
            if not result.get("ok") and "routed" in events:
                osys.aios.budget_release(payer, price)
            snap_after = osys.snapshot()
            after = counters(snap_after)
            result["before"] = before
            result["after"] = after
            result["deltas"] = {k: after[k] - before[k]
                                for k in before}
            result["events"] = events
            result["balances_before"] = balances_before
            result["balances_after"] = self.balances(payer, worker)
            result["conserved"] = (
                result["balances_after"]["total"]
                == balances_before["total"])
            result["minted_during"] = (
                sparks.supply_report()["minted_total"]
                - minted_before)
            result["executions_before"] = executions_before
            result["executions_after"] = self.executions
            result["sparks_entries_before"] = (
                snap_before["city"]["sparks_entries"])
            result["sparks_entries_after"] = (
                snap_after["city"]["sparks_entries"])
            return result

        known = self.citizen_ids()
        if payer not in known or worker not in known:
            return finish({"ok": False, "refused_at": "registry",
                           "payer": payer, "worker": worker,
                           "known_citizens": known})

        # Scope guard BEFORE ticket/money/execution.
        guard_ok, guard = validate_scope(scope)
        if not guard_ok:
            return finish({"ok": False,
                           "refused_at": "scope_guard",
                           "payer": payer, "worker": worker,
                           "scope": scope, "step": guard})

        cargo = {"tool": LABEL_DIAG, "requester": payer,
                 "worker": worker, "sabotage": sabotage,
                 "scope": scope}
        step = pipe.intake(payer, LABEL_DIAG, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake",
                           "step": step})
        ticket_id = step["ticket_id"]
        step = pipe.issue_ticket(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "step": step})

        if payer_syscall_key is None:
            payer_syscall_key = osys.kernel.issue_key(
                payer, "syscall")["key"]
            events.append("key_issued")
        payer_spend_key = osys.kernel.issue_key(
            payer, "ledger.spend")["key"]
        events.append("key_issued")
        worker_syscall_key = osys.kernel.issue_key(
            worker, "syscall")["key"]
        events.append("key_issued")
        if worker_tool_key is None:
            worker_tool_key = osys.kernel.issue_key(
                worker, "tool.call")["key"]
            events.append("key_issued")

        job = {"ticket_id": ticket_id, "label": LABEL_DIAG,
               "requester": payer, "worker": worker, "price": price}
        events.append("gate_checked")
        submitted = osys.aios.syscall(payer_syscall_key, "submit",
                                      job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "syscall_door",
                           "step": submitted,
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("syscall")
        events.append("gate_checked")
        routed = osys.aios.syscall(worker_syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "scheduler", "step": routed})
        events.append("syscall")
        events.append("routed")

        events.append("gate_checked")
        spend = osys.kernel.check_key(payer_spend_key,
                                      "ledger.spend")
        if not spend["ok"] or spend["holder"] != payer:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "spend_gate", "step": spend,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("gate_checked")
        precheck = osys.kernel.check_key(worker_tool_key,
                                         "tool.call")
        if not precheck["ok"] or precheck["holder"] != worker:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate",
                           "step": precheck,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})

        step = pipe.price(ticket_id)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "price", "step": step,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        balances_held = self.balances(payer, worker)
        step = pipe.dispatch(ticket_id, worker=worker)
        if not step["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "dispatch", "step": step,
                           "balances_held": balances_held})

        events.append("gate_checked")
        gated = osys.aios.call_tool(
            worker_tool_key, LABEL_DIAG,
            lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events.append("key_refused")
            events.append("tool_denied")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": gated,
                           "balances_held": balances_held,
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("tool_call")
        executed = gated["result"]
        if not executed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "execute", "step": executed,
                           "balances_held": balances_held})
        hub_result = executed["result"]
        card = hub_result.get("result") or {}

        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "hub_result": hub_result,
                           "balances_held": balances_held,
                           "outcome":
                               pipe.tickets[ticket_id]["outcome"],
                           "failure_code":
                               pipe.tickets[ticket_id]["failure_code"]})
        learned = pipe.learn(ticket_id)

        read_ok, read_detail = verify_diag(card, scope)
        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL_DIAG,
                  "scope": scope,
                  "checks": card.get("checks"),
                  "all_ok": card.get("all_ok"),
                  "verdict": card.get("verdict"),
                  "digest": read_detail["digest"],
                  "grade": verified["grade"], "price": price,
                  "payer": payer, "worker": worker}
        osys.aios.store_write(f"ticket:{ticket_id}", record)
        events.append("storage_write")
        read_back = osys.aios.store_read(f"ticket:{ticket_id}")
        events.append("storage_read")
        if read_back.get("exact"):
            events.append("storage_exact")
        self.recorded[ticket_id] = read_back.get("value")

        ticket = pipe.tickets[ticket_id]
        return finish({
            "ok": True, "ticket_id": ticket_id, "tool": LABEL_DIAG,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "gate_source": getattr(self, "last_gate_source", None),
            "routed_job": routed["job"],
            "hub_result": hub_result,
            "scope": scope, "card": card,
            "checks": card.get("checks"),
            "all_ok": card.get("all_ok"),
            "verdict": card.get("verdict"),
            "digest": read_detail["digest"],
            "expected_digest": read_detail["expected_digest"],
            "read_back_ok": read_ok,
            "result": card,
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "history": [s["stage"] for s in ticket["history"]],
            "settled": verified.get("settled"),
            "balances_held": balances_held,
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })


def main():
    with DiagWire() as wire:
        print("seed:", wire.seed("phantom", 40))
        print("seed:", wire.seed("checker", 20))
        print("seed:", wire.seed("fetcher", 3))
        result = wire.route_diag_ticket()
        print("\n== phantom pays checker: run_diagnostics gate, "
              "price 10 Sparks ==")
        print(f"ticket {result['ticket_id']}  outcome "
              f"{result['outcome']}  grade {result['grade']}  "
              f"checks {result['checks']}")
        print(f"verdict {result['verdict']}  digest "
              f"{result['digest'][:16]}…")
        print(f"settled: {result['settled']}  recorded exact: "
              f"{result['record_exact']}")
        print(apex_paid_wire._balance_table(result))
        bad = wire.route_diag_ticket(payer="checker",
                                     worker="phantom",
                                     sabotage=True)
        print("\n== proof 1: tampered card -> refund ==")
        print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
              f"failure={bad['failure_code']}")
        print(apex_paid_wire._balance_table(bad))
        ckpt = wire.route_diag_ticket(scope="checkpoint")
        print("\n== proof 2: checkpoint scope refused pre-money ==")
        print(f"ok={ckpt['ok']} refused_at={ckpt['refused_at']} "
              f"reason={ckpt['step']['reason']} "
              f"executions still {wire.executions}")
        print(apex_paid_wire._balance_table(ckpt))
        ok = (result["ok"] and not bad["ok"] and not ckpt["ok"]
              and all(r["conserved"] and r["minted_during"] == 0
                      for r in (result, bad, ckpt)))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
