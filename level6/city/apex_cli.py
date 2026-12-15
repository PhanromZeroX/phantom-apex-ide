"""Apex OS CLI — the city's front door, with a memory (2026-12-13).

Kaream approved wiring auto-save on shutdown + auto-load on boot
into the CLI, so opening the display in a NEW process shows the
city's real counters without anyone calling save/load by hand.

Boot:
  * State file: --state PATH, else $APEX_OS_STATE, else
    apex_state.json beside the OS files. The tenant money ledger
    lives in a sibling directory (<state-stem>_tenant/) so the
    real city books (sparks_ledger.json in this folder) are never
    written by the CLI.
  * Missing state file = clean genesis first boot, announced.
  * Corrupt state file = REFUSE to boot on it (checksum/format
    failure from apex_persist), file left byte-identical, exit 3.
    Nothing is silently wiped or overwritten. With the explicit
    --quarantine flag only, the corrupt file is renamed aside
    with a timestamp and the CLI boots genesis — the corrupt
    bytes are preserved, never destroyed.
  * Restored state: counters/generation/components exact, old
    capability tokens dead, keys re-issued fresh (apex_persist).

Commands: status|left|central|right (displays from loaded live
state), ticket (one real citizen-to-citizen paid ticket through
apex_census_wire; --tool calculate (default), get_time,
get_date, read_text_file (--path, sandbox-relative only),
scale_image (--path input PNG, --output sandbox PNG that must
not exist yet, --target factor/size; the sandbox WRITE tool),
list_files (--path sandbox folder, default root; Land Registry
census verified against an independent listing) or
run_diagnostics (--scope gate|registry|memory|tokenizer;
checkpoint/router/full-suite scopes refused pre-money;
verified against an independent re-run of the check) or
custom_function (--text; --function word_stats (function.run)
or seal_record (function.admin), called through the network
door under the worker's network.door + matching function key —
the door never auto-issues function keys, per-function
separation enforced; --payer outside-caller runs the outside
buyer job: non-citizen key holder, announced capped seed mint
only if never seeded, pays a citizen worker; function code
re-registered by the CLI owner on this path, announced),
counters + Sparks move for real), update [display-pack|
tools-pack|network-pack|ideas-pack|daemon-pack|write-pack], ghost|compress|workspace|counterfactual|delta (idea installs, read-only), rollback, functions, revoke-key /
reissue-key / rotate-key (--holder/--capability; revocation scope is
holder+capability, persisted, fresh issue blocked until
explicit re-issue; old tokens stay dead).

Shutdown: auto-save, atomically with checksum (apex_persist),
but ONLY when the state actually changed during the command
(checksum of the state dict compared with boot). Read-only
display commands never rewrite the state file. Save runs in a
finally path and is also registered with atexit, so an early
exit still saves a changed state. A failed (corrupt) boot
disables saving entirely — it can never overwrite the evidence.

Honest limits: ticket types (calculate, get_time, get_date,
read_text_file, scale_image, list_files, run_diagnostics,
custom_function word_stats/seal_record via network door,
outside-caller word_stats purchase, phantom_brain — the R53
graduated brain answering ticket text through the hub doorway,
home-only under the project venv interpreter; the ask command is
the same ticket free, checker -> phantom at price 0),
in-process runtime,
code (laws/component entrypoints/custom functions) is metadata
across restart and must be re-registered by its owner, ticket
money runs on the tenant ledger beside the state file (real
sparks.py logic; genesis seed is a real capped mint, announced,
only when that tenant ledger is empty). No training, no
mutation; the only checkpoint loaded is R53's weights-only
sibling, verified, on the phantom_brain ticket path.
"""

import argparse
import atexit
import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apex_display  # noqa: E402
import apex_os  # noqa: E402
import apex_persist  # noqa: E402

HERE = Path(__file__).resolve().parent
DEFAULT_STATE = HERE / "apex_state.json"
ENV_VAR = "APEX_OS_STATE"

