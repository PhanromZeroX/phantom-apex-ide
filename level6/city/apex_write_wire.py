"""Apex OS write wire — fifth ticket type: scale_image (2026-12-13).

Kaream said "Go ahead" on a fifth tool that WRITES inside the
sandbox. Registry inspection (honest): there is NO write_text_file
hub tool. `remember_note` writes through the Notary's Desk into
the real memory books — excluded as ticket cargo. The one real
registered sandbox-scoped WRITE tool is `scale_image` (live,
builtin, allowance "sandbox directory only"): it reads a sandbox
image and writes the scaled image back inside the sandbox through
hub.call_tool. That is the safest real write path, so that is the
fifth ticket type. No tool was invented.

Guard BEFORE ticket/money/execution (stricter than the hub):
sandbox-relative PNG input + PNG output only, no "..", no
absolute paths, no "~", no "file #n" references, resolved paths
inside the sandbox (commonpath), input must exist, output must
NOT exist (overwrite rule: refuse pre-money, never clobber),
output parent must already exist, no same-basename XML atlas
(that would be a second unverified write), input size cap
2 MiB, scale factor cap 4x, output dimension cap 2048/side and
4,000,000 pixels, no-op size refused.

Verification is real: at intake the expected output is computed
in memory (same PIL Lanczos resize + PNG encode the hub tool
performs) and its sha256 recorded. Escrow pays ONLY if an
independent read-back of the written file hashes exactly to that
expected sha256 and its dimensions match. On failed verification
(or failed execution) the file this ticket created is removed —
no corrupt/partial file is left claiming success — and the
result reports the pre-cleanup hash and that nothing remains.

Same OS road as the prior four tools: keys for BOTH citizens ->
syscall door submit/pickup -> spend/tool prechecks BEFORE money
-> escrow_hold -> dispatch -> tool gate -> hub doorway -> Verify
settles or refunds -> Learn -> exact record. Money: tenant
ledger only; real sparks_ledger.json never written. Sandbox
writes only inside purple-phantom-model/sandbox/. No training.
"""

import hashlib
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_citizen_wire  # noqa: E402,F401  (dispatch chain)
import apex_date_wire  # noqa: E402,F401  (dispatch chain)
import apex_file_wire  # noqa: E402
import apex_hub_wire  # noqa: E402
import apex_paid_wire  # noqa: E402
import apex_time_wire  # noqa: E402,F401  (dispatch chain)
import hub  # noqa: E402
import sparks  # noqa: E402
from PIL import Image  # noqa: E402

LABEL_WRITE = "scale_image"
DEFAULT_PATH = "apex_ticket_source.png"
DEFAULT_OUTPUT = "apex_ticket_scaled.png"
DEFAULT_TARGET = "2x"
MAX_INPUT_BYTES = 2 * 1024 * 1024      # 2 MiB content cap
MAX_FACTOR = 4.0
MAX_DIMENSION = 2048
MAX_OUTPUT_PIXELS = 4_000_000
counters = apex_hub_wire.counters


def _syntax(rel):
    """Path-shape guard shared by input and output. (ok, reason)"""
    if not isinstance(rel, str) or not rel.strip():
        return False, "empty_path"
    if rel.strip() != rel or "\x00" in rel:
        return False, "bad_path"
    p = Path(rel)
    if p.is_absolute() or rel.startswith("~"):
        return False, "absolute_path_refused"
    if ".." in p.parts:
        return False, "path_traversal_refused"
    if rel.lower().startswith("file #") or rel.startswith("#"):
        return False, "registry_reference_refused"
    return True, None


def _inside_sandbox(rel):
    sandbox = hub.SANDBOX.resolve()
    resolved = (sandbox / rel).resolve()
    if os.path.commonpath([str(sandbox), str(resolved)]) != str(sandbox):
        return None
    return resolved


def _target_dims(target, in_w, in_h):
    """Parse '2x' / '0.5x' / '16x16'. Returns (w, h) or (None, reason)."""
    if not isinstance(target, str) or not target.strip():
        return None, "empty_target"
    t = target.strip().lower()
    if t.endswith("x") and t.count("x") == 1:
        try:
            factor = float(t[:-1])
        except ValueError:
            return None, "unsupported_target"
        if factor <= 0:
            return None, "unsupported_target"
        if factor > MAX_FACTOR:
            return None, "oversize_refused"
        return (max(1, round(in_w * factor)),
                max(1, round(in_h * factor))), None
    if t.count("x") == 1:
        w_txt, h_txt = t.split("x")
        try:
            dims = (int(w_txt), int(h_txt))
        except ValueError:
            return None, "unsupported_target"
        if dims[0] <= 0 or dims[1] <= 0:
            return None, "unsupported_target"
        return dims, None
    return None, "unsupported_target"


