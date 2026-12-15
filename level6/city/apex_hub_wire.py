"""Apex OS <-> hub wire — ONE real verifiable path (2026-12-13).

Kaream approved wiring one hub ticket through the Phantom Apex OS.
This adapter routes a real ticket — created through pipeline.py's
own API (Intake -> Ticket -> Price -> Dispatch), executed through
hub.call_tool's real doorway (registry, Relay, Data Gate, contract,
Counting House) — through the OS layers in order:

    capability keys issued for the requesting citizen
      -> AIOS scheduler (syscall door: submit, route_next)
      -> AIOS tool gate (tool.call key)
      -> pipeline Execute (worker = hub.call_tool "calculate")
      -> pipeline Verify + Learn
      -> result recorded back through the door (syscall page_in +
         AIOS exact storage write/read-back)

The one ticket type wired is `calculate`: a live builtin, no
network, no secrets, deterministic result. Denied paths are real:
a bogus syscall key is refused at the door before scheduling, and
a wrong-permission tool key is refused at the tool gate — in both
cases the pipeline worker never runs and the refusal is counted.

Counters are read from ApexOS.snapshot() before and after; deltas
are computed from those two real reads, never hard-coded. The
adapter also returns the list of counted events it actually caused,
so a checker can verify delta == events without trusting constants.

HONEST LIMITS: one ticket type (calculate), in-process only, OS
state not persisted, hub dispatch_job / other tools / citizens'
own dispatch are NOT wired through the OS yet. The pipeline Learn
ledger path is injectable; demo/tests point it at a temp file so
city books are not touched (hub's own power-log meter still
appends on a real call, as it always does). No model training, no
checkpoint loading — machinery only.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_display  # noqa: E402
import apex_os  # noqa: E402
import counting  # noqa: E402
import hub  # noqa: E402
import pipeline as pipeline_mod  # noqa: E402

LABEL = "calculate"
COUNTERS = (
    ("keys_issued", "kernel"), ("keys_refused", "kernel"),
    ("gates_checked", "kernel"), ("routed", "aios"),
    ("queued", "aios"), ("syscalls", "aios"),
    ("tool_calls", "aios"), ("tool_denied", "aios"),
    ("page_ins", "aios"), ("storage_writes", "aios"),
    ("storage_reads", "aios"), ("storage_exact", "aios"),
)


def counters(snap):
    return {name: snap[section][name] for name, section in COUNTERS}


class HubWire:
    """Adapter: one real hub ticket, routed through the Apex OS."""

    def __init__(self, osys=None, learn_ledger_path=None):
        self.osys = osys or apex_os.ApexOS()
        self.pipe = pipeline_mod.Pipeline(
            learn_ledger_path=learn_ledger_path)
        self.executions = 0          # real worker runs, for proof
        self.recorded = {}           # ticket_id -> recorded result
        self.pipe.register_worker(LABEL, self._worker)
        self.pipe.register_verifier(LABEL, self._verifier)
        self.osys.aios.register_tool(LABEL, "tool.call")

    # the real work: pipeline worker -> hub doorway -> Counting House
    def _worker(self, cargo):
        self.executions += 1
        return hub.call_tool(
            LABEL, {"expression": cargo["expression"]},
            source=cargo.get("requester", "phantom"))

    def _verifier(self, result, cargo):
        # Cross-check the hub's answer against the Counting House
        # directly; unverified work is never paid (pipeline law).
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        expected = counting.evaluate_expression(cargo["expression"])
        passed = result.get("result") == expected
        return (passed, 1.0 if passed else 0.0,
                None if passed else "verify_failed")

    def route_ticket(self, requester="phantom",
                     expression="12 * 8 + 6", price=0,
                     syscall_key=None, tool_key=None):
        """Route one calculate ticket through OS + hub, end to end.

        Keys are issued fresh for the requester unless supplied —
        supplying a bogus/wrong-permission key is the denied-path
        proof: refusal at the door/gate, work never executes.
        """
        osys, pipe = self.osys, self.pipe
        events = []
        before = counters(osys.snapshot())

        def finish(result):
            if not result.get("ok") and "routed" in events:
                osys.aios.budget_release(requester, price)
            after = counters(osys.snapshot())
            result["before"] = before
            result["after"] = after
            result["deltas"] = {k: after[k] - before[k] for k in before}
            result["events"] = events
            return result

        # 1. Real ticket through the pipeline's own API.
        cargo = {"expression": expression, "requester": requester}
        step = pipe.intake(requester, LABEL, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake", "step": step})
        ticket_id = step["ticket_id"]
        for stage_call in (lambda: pipe.issue_ticket(ticket_id),
                           lambda: pipe.price(ticket_id),
                           lambda: pipe.dispatch(
                               ticket_id, worker="counting_house")):
            step = stage_call()
            if not step["ok"]:
                return finish({"ok": False, "ticket_id": ticket_id,
                               "step": step})

        # 2. Capability keys for the requesting citizen.
        if syscall_key is None:
            issued = osys.kernel.issue_key(requester, "syscall")
            events.append("key_issued")
            syscall_key = issued["key"]
        if tool_key is None:
            issued = osys.kernel.issue_key(requester, "tool.call")
            events.append("key_issued")
            tool_key = issued["key"]

        # 3. AIOS scheduler, entered only through the syscall door.
        job = {"ticket_id": ticket_id, "label": LABEL,
               "requester": requester}
        events.append("gate_checked")  # syscall door checks the key
        submitted = osys.aios.syscall(syscall_key, "submit", job=job)
        if not submitted["ok"]:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "syscall_door",
                           "step": submitted,
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("syscall")
        events.append("gate_checked")
        routed = osys.aios.syscall(syscall_key, "route_next")
        if not routed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "scheduler", "step": routed})
        events.append("syscall")
        events.append("routed")

        # 4. Tool gate, then the real work through the hub path.
        events.append("gate_checked")  # tool gate checks the key
        gated = osys.aios.call_tool(
            tool_key, LABEL, lambda: pipe.execute(ticket_id))
        if not gated["ok"]:
            events.append("key_refused")
            events.append("tool_denied")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": gated,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("tool_call")
        executed = gated["result"]
        if not executed["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "execute", "step": executed,
                           "routed_job": routed["job"]})
        hub_result = executed["result"]

        # 5. Verify + Learn on the pipeline road.
        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "hub_result": hub_result})
        learned = pipe.learn(ticket_id)

        # 6. Record the result back through the door: page it in via
        #    syscall, store it in AIOS exact storage, read it back.
        events.append("gate_checked")
        paged = osys.aios.syscall(syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL,
                  "expression": expression,
                  "result": hub_result.get("result"),
                  "grade": verified["grade"]}
        osys.aios.store_write(f"ticket:{ticket_id}", record)
        events.append("storage_write")
        read_back = osys.aios.store_read(f"ticket:{ticket_id}")
        events.append("storage_read")
        if read_back.get("exact"):
            events.append("storage_exact")
        self.recorded[ticket_id] = read_back.get("value")

        ticket = pipe.tickets[ticket_id]
        return finish({
            "ok": True, "ticket_id": ticket_id,
            "routed_job": routed["job"],
            "hub_result": hub_result,
            "result": hub_result.get("result"),
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "history": [s["stage"] for s in ticket["history"]],
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })


def _counter_table(result):
    lines = [f"{'counter':<18}{'before':>8}{'after':>8}{'delta':>8}"]
    for name in result["before"]:
        lines.append(f"{name:<18}{result['before'][name]:>8}"
                     f"{result['after'][name]:>8}"
                     f"{result['deltas'][name]:>+8}")
    return "\n".join(lines)


def main():
    tmp = tempfile.TemporaryDirectory(prefix="apex-hub-wire-")
    wire = HubWire(learn_ledger_path=os.path.join(
        tmp.name, "pipeline_learn_ledger.jsonl"))

    print("== CENTRAL before the ticket ==")
    print(apex_display.render_central(wire.osys.snapshot(),
                                      color=False))
    result = wire.route_ticket()
    print("\n== ticket routed: calculate 12 * 8 + 6 ==")
    print(f"ticket {result['ticket_id']}  outcome "
          f"{result['outcome']}  grade {result['grade']}")
    print(f"hub result: {result['hub_result']}")
    print(f"recorded exact: {result['record_exact']}  "
          f"record: {result['recorded']}")
    print("\n== counters before/after (real reads, computed deltas) ==")
    print(_counter_table(result))
    print("\n== CENTRAL after the ticket ==")
    print(apex_display.render_central(wire.osys.snapshot(),
                                      color=False))

    denied = wire.route_ticket(syscall_key="cap_bogus",
                               tool_key="cap_bogus")
    print("\n== denied proof: same ticket, bogus key ==")
    print(f"ok={denied['ok']} refused_at={denied['refused_at']} "
          f"ticket_stage={denied['ticket_stage']} "
          f"worker executions still {wire.executions}")
    print(_counter_table(denied))
    return 0 if result["ok"] and not denied["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