# Packages the CLI knows how to install. Real updater path:
# register -> stage (compat + dependency checks) -> apply
# (atomic generation switch). Rollback returns hash-exact.
KNOWN_PACKAGES = {
    "display-pack": {
        "version": "1.1.0",
        "components": [{"name": "display-pack", "version": "1.1.0",
                        "interface": {"in": "snapshot", "out": "text"},
                        "permissions": ["syscall"]}],
    },
    # Second package: a real component manifest change (tools-pack
    # component joins the fabric), dependent on display-pack so a
    # missing-dependency install is refused before anything moves.
    "tools-pack": {
        "version": "1.0.0",
        "dependencies": ["display-pack"],
        "components": [{"name": "tools-pack", "version": "1.0.0",
                        "interface": {"in": "ticket",
                                      "out": "receipt"},
                        "permissions": ["syscall", "tool.call"]}],
    },
    # Third package: the network door as a fabric component —
    # outside callers reach custom functions only through the
    # gated door (ApexOS.network_door), never directly. No core
    # component covers the door yet (kernel/aios/fabric/
    # factory-link/updater/functions + display/tools packs), so
    # this is a real manifest addition, dependent on tools-pack.
    # Fourth package: Kaream's idea installs — Ghost City,
    # compression intelligence, Global Workspace, Counterfactual
    # and Delta engines (apex_ideas.py). Read-only machinery,
    # no mutation, dependent on network-pack.
    "ideas-pack": {
        "version": "1.0.0",
        "dependencies": ["network-pack"],
        "components": [
            {"name": n, "version": "1.0.0",
             "interface": {"in": "snapshot+ledger",
                           "out": "dict-result"},
             "permissions": ["syscall"]}
            for n in ("ghost-city", "compression-intelligence",
                      "global-workspace", "counterfactual-engine",
                      "delta-engine")],
    },
    "write-pack": {
        "version": "1.0.0",
        "dependencies": ["daemon-pack"],
        "components": [
            {"name": "write-pack", "version": "1.0.0",
             "interface": {"in": "http.ticket",
                           "out": "receipt"},
             "permissions": ["syscall", "network.door",
                             "ledger.spend"]},
            {"name": "key-lifecycle", "version": "1.0.0",
             "interface": {"in": "key.rotate",
                           "out": "fresh-token"},
             "permissions": ["syscall"]}],
    },
    # GEN 8: daemon ticket types beyond calculate + signed
    # state-sync bundle (host adopts home generation safely).
    "ticket-types-pack": {
        "version": "1.0.0",
        "dependencies": ["write-pack"],
        "components": [
            {"name": "ticket-types-pack", "version": "1.0.0",
             "interface": {"in": "http.ticket.tool",
                           "out": "receipt"},
             "permissions": ["syscall", "network.door",
                             "ledger.spend", "tool.call"]},
            {"name": "state-sync", "version": "1.0.0",
             "interface": {"in": "signed-bundle",
                           "out": "adopted-generation"},
             "permissions": ["syscall"]}],
    },
    # GEN 9: daemon state import/export door + remaining ticket
    # types (scale_image/run_diagnostics/word_stats/seal_record
    # with per-function permission keys over HTTP).
    "state-door-pack": {
        "version": "1.0.0",
        "dependencies": ["ticket-types-pack"],
        "components": [
            {"name": "state-door-pack", "version": "1.0.0",
             "interface": {"in": "http.state.import",
                           "out": "adopted-generation"},
             "permissions": ["syscall", "network.door"]},
            {"name": "function-tickets", "version": "1.0.0",
             "interface": {"in": "http.ticket.function",
                           "out": "receipt"},
             "permissions": ["syscall", "network.door",
                             "function.run", "function.admin"]}],
    },
    # GEN 10: self-heal — daemon auto re-imports the signed
    # bundle from APEX_BUNDLE_URL on boot (higher generation
    # only; failures serve current state), so a wiped host
    # recovers the home generation with no operator POST.
    "self-heal-pack": {
        "version": "1.0.0",
        "dependencies": ["state-door-pack"],
        "components": [
            {"name": "self-heal-pack", "version": "1.0.0",
             "interface": {"in": "env.bundle-url",
                           "out": "adopted-generation"},
             "permissions": ["syscall", "network.door"]},
            {"name": "boot-reimport", "version": "1.0.0",
             "interface": {"in": "boot+signed-bundle",
                           "out": "boot_import-status"},
             "permissions": ["syscall"]}],
    },
    # GEN 11: citizen process isolation supervisors (sealed
    # subprocess per citizen, restart+backoff+circuit breaker)
    # + scheduler Sparks daily budget enforcement (40/day/payer).
    "isolation-pack": {
        "version": "1.0.0",
        "dependencies": ["self-heal-pack"],
        "components": [
            {"name": "isolation-pack", "version": "1.0.0",
             "interface": {"in": "citizen-process",
                           "out": "supervised-citizen"},
             "permissions": ["syscall"]},
            {"name": "sparks-budget", "version": "1.0.0",
             "interface": {"in": "priced-job",
                           "out": "routed-or-budget-refused"},
             "permissions": ["syscall", "ledger.spend"]}],
    },
    # GEN 12: Live Sleep idle consolidation school (Kaream
    # 2026-12-14) — citizens train in tiny exam-gated slices
    # while idle, wake preempts, promotion Kaream only.
    # live_sleep.py plans/judges; never launches training.
    "live-sleep-pack": {
        "version": "1.0.0",
        "dependencies": ["isolation-pack"],
        "components": [
            {"name": "live-sleep-pack", "version": "1.0.0",
             "interface": {"in": "idle-citizen+guard-feedback",
                           "out": "exam-gated-candidate"},
             "permissions": ["syscall"]},
            {"name": "sleep-exam-gate", "version": "1.0.0",
             "interface": {"in": "candidate-scores",
                           "out": "pass-or-discard"},
             "permissions": ["syscall"]}],
    },
    # GEN 13: Memory Keeper permanent tool hookup (graduated
    # brain+tools, Kaream 2026-12-14). keeper_tools.py registry +
    # teacher selector feeds keeper_brain_desk; Form Guard exit;
    # tool-selection taught only in Live Sleep slices, exam-gated.
    "keeper-tools-pack": {
        "version": "1.0.0",
        "dependencies": ["live-sleep-pack"],
        "components": [
            {"name": "keeper-tools-pack", "version": "1.0.0",
             "interface": {"in": "keeper-ticket",
                           "out": "tool-fed-brain-reply"},
             "permissions": ["syscall", "tool.call"]},
            {"name": "keeper-form-guard", "version": "1.0.0",
             "interface": {"in": "brain-reply+store",
                           "out": "guarded-reply"},
             "permissions": ["syscall"]},
            {"name": "tool-selection-school", "version": "1.0.0",
             "interface": {"in": "idle-keeper+slice-curriculum",
                           "out": "exam-gated-candidate"},
             "permissions": ["syscall"]}],
    },
    # GEN 14: algorithm takes the Memory Keeper desk job
    # (Kaream 2026-12-15); she stays graduated citizen off-duty,
    # brain/checkpoint intact, training closed. Mechanical desk
    # (420/420 router) + Form Guard is authoritative.
    "keeper-mechanical-desk-pack": {
        "version": "1.0.0",
        "dependencies": ["keeper-tools-pack"],
        "components": [
            {"name": "keeper-mechanical-desk-pack", "version": "1.0.0",
             "interface": {"in": "keeper-ticket",
                           "out": "mechanical-guarded-reply"},
             "permissions": ["syscall", "tool.call"]},
            {"name": "keeper-citizen-offduty", "version": "1.0.0",
             "interface": {"in": "citizen-record",
                           "out": "graduated-off-duty"},
             "permissions": ["syscall"]}],
    },
    # GEN 15: Keeper city archivist/narrator (Kaream third option,
    # 2026-12-15) — she narrates what's stored from desk outputs
    # only; algorithm desk stays source of truth; citations
    # guard-checked; brain untouched, training closed.
    "keeper-archivist-pack": {
        "version": "1.0.0",
        "dependencies": ["keeper-mechanical-desk-pack"],
        "components": [
            {"name": "keeper-archivist-pack", "version": "1.0.0",
             "interface": {"in": "desk-records",
                           "out": "guarded-narration"},
             "permissions": ["syscall"]},
            {"name": "keeper-citation-guard", "version": "1.0.0",
             "interface": {"in": "narration+store",
                           "out": "citations-verified-or-blocked"},
             "permissions": ["syscall"]}],
    },
    # GEN 16: Factory finish (Kaream 2026-12-15) — jobs 1-20
    # as equipment, never citizens: jobs 3-7 built
    # (factory_floor.py), Factory+Spice+Engine+ImprovementLoop
    # wired as CLI ticket tools on tenant ledgers, foundry
    # answers/fingerprints persisted, inspect-on-cast, learner
    # slots 15-17 honest future-citizen slots. No training, no
    # hosted push; balances/ledger preserved by free proof.
    "factory-floor-pack": {
        "version": "1.0.0",
        "dependencies": ["keeper-archivist-pack"],
        "components": [
            {"name": "factory-floor-pack", "version": "1.0.0",
             "interface": {"in": "factory-ticket",
                           "out": "graded-receipt"},
             "permissions": ["syscall", "tool.call",
                             "ledger.spend"]},
            {"name": "repair-bay", "version": "1.0.0",
             "interface": {"in": "learn-rows",
                           "out": "diagnosis-report"},
             "permissions": ["syscall"]},
            {"name": "continuing-ed", "version": "1.0.0",
             "interface": {"in": "idle-citizen",
                           "out": "top-up-plan-only"},
             "permissions": ["syscall"]},
            {"name": "data-refinery", "version": "1.0.0",
             "interface": {"in": "jsonl-rows",
                           "out": "cleaned-rows+md5"},
             "permissions": ["syscall"]},
            {"name": "husk-shop", "version": "1.0.0",
             "interface": {"in": "body-plan-request",
                           "out": "spec-under-19.2m-cap"},
             "permissions": ["syscall"]},
            {"name": "equipment-forge", "version": "1.0.0",
             "interface": {"in": "guard-spec",
                           "out": "conformance-verdict"},
             "permissions": ["syscall"]},
            {"name": "spice-layer", "version": "1.0.0",
             "interface": {"in": "spice-ticket",
                           "out": "graded-receipt"},
             "permissions": ["syscall", "tool.call"]},
            {"name": "engine-room", "version": "1.0.0",
             "interface": {"in": "engine-task",
                           "out": "judged-run+honest-slots"},
             "permissions": ["syscall", "tool.call"]},
            {"name": "improvement-loop", "version": "1.0.0",
             "interface": {"in": "learn-ledgers",
                           "out": "cycle-report"},
             "permissions": ["syscall", "tool.call"]}],
    },
    # GEN 17: Ghost City Engine finish (Kaream 2026-12-15) —
    # full ghost simulation (tools+permissions, escrow holds,
    # daily Sparks budget, standing laws, components/generation),
    # multi-plan compare, structured candidates selecting the
    # Factory foundry subject, inspector-gated lesson press,
    # CLI --plan, tenant ghost-run ledger. Equipment, no
    # training, no hosted push; balances preserved by free proof.
    "ghost-engine-pack": {
        "version": "1.0.0",
        "dependencies": ["factory-floor-pack"],
        "components": [
            {"name": "ghost-engine-pack", "version": "1.0.0",
             "interface": {"in": "ghost-plan(s)+snapshot",
                           "out": "ranked-weaknesses+exam+lessons"},
             "permissions": ["syscall", "tool.call",
                             "ledger.spend"]},
            {"name": "ghost-city", "version": "2.0.0",
             "interface": {"in": "snapshot+ledger+plan",
                           "out": "structured-candidates"},
             "permissions": ["syscall", "tool.call"]}],
    },
    # GEN 18: Phantom brain wired into city tickets (Kaream
    # 2026-12-15, finish the installs = fresh Proceed for the
    # checkpoint load). R53 graduated brain+lock, home-only:
    # the checkpoint lives on this machine, the brain path runs
    # under the project venv interpreter, and nothing is pushed
    # to the hosted daemon. Same-named component for idempotency.
    "phantom-brain-pack": {
        "version": "1.0.0",
        "dependencies": ["ghost-engine-pack"],
        "components": [
            {"name": "phantom-brain-pack", "version": "1.0.0",
             "interface": {"in": "ticket-text",
                           "out": "guarded-reply"},
             "permissions": ["syscall", "tool.call"]},
            {"name": "phantom-brain", "version": "1.0.0",
             "interface": {"in": "ticket-text",
                           "out": "guarded-reply"},
             "permissions": ["syscall", "tool.call"]}],
    },
    "daemon-pack": {
        "version": "1.0.0",
        "dependencies": ["network-pack"],
        "components": [{"name": "daemon-pack", "version": "1.0.0",
                        "interface": {"in": "http.read",
                                      "out": "status+display"},
                        "permissions": ["syscall", "network.door"]}],
    },
    "network-pack": {
        "version": "1.0.0",
        "dependencies": ["tools-pack"],
        "components": [{"name": "network-pack", "version": "1.0.0",
                        "interface": {"in": "network.door",
                                      "out": "function-result"},
                        "permissions": ["syscall", "network.door",
                                        "function.run"]}],
    },
}