def validate_write_args(path, output, target=DEFAULT_TARGET):
    """Strict pre-money guard. On success detail carries the
    expected output sha256 computed at intake."""
    for rel in (path, output):
        ok, reason = _syntax(rel)
        if not ok:
            return False, {"reason": reason, "path": rel}
    src = _inside_sandbox(path)
    dst = _inside_sandbox(output)
    if src is None or dst is None:
        return False, {"reason": "outside_sandbox_refused",
                       "path": path, "output": output}
    if src.suffix.lower() != ".png" or dst.suffix.lower() != ".png":
        return False, {"reason": "png_only_refused",
                       "path": path, "output": output}
    if not src.is_file():
        return False, {"reason": "no_such_sandbox_file", "path": path}
    if src.with_suffix(".xml").is_file():
        # scale_image would also write a scaled atlas: a second
        # write this ticket does not verify. Refuse honestly.
        return False, {"reason": "atlas_pair_refused", "path": path}
    size = src.stat().st_size
    if size > MAX_INPUT_BYTES:
        return False, {"reason": "oversize_refused", "path": path,
                       "bytes": size, "cap": MAX_INPUT_BYTES}
    if dst == src:
        return False, {"reason": "output_is_input_refused",
                       "path": path, "output": output}
    if dst.exists():
        # Overwrite rule: refuse pre-money, never clobber.
        return False, {"reason": "output_exists_refused",
                       "output": output}
    if not dst.parent.is_dir():
        return False, {"reason": "output_parent_missing",
                       "output": output}
    try:
        with Image.open(src) as img:
            img.load()
            if img.format != "PNG":
                return False, {"reason": "png_only_refused",
                               "path": path}
            in_w, in_h = img.size
            dims, reason = _target_dims(target, in_w, in_h)
            if dims is None:
                return False, {"reason": reason, "target": target}
            out_w, out_h = dims
            if dims == (in_w, in_h):
                return False, {"reason": "no_op_size_refused",
                               "target": target}
            if (out_w > MAX_DIMENSION or out_h > MAX_DIMENSION
                    or out_w * out_h > MAX_OUTPUT_PIXELS):
                return False, {"reason": "oversize_refused",
                               "target": target,
                               "output_size": [out_w, out_h]}
            # Expected output, computed at intake exactly as the
            # hub tool computes it (Lanczos resize, PNG encode).
            expected = img.resize(dims, Image.LANCZOS)
            buf = io.BytesIO()
            expected.save(buf, format="PNG")
            expected_bytes = buf.getvalue()
    except Exception as exc:  # unreadable image: refuse pre-money
        return False, {"reason": "unreadable_image", "path": path,
                       "error": str(exc)}
    return True, {
        "path": path, "output": output, "target": target,
        "input_bytes": size, "input_size": [in_w, in_h],
        "output_size": [out_w, out_h],
        "expected_bytes": len(expected_bytes),
        "expected_sha256": hashlib.sha256(expected_bytes).hexdigest(),
    }


def verify_written_file(output, expected_sha256, expected_size):
    """Independent read-back: file bytes must hash to the intake
    expectation and dimensions must match. Returns (ok, detail)."""
    dst = _inside_sandbox(output)
    if dst is None or not dst.is_file():
        return False, {"reason": "output_missing", "output": output}
    data = dst.read_bytes()
    got = hashlib.sha256(data).hexdigest()
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            dims = list(img.size)
    except Exception:
        dims = None
    ok = got == expected_sha256 and dims == list(expected_size)
    return ok, {"sha256": got, "expected_sha256": expected_sha256,
                "bytes": len(data), "output_size": dims}