class BootRefused(Exception):
    def __init__(self, result):
        super().__init__(result.get("reason", "boot_refused"))
        self.result = result


FACTORY_TOOLS = (
    "exam", "lesson_press", "repair_bay", "continuing_ed",
    "data_refinery", "husk_shop", "equipment_forge", "quest",
    "arena", "event_maker", "news_press", "workshop_demos",
    "morale_keeper", "engine_run", "improvement_cycle")


def _factory_summary(tool, result):
    """One-line honest summary of a Factory floor result."""
    if isinstance(result, list):
        return f"{len(result)} lesson(s) pressed"
    if not isinstance(result, dict):
        return repr(result)
    if tool == "exam":
        return repr(result)
    if not result.get("ok", True) and result.get("status"):
        return f"refused {result['status']}: {result.get('error')}"
    keys = {
        "repair_bay": ("status", "verified_rows", "fingerprint"),
        "continuing_ed": ("citizen", "plan_only",
                          "launches_training"),
        "data_refinery": ("kept_count", "dropped_count",
                          "dataset_md5"),
        "husk_shop": ("name", "params", "cap", "spec_only"),
        "equipment_forge": ("approved", "guard_count",
                            "fingerprint"),
        "quest": ("quest",),
        "arena": ("match",),
        "event_maker": ("event",),
        "news_press": ("counts",),
        "workshop_demos": ("demo",),
        "morale_keeper": ("suggested_difficulty", "standing"),
        "engine_run": ("status", "grade", "proposal"),
        "improvement_cycle": ("cycle",),
    }.get(tool, ())
    shown = {}
    for key in keys:
        value = result.get(key)
        if key == "cycle" and isinstance(value, dict):
            value = {k: value.get(k) for k in
                     ("cycle_id", "status", "verified_rows",
                      "spent", "verdict")}
        shown[key] = value
    return repr(shown)