class WriteWire(apex_file_wire.FileWire):
    """FileWire plus scale_image (all five tools)."""

    def __init__(self, workdir=None):
        super().__init__(workdir=workdir)
        self.pipe.register_worker(LABEL_WRITE, self._worker)
        self.pipe.register_verifier(LABEL_WRITE, self._write_verifier)
        self.osys.aios.register_tool(LABEL_WRITE, "tool.call")

    # ------------------------------------------------------------- work
    def _worker(self, cargo):
        if cargo.get("tool") != LABEL_WRITE:
            return super()._worker(cargo)
        self.executions += 1
        self.last_performer = cargo.get("worker")
        worker = cargo.get("worker", "checker")
        gate_source = "phantom" if worker == "phantom" else "amigo"
        self.last_gate_source = gate_source
        # Defense in depth: re-validate at execution.
        ok, detail = validate_write_args(
            cargo.get("path", ""), cargo.get("output", ""),
            cargo.get("target", DEFAULT_TARGET))
        if not ok:
            return {"ok": False, "tool": LABEL_WRITE,
                    "error": detail["reason"]}
        result = hub.call_tool(
            LABEL_WRITE,
            {"path": cargo["path"], "output": cargo["output"],
             "target": cargo["target"]},
            source=gate_source)
        if cargo.get("sabotage") and result.get("ok"):
            # Short/tampered write: verification must fail + refund.
            dst = _inside_sandbox(cargo["output"])
            data = dst.read_bytes()
            dst.write_bytes(data[: max(1, len(data) // 2)])
        return result

    def _write_verifier(self, result, cargo):
        if not (isinstance(result, dict) and result.get("ok")):
            return (False, 0.0, "verify_failed")
        ok, _detail = verify_written_file(
            cargo.get("output", ""), cargo.get("expected_sha256"),
            cargo.get("expected_size"))
        return (ok, 1.0 if ok else 0.0,
                None if ok else "verify_failed")

    def _cleanup_output(self, output):
        """Remove the file this ticket created (guard proved it
        did not exist before). Reports what remains: nothing."""
        dst = _inside_sandbox(output)
        info = {"output_remains": False, "pre_cleanup_sha256": None,
                "pre_cleanup_bytes": None}
        if dst is not None and dst.is_file():
            data = dst.read_bytes()
            info["pre_cleanup_sha256"] = hashlib.sha256(
                data).hexdigest()
            info["pre_cleanup_bytes"] = len(data)
            dst.unlink()
            info["output_remains"] = dst.exists()
        return info

    # ------------------------------------------------------------ route
    def route_write_ticket(self, payer="phantom", worker="checker",
                           path=DEFAULT_PATH, output=DEFAULT_OUTPUT,
                           target=DEFAULT_TARGET, price=10,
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
            result["deltas"] = {k: after[k] - before[k] for k in before}
            result["events"] = events
            result["balances_before"] = balances_before
            result["balances_after"] = self.balances(payer, worker)
            result["conserved"] = (
                result["balances_after"]["total"]
                == balances_before["total"])
            result["minted_during"] = (
                sparks.supply_report()["minted_total"] - minted_before)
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

        # Argument guard BEFORE ticket/money/execution.
        guard_ok, guard = validate_write_args(path, output, target)
        if not guard_ok:
            return finish({"ok": False, "refused_at": "sandbox_guard",
                           "payer": payer, "worker": worker,
                           "path": path, "output": output,
                           "step": guard})

        cargo = {"tool": LABEL_WRITE, "requester": payer,
                 "worker": worker, "sabotage": sabotage,
                 "path": path, "output": output, "target": target,
                 "expected_sha256": guard["expected_sha256"],
                 "expected_size": guard["output_size"]}
        step = pipe.intake(payer, LABEL_WRITE, cargo, price=price)
        if not step["ok"]:
            return finish({"ok": False, "stage": "intake", "step": step})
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

        job = {"ticket_id": ticket_id, "label": LABEL_WRITE,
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
        spend = osys.kernel.check_key(payer_spend_key, "ledger.spend")
        if not spend["ok"] or spend["holder"] != payer:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "spend_gate", "step": spend,
                           "routed_job": routed["job"],
                           "ticket_stage":
                               pipe.tickets[ticket_id]["stage"]})
        events.append("gate_checked")
        precheck = osys.kernel.check_key(worker_tool_key, "tool.call")
        if not precheck["ok"] or precheck["holder"] != worker:
            events.append("key_refused")
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "tool_gate", "step": precheck,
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
            worker_tool_key, LABEL_WRITE,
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
            cleanup = self._cleanup_output(output)
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "execute", "step": executed,
                           "balances_held": balances_held,
                           "cleanup": cleanup})
        hub_result = executed["result"]

        verified = pipe.verify(ticket_id)
        if not verified["ok"]:
            # Refund happened in Verify; remove the bad write so
            # no corrupt/partial file claims success.
            cleanup = self._cleanup_output(output)
            return finish({"ok": False, "ticket_id": ticket_id,
                           "refused_at": "verify", "step": verified,
                           "hub_result": hub_result,
                           "balances_held": balances_held,
                           "cleanup": cleanup,
                           "outcome": pipe.tickets[ticket_id]["outcome"],
                           "failure_code":
                               pipe.tickets[ticket_id]["failure_code"]})
        learned = pipe.learn(ticket_id)

        # Independent read-back for the record.
        read_ok, read_detail = verify_written_file(
            output, guard["expected_sha256"], guard["output_size"])
        events.append("gate_checked")
        paged = osys.aios.syscall(worker_syscall_key, "page_in",
                                  page=f"ticket:{ticket_id}")
        if paged["ok"]:
            events.append("syscall")
            events.append("page_in")
        record = {"ticket_id": ticket_id, "label": LABEL_WRITE,
                  "path": path, "output": output, "target": target,
                  "sha256": read_detail["sha256"],
                  "output_size": read_detail["output_size"],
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
            "ok": True, "ticket_id": ticket_id, "tool": LABEL_WRITE,
            "payer": payer, "worker": worker,
            "performer": getattr(self, "last_performer", None),
            "gate_source": getattr(self, "last_gate_source", None),
            "routed_job": routed["job"],
            "hub_result": hub_result,
            "path": path, "output": output, "target": target,
            "input_size": guard["input_size"],
            "output_size": read_detail["output_size"],
            "sha256": read_detail["sha256"],
            "expected_sha256": guard["expected_sha256"],
            "read_back_ok": read_ok,
            "result": hub_result.get("result"),
            "grade": verified["grade"],
            "outcome": ticket["outcome"],
            "history": [s["stage"] for s in ticket["history"]],
            "settled": verified.get("settled"),
            "balances_held": balances_held,
            "recorded": self.recorded[ticket_id],
            "record_exact": bool(read_back.get("exact")),
            "learn": learned["learn"],
        })