class ApexCLI:
    """One boot of the OS: auto-load in, auto-save out."""

    def __init__(self, state_path):
        self.state_path = Path(state_path)
        # Tenant dir beside the state file: money + registry copies
        # live here, never in the real city books.
        self.tenant_dir = (self.state_path.parent
                           / (self.state_path.stem + "_tenant"))
        self.wire = None            # CitizenWire, built on demand
        self.osys = None
        self.restored = False
        self.quarantined_to = None
        self._boot_checksum = None
        self._save_disabled = False
        self._saved = False

    # ------------------------------------------------------------- boot
    def boot(self, quarantine=False):
        """Auto-load. Raises BootRefused on corrupt state."""
        if self.tenant_dir.exists():
            city_dir = str(self.tenant_dir)
        else:
            # No tenant yet: read citizens/tools from the real
            # registry (read-only); sparks figures honestly empty
            # until the first ticket creates the tenant ledger.
            city_dir = str(HERE)
        self.osys = apex_os.ApexOS(city_dir=city_dir)
        result = apex_persist.load_state(self.osys, self.state_path)
        if not result["ok"]:
            if quarantine and self.state_path.exists():
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                aside = self.state_path.with_name(
                    f"{self.state_path.name}.corrupt-{stamp}")
                os.replace(self.state_path, aside)
                self.quarantined_to = aside
                self.osys = apex_os.ApexOS(city_dir=city_dir)
                result = apex_persist.load_state(self.osys,
                                                 self.state_path)
            else:
                # Never overwrite the evidence on the way out.
                self._save_disabled = True
                raise BootRefused(result)
        self.osys.state_path = str(self.state_path)
        self.restored = not result.get("first_boot", False)
        self._boot_checksum = apex_persist._checksum(
            apex_persist.state_dict(self.osys))
        atexit.register(self.save_if_changed)
        return result

    def banner(self):
        gen = self.osys.updater.current
        if self.quarantined_to is not None:
            how = (f"corrupt state quarantined to "
                   f"{self.quarantined_to.name}; genesis boot")
        elif self.restored:
            how = f"state restored from {self.state_path}"
        else:
            how = f"genesis first boot (no state file at " \
                  f"{self.state_path})"
        return f"⌬ APEX CLI · GEN {gen} · {how}"

    # ---------------------------------------------------------- shutdown
    def save_if_changed(self):
        """Auto-save on shutdown, only if state really changed."""
        if self._save_disabled or self.osys is None or self._saved:
            return None
        current = apex_persist._checksum(
            apex_persist.state_dict(self.osys))
        if current == self._boot_checksum:
            return None             # read-only command: no rewrite
        saved = apex_persist.save_state(self.osys, self.state_path)
        self._saved = True
        self._boot_checksum = current
        return saved

    # ------------------------------------------------------------- wire
    def _citizen_wire(self):
        """Build the ticket wire on the tenant ledger, OS state
        carried over from boot (counters continue, not zero)."""
        if self.wire is not None:
            return self.wire
        import apex_admin_wire
        import apex_census_wire
        import apex_citizen_wire
        import apex_diag_wire
        import apex_date_wire
        import apex_file_wire
        import apex_function_wire
        import apex_factory_floor_wire
        import apex_ghost_factory_wire
        import apex_phantom_brain_wire
        import apex_time_wire
        import apex_write_wire
        wire = apex_phantom_brain_wire.PhantomBrainWire(
            workdir=str(self.tenant_dir))
        # The wire built its own fresh ApexOS; load the booted
        # state into it so this process continues the city's
        # counters/generation instead of restarting them.
        if self.state_path.exists():
            loaded = apex_persist.load_state(wire.osys,
                                             self.state_path)
            if not loaded["ok"]:    # boot already proved it loads
                raise BootRefused(loaded)
        else:
            # Genesis: carry over anything boot already did.
            wire.osys = self.osys
            wire.osys.city_dir = str(self.tenant_dir)
        # All ticket tools registered on whichever OS instance
        # carries the counters (idempotent; covers restored state
        # saved before get_time/get_date existed).
        wire.osys.aios.register_tool(apex_citizen_wire.LABEL,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_time_wire.LABEL_TIME,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_date_wire.LABEL_DATE,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_file_wire.LABEL_FILE,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_write_wire.LABEL_WRITE,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_census_wire.LABEL_CENSUS,
                                     "tool.call")
        wire.osys.aios.register_tool(apex_diag_wire.LABEL_DIAG,
                                     "tool.call")
        wire.osys.aios.register_tool(
            apex_function_wire.LABEL_FUNCTION, "tool.call")
        wire.osys.aios.register_tool(
            apex_ghost_factory_wire.LABEL_GHOST_FACTORY,
            "tool.call")
        for label in apex_factory_floor_wire.TOOL_LABELS.values():
            wire.osys.aios.register_tool(label, "tool.call")
        wire.osys.aios.register_tool(
            apex_phantom_brain_wire.LABEL_BRAIN, "tool.call")
        self.osys = wire.osys
        self.wire = wire
        return wire

    def close(self):
        if self.wire is not None:
            self.wire.close()       # restores sparks ledger path
            self.wire = None

    # ---------------------------------------------------------- commands
    def cmd_display(self, which, color):
        snap = self.osys.snapshot()
        render = {"status": apex_display.render_central,
                  "central": apex_display.render_central,
                  "left": apex_display.render_left,
                  "right": apex_display.render_right}[which]
        print(render(snap, color=color))
        self._print_counters_balances(snap)

    def _print_counters_balances(self, snap=None):
        snap = snap or self.osys.snapshot()
        k, a = snap["kernel"], snap["aios"]
        print(f"counters: gates={k['gates_checked']} "
              f"keys={k['keys_issued']}/{k['keys_refused']} "
              f"routed={a['routed']} syscalls={a['syscalls']} "
              f"tool_calls={a['tool_calls']} "
              f"gen={snap['generation']}")
        revoked = k.get("revoked_keys") or []
        if revoked:
            print("revoked keys: " + ", ".join(
                f"{r['holder']}:{r['capability']}"
                for r in revoked))
        ref = apex_persist.state_dict(self.osys)["sparks_reference"]
        bal = ref["balances"]
        outside = (f"outside-caller={bal['outside-caller']} "
                   if "outside-caller" in bal else "")
        print(f"balances (tenant ledger): "
              f"phantom={bal.get('phantom', 0)} "
              f"checker={bal.get('checker', 0)} {outside}"
              f"escrow_open={sum(ref['escrow_open'].values())} "
              f"sparks_entries={ref['entries']}")

    def cmd_ticket(self, payer, worker, expression, price,
                   tool="calculate", path=None, output=None,
                   target=None, scope=None, text=None,
                   function="word_stats", plan=None, plans=None):
        wire = self._citizen_wire()
        import sparks
        if not sparks.supply_report()["minted_total"]:
            # Empty tenant ledger: genesis seed, real capped mint,
            # announced — never silent money.
            print("genesis seed (empty tenant ledger):",
                  wire.seed("phantom", 25), wire.seed("checker", 5))
        if tool == "phantom_brain":
            # Phantom is the brain, so he is the worker; the CLI
            # defaults (phantom pays checker) swap for this tool.
            if payer == "phantom" and worker == "checker":
                payer, worker = "checker", "phantom"
            result = wire.route_phantom_brain_ticket(
                text or "", payer=payer, worker=worker,
                price=price)
            brain = result.get("result") or {}
            tools_used = [c.get("tool") for c in
                          brain.get("tool_calls") or []]
            what = (f"phantom_brain[{brain.get('status')}] "
                    f"reply={brain.get('reply')!r} "
                    f"tools={tools_used} "
                    f"{brain.get('seconds')}s "
                    f"{brain.get('tokens_per_second')} tok/s")
        elif tool in FACTORY_TOOLS:
            result = wire.route_factory_ticket(
                tool, payer=payer, worker=worker, price=price)
            what = (f"{tool} -> "
                    f"{_factory_summary(tool, result.get('result'))}")
        elif tool == "ghost_factory":
            result = wire.route_ghost_factory_ticket(
                payer=payer, worker=worker, price=price,
                plan=plan, plans=plans)
            res = result.get("result") or {}
            exam = res.get("exam") or {}
            comparison = res.get("comparison") or {}
            what = (f"ghost_factory steps="
                    f"{len(res.get('ghost_steps') or [])} "
                    f"candidates="
                    f"{len(res.get('exam_candidates') or [])} "
                    f"winner={comparison.get('winner')} "
                    f"exam[{exam.get('subject')}] "
                    f"{exam.get('prompt')!r} -> "
                    f"{exam.get('answer')} "
                    f"passed={exam.get('passed')} "
                    f"lessons_pressed="
                    f"{len(res.get('lessons_pressed') or [])} "
                    f"ghost_run="
                    f"{(res.get('ghost_run_persisted') or {}).get('run_id')}")
        elif tool == "custom_function":
            import apex_admin_wire
            import apex_function_wire
            fname = function or "word_stats"
            # CLI owns both known functions; re-register any
            # stub/absent code explicitly, announced, so the
            # persisted manifest carries both with capabilities.
            for known_fn, prior in \
                    wire.ensure_all_functions().items():
                if prior != "live":
                    print(f"custom function {known_fn}: "
                          f"code {prior} after boot; owner "
                          f"re-registering (code is not "
                          f"persisted)")
            if payer == apex_admin_wire.OUTSIDE_CALLER:
                seed = wire.ensure_outside_caller()
                if seed.get("seeded"):
                    print(f"outside-caller seed (announced capped "
                          f"mint, E4): {seed['amount']} Sparks, "
                          f"balance {seed['balance']}")
                result = wire.route_outside_ticket(
                    payer=payer, worker=worker,
                    text=text or apex_function_wire.DEFAULT_TEXT,
                    price=price)
            elif fname == apex_admin_wire.ADMIN_FUNCTION:
                result = wire.route_admin_ticket(
                    payer=payer, worker=worker,
                    text=text or apex_admin_wire.DEFAULT_SEAL_TEXT,
                    price=price)
            else:
                result = wire.route_function_ticket(
                    payer=payer, worker=worker,
                    text=text or apex_function_wire.DEFAULT_TEXT,
                    price=price)
            what = (f"custom_function {fname} via "
                    f"network door result={result.get('result')}")
        elif tool == "run_diagnostics":
            import apex_diag_wire
            result = wire.route_diag_ticket(
                payer=payer, worker=worker,
                scope=scope or apex_diag_wire.DEFAULT_SCOPE,
                price=price)
            checks = result.get("checks") or []
            what = (f"run_diagnostics scope="
                    f"{scope or apex_diag_wire.DEFAULT_SCOPE} "
                    f"checks="
                    f"{[(c['name'], c['ok']) for c in checks]} "
                    f"verdict={result.get('verdict')} digest="
                    f"{str(result.get('digest'))[:16]}…")
        elif tool == "list_files":
            result = wire.route_census_ticket(
                payer=payer, worker=worker,
                path=path or "", price=price)
            names = [e["name"] for e in
                     (result.get("entries") or [])]
            what = (f"list_files path={path or ''!r} "
                    f"entries={names} counts="
                    f"{result.get('counts')} digest="
                    f"{str(result.get('digest'))[:16]}…")
        elif tool == "scale_image":
            import apex_write_wire
            result = wire.route_write_ticket(
                payer=payer, worker=worker,
                path=path or apex_write_wire.DEFAULT_PATH,
                output=output or apex_write_wire.DEFAULT_OUTPUT,
                target=target or apex_write_wire.DEFAULT_TARGET,
                price=price)
            what = (f"scale_image {result.get('path')} -> "
                    f"{result.get('output')} "
                    f"{result.get('output_size')} "
                    f"sha256={str(result.get('sha256'))[:16]}…")
        elif tool == "read_text_file":
            import apex_file_wire
            result = wire.route_file_ticket(
                payer=payer, worker=worker,
                path=path or apex_file_wire.DEFAULT_PATH, price=price)
            what = (f"read_text_file {result.get('path')} "
                    f"sha256={str(result.get('sha256'))[:16]}…")
        elif tool == "get_date":
            result = wire.route_date_ticket(
                payer=payer, worker=worker, price=price)
            what = f"get_date = {result.get('result')} " \
                   f"(America/Chicago)"
        elif tool == "get_time":
            result = wire.route_time_ticket(
                payer=payer, worker=worker, price=price)
            what = f"get_time = {result.get('result')} " \
                   f"(America/Chicago)"
        else:
            result = wire.route_citizen_ticket(
                payer=payer, worker=worker, expression=expression,
                price=price)
            what = f"{expression} = {result.get('result')}"
        if result["ok"]:
            print(f"ticket {result['ticket_id']}  {payer} pays "
                  f"{worker}  {what}  "
                  f"price {price} Sparks  grade {result['grade']}  "
                  f"settled {result['settled']}")
        else:
            print(f"ticket refused at {result.get('refused_at')}: "
                  f"{result.get('step')}")
            if tool == "phantom_brain":
                # The brain's honest refusal / cap reply, verbatim.
                print(f"  {what}")
        bal_b, bal_a = result["balances_before"], \
            result["balances_after"]
        print(f"balances: payer {bal_b['payer']}->{bal_a['payer']}  "
              f"escrow {bal_b['escrow']}->{bal_a['escrow']}  "
              f"worker {bal_b['worker']}->{bal_a['worker']}  "
              f"total {bal_a['total']} conserved="
              f"{result['conserved']}")
        self._print_counters_balances()
        return 0 if result["ok"] else 1

    def cmd_update(self, name):
        pkg = KNOWN_PACKAGES.get(name)
        if pkg is None:
            print(json.dumps({"ok": False, "reason": "unknown_package",
                              "known": sorted(KNOWN_PACKAGES)},
                             indent=2))
            return 1
        installed = self.osys.fabric.components.get(name)
        if installed and installed["version"] == pkg["version"] \
                and self.restored:
            print(f"{name} {pkg['version']} already installed "
                  f"(generation {self.osys.updater.current}); "
                  f"nothing to do")
            return 0
        # Dependency precheck BEFORE registering/staging, so a
        # refused install leaves persisted state byte-unchanged
        # (registering + the stage alert would otherwise mutate it).
        missing = [d for d in pkg.get("dependencies", [])
                   if d not in self.osys.fabric.components]
        if missing:
            print(json.dumps(
                {"ok": False, "reason": "missing_dependencies",
                 "missing": missing, "package": name}, indent=2))
            return 1
        self.osys.updater.register_package(
            name, pkg["version"],
            requires_os=pkg.get("requires_os", "1.0.0"),
            dependencies=pkg.get("dependencies", []),
            components=pkg["components"])
        staged = self.osys.updater.stage(name)
        if not staged["ok"]:
            print(json.dumps(staged, indent=2))
            return 1
        applied = self.osys.updater.apply()
        print(f"update installed: {name} {pkg['version']} -> "
              f"generation {applied['generation']} "
              f"hash={applied['hash']} "
              f"({applied['changelog']})")
        self._print_counters_balances()
        return 0

    def cmd_rollback(self):
        rolled = self.osys.updater.rollback()
        print(json.dumps(rolled, indent=2))
        if rolled["ok"]:
            self._print_counters_balances()
        return 0 if rolled["ok"] else 1

    def cmd_revoke_key(self, holder, capability):
        result = self.osys.kernel.revoke_holder_key(holder,
                                                    capability)
        print(f"revoke-key {holder} {capability}: {result}")
        self._print_counters_balances()
        return 0 if result["ok"] else 1

    def cmd_reissue_key(self, holder, capability):
        result = self.osys.kernel.reissue_key(holder, capability)
        # never print the raw token
        shown = {k: v for k, v in result.items() if k != "key"}
        print(f"reissue-key {holder} {capability}: {shown} "
              f"(fresh token issued, not shown; old tokens dead)")
        self._print_counters_balances()
        return 0 if result["ok"] else 1

    def cmd_rotate_key(self, holder, capability):
        result = self.osys.kernel.rotate_key(holder, capability)
        shown = {k: v for k, v in result.items() if k != "key"}
        print(f"rotate-key {holder} {capability}: {shown} "
              f"(fresh token issued, not shown; old tokens dead)")
        self._print_counters_balances()
        return 0 if result["ok"] else 1

    def cmd_ideas(self, which, arg=None, plan=None, plans=None):
        """Idea installs over live tenant data. Ghost runs persist
        to the tenant ghost ledger when a tenant exists; the OS
        state file itself is never rewritten by a ghost run."""
        import apex_ideas
        entries = apex_ideas.load_entries(
            str(self.tenant_dir) if self.tenant_dir.exists()
            else str(HERE))
        snap = self.osys.snapshot()
        if which == "ghost":
            result = apex_ideas.ghost_report(
                snap, entries, plan=plan, plans=plans)
            if self.tenant_dir.exists():
                import ghost_engine
                winner = None
                if plans is not None and result.get("ranking"):
                    winner = result["ranking"][0]
                result = dict(result)
                result["ghost_run_persisted"] = \
                    ghost_engine.append_ghost_run(
                        self.tenant_dir, {
                            "source": "cli_ghost",
                            "outcome": "simulated",
                            "plan": plan, "plans": plans,
                            "winner": result.get("winner"),
                            "weaknesses": (winner or result).get(
                                "weaknesses"),
                            "exam_candidates": (winner or result)
                            .get("exam_candidates"),
                            "ghost_balances": (winner or result)
                            .get("ghost_balances"),
                            "sparks_delta": (winner or result).get(
                                "sparks_delta"),
                            "ghost_source_hash": result.get(
                                "source_hash"),
                            "real_state_untouched_by_ghost": True,
                        })
        elif which == "compress":
            result = apex_ideas.compression_report(
                entries, snap.get("alerts_active"))
        elif which == "workspace":
            result = apex_ideas.workspace_round(
                apex_ideas.workspace_live_bids(snap, entries))
        elif which == "counterfactual":
            seq = int(arg) if arg else next(
                (e["seq"] for e in entries
                 if e["kind"] == "mint"), None)
            result = apex_ideas.counterfactual(
                entries, remove_seq=seq)
        elif which == "delta":
            result = apex_ideas.delta_report(entries)
        else:
            result = {"ok": False, "reason": "unknown_idea"}
        print(json.dumps(result, indent=2, default=str))
        return 0 if result.get("ok") else 1

    def cmd_export_state(self, out):
        import apex_state_sync
        result = apex_state_sync.export_bundle(
            self.state_path, out or "apex_state_bundle.json",
            os.environ.get("APEX_SYNC_KEY"))
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1

    def cmd_import_state(self, bundle):
        import apex_state_sync
        result = apex_state_sync.import_bundle(
            bundle or "apex_state_bundle.json", self.state_path,
            os.environ.get("APEX_SYNC_KEY"))
        print(json.dumps(result, indent=2))
        if result["ok"]:
            # Imported state is the commit point; this process's
            # in-memory OS must not overwrite it on shutdown.
            self._save_disabled = True
            print("imported; restart to boot the adopted "
                  "generation")
        return 0 if result["ok"] else 1

    def cmd_functions(self):
        manifest = self.osys.functions.manifest()
        print(json.dumps(manifest, indent=2))
        print("known custom functions: word_stats (function.run; "
              "ticket --tool custom_function --text ...), "
              "seal_record (function.admin; --function "
              "seal_record); both called through the network "
              "door with the caller's own matching function key; "
              "--payer outside-caller buys word_stats as the "
              "non-citizen outside caller")
        if manifest:
            print("note: function code is not persisted; restored "
                  "functions refuse until re-registered by their "
                  "owner (function_code_not_persisted)")
        return 0