def _demo_source(path):
    img = Image.new("RGB", (8, 8))
    for y in range(8):
        for x in range(8):
            img.putpixel((x, y), (x * 30, y * 30, 128))
    img.save(path, format="PNG")


def main():
    src = hub.SANDBOX / "apex_write_wire_demo.png"
    out = hub.SANDBOX / "apex_write_wire_demo_2x.png"
    created = not src.exists()
    if created:
        src.parent.mkdir(parents=True, exist_ok=True)
        _demo_source(src)
    if out.exists():
        out.unlink()
    try:
        with WriteWire() as wire:
            print("seed:", wire.seed("phantom", 25))
            print("seed:", wire.seed("checker", 5))
            print("seed:", wire.seed("fetcher", 3))
            result = wire.route_write_ticket(path=src.name,
                                             output=out.name)
            print("\n== phantom pays checker: scale_image write, "
                  "price 10 Sparks ==")
            print(f"ticket {result['ticket_id']}  outcome "
                  f"{result['outcome']}  grade {result['grade']}  "
                  f"{result['path']} -> {result['output']} "
                  f"{result['output_size']}")
            print(f"sha256 {result['sha256']}")
            print(f"settled: {result['settled']}  "
                  f"recorded exact: {result['record_exact']}")
            print(apex_paid_wire._balance_table(result))
            out.unlink()
            bad = wire.route_write_ticket(path=src.name,
                                          output=out.name,
                                          sabotage=True)
            print("\n== proof 1: short write -> refund + cleanup ==")
            print(f"ok={bad['ok']} refused_at={bad['refused_at']} "
                  f"failure={bad['failure_code']} "
                  f"output_remains={bad['cleanup']['output_remains']}")
            print(apex_paid_wire._balance_table(bad))
            trav = wire.route_write_ticket(
                path=src.name, output="../evil.png")
            print("\n== proof 2: traversal output refused pre-money ==")
            print(f"ok={trav['ok']} refused_at={trav['refused_at']} "
                  f"reason={trav['step']['reason']} "
                  f"executions still {wire.executions}")
            print(apex_paid_wire._balance_table(trav))
            ok = (result["ok"] and not bad["ok"] and not trav["ok"]
                  and all(r["conserved"] and r["minted_during"] == 0
                          for r in (result, bad, trav)))
        return 0 if ok else 1
    finally:
        if created and src.exists():
            src.unlink()
        if out.exists():
            out.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