def _parse(argv):
    parser = argparse.ArgumentParser(
        prog="apex_cli.py",
        description="Phantom Apex OS front door: auto-load on "
                    "boot, auto-save on shutdown.")
    parser.add_argument("--state", default=None,
                        help="state file path (default: "
                             f"${ENV_VAR} or {DEFAULT_STATE})")
    parser.add_argument("--quarantine", action="store_true",
                        help="if the state file is corrupt, rename "
                             "it aside with a timestamp and boot "
                             "genesis (never deletes it)")
    parser.add_argument("--no-color", action="store_true",
                        help="plain text displays (no ANSI)")
    parser.add_argument("command", nargs="?", default="status",
                        choices=["status", "left", "central",
                                 "right", "ticket", "ask", "update",
                                 "rollback", "functions", "export-state",
                                 "import-state",
                                 "revoke-key", "reissue-key", "rotate-key",
                                 "ghost", "compress", "workspace",
                                 "counterfactual", "delta"])
    parser.add_argument("arg", nargs="?", default=None,
                        help="package name for update; bundle path for "
                             "export-state / import-state")
    parser.add_argument("--tool", default="calculate",
                        choices=["calculate", "get_time", "get_date",
                                 "read_text_file", "scale_image",
                                 "list_files", "run_diagnostics",
                                 "custom_function", "ghost_factory",
                                 "exam", "lesson_press", "repair_bay",
                                 "continuing_ed", "data_refinery",
                                 "husk_shop", "equipment_forge",
                                 "quest", "arena", "event_maker",
                                 "news_press", "workshop_demos",
                                 "morale_keeper", "engine_run",
                                 "improvement_cycle", "phantom_brain"],
                        help="ticket type (default calculate)")
    parser.add_argument("--path", default=None,
                        help="sandbox-relative file for "
                             "--tool read_text_file / scale_image "
                             "input PNG, or sandbox folder for "
                             "--tool list_files (default root)")
    parser.add_argument("--output", default=None,
                        help="sandbox-relative output PNG for "
                             "--tool scale_image (must not exist)")
    parser.add_argument("--target", default=None,
                        help="scale target for --tool scale_image "
                             "('2x', '0.5x', '16x16'; default 2x)")
    parser.add_argument("--scope", default=None,
                        help="diagnostics scope for --tool "
                             "run_diagnostics (gate|registry|"
                             "memory|tokenizer; default gate; "
                             "checkpoint/router/full-suite "
                             "refused pre-money)")
    parser.add_argument("--function", default="word_stats",
                        choices=["word_stats", "seal_record"],
                        help="custom function for --tool "
                             "custom_function (word_stats needs "
                             "function.run, seal_record needs "
                             "function.admin; default word_stats)")
    parser.add_argument("--text", default=None,
                        help="input text for --tool custom_function "
                             "word_stats (default: phantom apex "
                             "city network door open; cap 2000 "
                             "chars), or the ticket words for "
                             "--tool phantom_brain / the ask "
                             "command")
    parser.add_argument("--holder", default="outside-caller",
                        help="key holder for revoke-key / "
                             "reissue-key")
    parser.add_argument("--capability", default="network.door",
                        help="capability for revoke-key / "
                             "reissue-key")
    parser.add_argument("--payer", default="phantom")
    parser.add_argument("--worker", default="checker")
    parser.add_argument("--expression", default="12 * 8 + 6")
    parser.add_argument("--price", type=int, default=10)
    parser.add_argument(
        "--plan", default=None,
        help="ghost plan JSON: a step list [{payer,worker,price,"
             "tool,...}], or {\"plans\": {name: [steps]}} / "
             "{\"plans\": [{name, plan}]} to compare plans; "
             "for the ghost command and ticket --tool ghost_factory")
    return parser.parse_args(argv)


def _parse_plan_arg(raw):
    """--plan JSON -> (plan, plans, error)."""
    if raw is None:
        return None, None, None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return None, None, f"--plan is not valid JSON: {exc}"
    if isinstance(data, list):
        if data and all(isinstance(step, dict) for step in data):
            return data, None, None
        return None, None, "--plan list must be step objects"
    if isinstance(data, dict) and "plans" in data:
        plans = data["plans"]
        if isinstance(plans, (dict, list)) and plans:
            return None, plans, None
        return None, None, "--plan plans must be a non-empty " \
                           "object or list"
    if isinstance(data, dict) and isinstance(data.get("plan"), list):
        return data["plan"], None, None
    return None, None, "--plan must be a step list or " \
                       "{\"plans\": ...}"


def main(argv=None):
    args = _parse(list(sys.argv[1:] if argv is None else argv))
    state_path = (args.state or os.environ.get(ENV_VAR)
                  or str(DEFAULT_STATE))
    cli = ApexCLI(state_path)
    try:
        cli.boot(quarantine=args.quarantine)
    except BootRefused as refused:
        print(f"BOOT REFUSED: state file {cli.state_path} is "
              f"corrupt ({refused.result.get('reason')}). "
              f"File left untouched. Re-run with --quarantine to "
              f"rename it aside and boot genesis.")
        return 3
    plan, plans, plan_error = _parse_plan_arg(args.plan)
    if plan_error:
        print(plan_error)
        return 2
    color = not args.no_color and sys.stdout.isatty()
    print(cli.banner())
    try:
        if args.command in ("status", "left", "central", "right"):
            cli.cmd_display(args.command, color)
            rc = 0
        elif args.command == "ask":
            # Free brain ticket: checker -> phantom, price 0, so
            # balances are preserved; --text carries the words.
            rc = cli.cmd_ticket("checker", "phantom",
                                args.expression, 0,
                                tool="phantom_brain",
                                text=args.text or args.arg or "")
        elif args.command == "ticket":
            rc = cli.cmd_ticket(args.payer, args.worker,
                                args.expression, args.price,
                                tool=args.tool, path=args.path,
                                output=args.output,
                                target=args.target,
                                scope=args.scope, text=args.text,
                                function=args.function,
                                plan=plan, plans=plans)
        elif args.command == "update":
            rc = cli.cmd_update(args.arg or "display-pack")
        elif args.command == "rollback":
            rc = cli.cmd_rollback()
        elif args.command in ("ghost", "compress", "workspace",
                              "counterfactual", "delta"):
            rc = cli.cmd_ideas(args.command, args.arg,
                               plan=plan, plans=plans)
        elif args.command == "export-state":
            rc = cli.cmd_export_state(args.arg)
        elif args.command == "import-state":
            rc = cli.cmd_import_state(args.arg)
        elif args.command == "functions":
            rc = cli.cmd_functions()
        elif args.command == "revoke-key":
            rc = cli.cmd_revoke_key(args.holder, args.capability)
        elif args.command == "reissue-key":
            rc = cli.cmd_reissue_key(args.holder,
                                     args.capability)
        elif args.command == "rotate-key":
            rc = cli.cmd_rotate_key(args.holder,
                                    args.capability)
        else:                       # argparse choices guard this
            rc = 2
    finally:
        saved = cli.save_if_changed()
        if saved:
            print(f"state saved -> {saved['path']} "
                  f"(generation {saved['generation']}, "
                  f"{saved['bytes']} bytes, checksum verified on "
                  f"next boot)")
        cli.close()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
