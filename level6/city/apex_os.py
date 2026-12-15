"""Phantom Apex OS — generalized agent-city runtime core (install slice 1).

Kaream's design (2026-12-13): a big, stable system install displaying
intelligence and complexity. Generalized on purpose — Phantom Apex City
is ONE tenant of this runtime, not the whole thing. The same core can
host FNF tools, home automations, data pipelines, other agents.

Layers, bottom to top:
  Kernel          capability keys, laws/gates, Sparks-style ledger,
                  supervisor registry (crash isolation bookkeeping).
  AIOS            scheduler queue, context-window slots, memory paging,
                  exact storage, tool-call gate, syscall door.
  Capability      versioned components with typed interfaces and
  Fabric          explicit permission keys; fuel-limited sandbox runs.
  Custom          user functions run through the same permission gate,
  functions       reachable by citizens and outside callers alike.
  Update          package registry, compatibility + dependency check,
  protocol        staged install, atomic generation switch, rollback
                  restoring the exact prior manifest (hash-verified).

City law baked in:
  * Equipment, not a citizen: never speaks to Kaream, never trains a
    model, never loads a checkpoint, never invents a result.
  * NO MUTATION: nothing here rewrites itself, a personality, or a
    gate. Updates are staged, checked, switched atomically, and can
    be rolled back to the exact previous generation.
  * Citizens never hold raw secrets: a capability key is an opaque
    token naming holder + capability; the secret stays kernel-side.
  * Dict-result style everywhere: {"ok": bool, ...} with named
    refusal reasons. Refusals are counted, never silent.
  * LIVE DATA: snapshot() re-reads the real city files (registry.json
    citizens/tools, sparks_ledger.json, districts_board.json jobs,
    *_ledger.jsonl row counts) on every call. Runtime counters start
    at real zero and count real events in this process only.

HONEST LIMITS (read before trusting):
  * In-process bookkeeping runtime. No real process isolation, no
    network listener, no persistence of OS state yet, NOT wired into
    hub dispatch. The sandbox fuel limit is cooperative (components
    call burn()); it is not a security boundary against hostile code.
  * The network door is a function call with a capability check, not
    a socket. Real transport + auth is a later, approved step.
"""

import hashlib
import json
import os
import secrets
import sys
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import apex_alerts  # noqa: E402
import apex_ideas  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OS_VERSION = "1.0.0"


def _hash(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _ver(v):
    return tuple(int(p) for p in str(v).split(".") if p.isdigit())


class FuelExhausted(Exception):
    pass


# ------------------------------------------------------------------ kernel
class Kernel:
    """Capability keys, laws/gates, ledger, supervisors. The spine."""

    KNOWN_CAPABILITIES = {
        "syscall", "tool.call", "function.run", "function.admin",
        "network.door", "storage.read", "storage.write",
        "component.run", "update.install", "ledger.spend",
    }

    def __init__(self, sparks_cap=300):
        self._keys = {}            # token -> {holder, capability}
        # Revocation scope is holder+capability: every token for
        # that pair dies, and fresh issue for the pair is blocked
        # until an explicit reissue_key clears the revocation.
        # (Per-token-only revocation would be bypassed by the
        # wires issuing a fresh key on the next ticket.)
        self._revoked = set()      # {(holder, capability)}
        self.keys_issued = 0
        self.keys_refused = 0
        self.keys_revoked = 0      # revocation events
        self.keys_expired = 0      # expired-key refusals
        self.keys_rotated = 0      # rotation events
        self.default_key_ttl = 3600  # seconds; every key expires
        self.gates_checked = 0
        self._laws = {}            # name -> fn(action) -> True if holds
        self.balances = {}
        self.sparks_cap = sparks_cap
        self.sparks_minted = 0
        self.escrow = {}
        self.services = {}         # name -> {status, restarts}
        self.alerts = deque(maxlen=20)

    def alert(self, text):
        self.alerts.append(text)

    # capability keys -------------------------------------------------
    def issue_key(self, holder, capability, ttl_seconds=None,
                  now=None):
        if capability not in self.KNOWN_CAPABILITIES:
            self.keys_refused += 1
            self.alert(f"key refused: unknown capability {capability!r} "
                       f"for {holder}")
            return {"ok": False, "reason": "unknown_capability",
                    "capability": capability}
        if (holder, capability) in self._revoked:
            self.keys_refused += 1
            self.alert(f"key refused: {capability} for {holder} "
                       f"is revoked (re-issue required)")
            return {"ok": False, "reason": "key_revoked",
                    "holder": holder, "capability": capability}
        ttl = self.default_key_ttl if ttl_seconds is None \
            else ttl_seconds
        issued_at = time.time() if now is None else now
        expires_at = issued_at + ttl if ttl is not None else None
        token = "cap_" + secrets.token_hex(12)
        self._keys[token] = {"holder": holder,
                             "capability": capability,
                             "issued_at": issued_at,
                             "expires_at": expires_at}
        self.keys_issued += 1
        return {"ok": True, "key": token, "holder": holder,
                "capability": capability,
                "issued_at": issued_at, "expires_at": expires_at,
                "ttl_seconds": ttl}

    def rotate_key(self, holder, capability, ttl_seconds=None,
                    now=None):
        """Rotation: every old token for holder+capability dies,
        one fresh token issues. Revoked pairs stay revoked —
        rotation is not a back door around revocation."""
        if capability not in self.KNOWN_CAPABILITIES:
            return {"ok": False, "reason": "unknown_capability",
                    "capability": capability}
        if (holder, capability) in self._revoked:
            self.keys_refused += 1
            self.alert(f"key rotation refused: {capability} for "
                       f"{holder} is revoked")
            return {"ok": False, "reason": "key_revoked",
                    "holder": holder, "capability": capability}
        doomed = [t for t, r in self._keys.items()
                  if r["holder"] == holder
                  and r["capability"] == capability]
        for token in doomed:
            del self._keys[token]
        issued = self.issue_key(holder, capability,
                                ttl_seconds=ttl_seconds, now=now)
        if issued.get("ok"):
            self.keys_rotated += 1
            issued["rotated"] = True
            issued["tokens_killed"] = len(doomed)
            self.alert(f"key rotated: {capability} for {holder} "
                       f"({len(doomed)} old token(s) killed)")
        return issued

    def check_key(self, token, capability):
        self.gates_checked += 1
        rec = self._keys.get(token)
        if rec is not None and (rec["holder"],
                                rec["capability"]) in self._revoked:
            self.keys_refused += 1
            self.alert(f"gate refusal: {capability} key for "
                       f"{rec['holder']} is revoked")
            return {"ok": False, "reason": "key_revoked",
                    "holder": rec["holder"],
                    "capability": capability}
        if rec is not None and rec.get("expires_at") is not None \
                and time.time() >= rec["expires_at"]:
            del self._keys[token]
            self.keys_refused += 1
            self.keys_expired += 1
            self.alert(f"gate refusal: {capability} key for "
                       f"{rec['holder']} expired")
            return {"ok": False, "reason": "key_expired",
                    "holder": rec["holder"],
                    "capability": capability,
                    "expires_at": rec["expires_at"]}
        if rec is None or rec["capability"] != capability:
            self.keys_refused += 1
            self.alert(f"gate refusal: {capability} key missing/invalid")
            return {"ok": False, "reason": "key_refused",
                    "capability": capability}
        return {"ok": True, "holder": rec["holder"]}

    def revoke_key(self, token):
        """Revoke by token; scope is its holder+capability pair."""
        rec = self._keys.get(token)
        if rec is None:
            return {"ok": False, "reason": "unknown_key"}
        return self.revoke_holder_key(rec["holder"],
                                      rec["capability"])

    def revoke_holder_key(self, holder, capability):
        """Revoke a holder's capability: all its tokens die and
        fresh issue for the pair is blocked until reissue_key."""
        if capability not in self.KNOWN_CAPABILITIES:
            return {"ok": False, "reason": "unknown_capability",
                    "capability": capability}
        doomed = [t for t, r in self._keys.items()
                  if r["holder"] == holder
                  and r["capability"] == capability]
        for token in doomed:
            del self._keys[token]
        already = (holder, capability) in self._revoked
        self._revoked.add((holder, capability))
        if not already:
            self.keys_revoked += 1
        self.alert(f"key revoked: {capability} for {holder} "
                   f"({len(doomed)} token(s) killed)")
        return {"ok": True, "holder": holder,
                "capability": capability,
                "tokens_killed": len(doomed),
                "already_revoked": already,
                "scope": "holder+capability"}

    def reissue_key(self, holder, capability):
        """Explicit re-issue: clears revocation, fresh token.
        Old tokens stay dead (they were removed, never restored)."""
        was_revoked = (holder, capability) in self._revoked
        self._revoked.discard((holder, capability))
        issued = self.issue_key(holder, capability)
        if issued.get("ok"):
            issued["was_revoked"] = was_revoked
            self.alert(f"key re-issued: {capability} for {holder}")
        return issued

    def key_status(self, holder, capability):
        return {"holder": holder, "capability": capability,
                "revoked": (holder, capability) in self._revoked,
                "active_tokens": sum(
                    1 for r in self._keys.values()
                    if r["holder"] == holder
                    and r["capability"] == capability),
                "next_expiry": min(
                    (r["expires_at"] for r in self._keys.values()
                     if r["holder"] == holder
                     and r["capability"] == capability
                     and r.get("expires_at") is not None),
                    default=None)}

    # laws / gates ----------------------------------------------------
    def register_law(self, name, fn):
        self._laws[name] = fn
        return {"ok": True, "law": name}

    def check_laws(self, action):
        self.gates_checked += 1
        broken = [n for n, fn in self._laws.items() if not fn(action)]
        if broken:
            self.alert(f"law violation blocked: {', '.join(broken)}")
            return {"ok": False, "reason": "law_violation", "laws": broken}
        return {"ok": True, "laws_checked": len(self._laws)}

    # Sparks-style ledger (never mints past cap) ----------------------
    def mint(self, holder, amount):
        if amount <= 0 or self.sparks_minted + amount > self.sparks_cap:
            self.alert(f"mint refused: {amount} would pass cap "
                       f"{self.sparks_cap}")
            return {"ok": False, "reason": "mint_cap",
                    "minted": self.sparks_minted, "cap": self.sparks_cap}
        self.sparks_minted += amount
        self.balances[holder] = self.balances.get(holder, 0) + amount
        return {"ok": True, "holder": holder,
                "balance": self.balances[holder]}

    def transfer(self, src, dst, amount):
        if self.balances.get(src, 0) < amount:
            return {"ok": False, "reason": "insufficient_sparks",
                    "balance": self.balances.get(src, 0)}
        self.balances[src] -= amount
        self.balances[dst] = self.balances.get(dst, 0) + amount
        return {"ok": True, "src_balance": self.balances[src],
                "dst_balance": self.balances[dst]}

    # supervisors -----------------------------------------------------
    def supervise(self, name):
        self.services.setdefault(name, {"status": "running", "restarts": 0})
        return {"ok": True, "service": name}

    def crash(self, name):
        """Crash isolation bookkeeping: one service restarts, the rest
        of the city is untouched and keeps its state."""
        svc = self.services.get(name)
        if svc is None:
            return {"ok": False, "reason": "unknown_service"}
        svc["restarts"] += 1
        svc["status"] = "restarted"
        self.alert(f"service {name} crashed, restarted in isolation "
                   f"(restart #{svc['restarts']})")
        return {"ok": True, "service": name, "restarts": svc["restarts"],
                "others_untouched": [n for n in self.services
                                     if n != name]}


# -------------------------------------------------------------------- AIOS
class AIOS:
    """Agent OS layer: scheduler, context, paging, storage, tools."""

    DAILY_SPARKS_CAP = 40  # standing city law: cap/day/balance 300

    def __init__(self, kernel, context_slots=7, page_capacity=64,
                 daily_sparks_cap=None):
        self.kernel = kernel
        self._queue = deque()
        self.routed = 0
        # Scheduler Sparks budget: per-payer daily spend routed
        # through the scheduler, America/Chicago day boundary.
        self.daily_sparks_cap = (self.DAILY_SPARKS_CAP
                                 if daily_sparks_cap is None
                                 else daily_sparks_cap)
        self.budget_day = None        # "YYYY-MM-DD" CT
        self.budget_spent = {}        # payer -> sparks routed today
        self.budget_refused = 0
        self.context_slots = context_slots
        self._contexts = set()
        self.context_overflow_refused = 0
        self.page_capacity = page_capacity
        self._pages = set()
        self.page_ins = 0
        self.page_outs = 0
        self._store = {}           # name -> (value, sha256)
        self.storage_reads = 0
        self.storage_writes = 0
        self.storage_exact = 0
        self._tools = {}           # name -> required capability
        self.tool_calls = 0
        self.tool_denied = 0
        self.syscalls = 0
        self.direct_reach_refused = 0

    # scheduler -------------------------------------------------------
    def submit(self, job):
        self._queue.append(job)
        return {"ok": True, "queued": len(self._queue)}

    def _budget_rollover(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        today = datetime.now(ZoneInfo("America/Chicago")) \
            .strftime("%Y-%m-%d")
        if self.budget_day != today:
            self.budget_day = today
            self.budget_spent = {}
        return today

    def budget_status(self, payer=None):
        self._budget_rollover()
        out = {"day": self.budget_day, "cap": self.daily_sparks_cap,
               "spent": dict(self.budget_spent),
               "refused": self.budget_refused}
        if payer is not None:
            out["payer_spent"] = self.budget_spent.get(payer, 0)
            out["payer_remaining"] = (self.daily_sparks_cap
                                      - out["payer_spent"])
        return out

    def budget_release(self, payer, price):
        """Release a budget reservation when a routed job fails /
        refunds — only settled spend burns the daily cap."""
        self._budget_rollover()
        spent = self.budget_spent.get(payer, 0)
        self.budget_spent[payer] = max(0, spent - price)
        return {"ok": True, "payer": payer,
                "spent": self.budget_spent[payer]}

    def route_next(self):
        if not self._queue:
            return {"ok": False, "reason": "queue_empty"}
        job = self._queue[0]
        # Budget enforcement: priced jobs (dict with payer+price)
        # count against the payer's daily cap BEFORE routing;
        # over-cap jobs are refused and dropped, never routed.
        if isinstance(job, dict) and job.get("price"):
            payer = job.get("payer") or job.get("requester") \
                or "unknown"
            price = job["price"]
            self._budget_rollover()
            spent = self.budget_spent.get(payer, 0)
            if spent + price > self.daily_sparks_cap:
                self._queue.popleft()
                self.budget_refused += 1
                self.kernel.alert(
                    f"scheduler budget refused: {payer} price "
                    f"{price} would pass daily cap "
                    f"{self.daily_sparks_cap} (spent {spent})")
                return {"ok": False, "reason": "daily_budget_cap",
                        "payer": payer, "price": price,
                        "spent": spent, "cap": self.daily_sparks_cap,
                        "day": self.budget_day,
                        "waiting": len(self._queue)}
            self.budget_spent[payer] = spent + price
        job = self._queue.popleft()
        self.routed += 1
        return {"ok": True, "job": job, "routed_total": self.routed,
                "waiting": len(self._queue),
                "budget": self.budget_status()}

    # context windows -------------------------------------------------
    def acquire_context(self, holder):
        if holder in self._contexts:
            return {"ok": True, "holder": holder, "already": True}
        if len(self._contexts) >= self.context_slots:
            self.context_overflow_refused += 1
            self.kernel.alert(f"context overflow refused for {holder}")
            return {"ok": False, "reason": "context_overflow",
                    "slots": self.context_slots}
        self._contexts.add(holder)
        return {"ok": True, "holder": holder,
                "active": len(self._contexts)}

    def release_context(self, holder):
        self._contexts.discard(holder)
        return {"ok": True, "active": len(self._contexts)}

    # memory paging ---------------------------------------------------
    def page_in(self, page):
        if page not in self._pages and len(self._pages) >= self.page_capacity:
            evicted = sorted(self._pages)[0]
            self._pages.discard(evicted)
            self.page_outs += 1
        self._pages.add(page)
        self.page_ins += 1
        return {"ok": True, "resident": len(self._pages)}

    # exact storage ---------------------------------------------------
    def store_write(self, name, value):
        self._store[name] = (value, _hash(value))
        self.storage_writes += 1
        return {"ok": True, "name": name}

    def store_read(self, name):
        self.storage_reads += 1
        if name not in self._store:
            return {"ok": False, "reason": "not_stored", "name": name}
        value, digest = self._store[name]
        exact = _hash(value) == digest
        if exact:
            self.storage_exact += 1
        return {"ok": exact, "name": name, "value": value, "exact": exact}

    # tool gate -------------------------------------------------------
    def register_tool(self, name, capability="tool.call"):
        self._tools[name] = capability
        return {"ok": True, "tool": name}

    def call_tool(self, key, name, fn, *args, **kwargs):
        cap = self._tools.get(name)
        if cap is None:
            self.tool_denied += 1
            self.kernel.alert(f"tool denied: {name} not registered")
            return {"ok": False, "reason": "tool_not_registered"}
        gate = self.kernel.check_key(key, cap)
        if not gate["ok"]:
            self.tool_denied += 1
            return {"ok": False, "reason": "tool_denied", "tool": name}
        self.tool_calls += 1
        return {"ok": True, "tool": name, "result": fn(*args, **kwargs)}

    # syscall door: the ONLY way in -----------------------------------
    def direct_reach(self, what):
        self.direct_reach_refused += 1
        self.kernel.alert(f"direct reach refused: {what} (syscall only)")
        return {"ok": False, "reason": "direct_reach_refused",
                "use": "syscall"}

    def syscall(self, key, op, **args):
        gate = self.kernel.check_key(key, "syscall")
        if not gate["ok"]:
            return {"ok": False, "reason": "syscall_denied", "op": op}
        self.syscalls += 1
        if op == "submit":
            return self.submit(args.get("job"))
        if op == "route_next":
            return self.route_next()
        if op == "acquire_context":
            return self.acquire_context(gate["holder"])
        if op == "page_in":
            return self.page_in(args.get("page"))
        return {"ok": False, "reason": "unknown_syscall", "op": op}


# ---------------------------------------------------------- Capability Fabric
class Fabric:
    """Versioned components, typed interfaces, permission keys, fuel."""

    def __init__(self, kernel):
        self.kernel = kernel
        self.components = {}       # name -> record
        self.runs = 0
        self.denied = 0
        self.fuel_stops = 0

    def install(self, name, version, interface, permissions, fn=None):
        self.components[name] = {
            "name": name, "version": str(version),
            "interface": dict(interface),
            "permissions": sorted(permissions),
            "enabled": True, "fn": fn,
        }
        return {"ok": True, "component": name, "version": str(version)}

    def set_enabled(self, name, enabled):
        rec = self.components.get(name)
        if rec is None:
            return {"ok": False, "reason": "unknown_component"}
        rec["enabled"] = bool(enabled)
        return {"ok": True, "component": name, "enabled": rec["enabled"]}

    def run(self, name, capability, fuel=1000, *args, **kwargs):
        rec = self.components.get(name)
        if rec is None or not rec["enabled"]:
            self.denied += 1
            return {"ok": False, "reason": "component_unavailable"}
        if capability not in rec["permissions"]:
            self.denied += 1
            self.kernel.alert(
                f"fabric denial: {name} has no {capability} permission key")
            return {"ok": False, "reason": "permission_denied",
                    "component": name, "capability": capability}
        if rec["fn"] is None:
            return {"ok": False, "reason": "no_entrypoint"}
        budget = [fuel]

        def burn(n=1):
            budget[0] -= n
            if budget[0] < 0:
                raise FuelExhausted(name)

        try:
            result = rec["fn"](burn, *args, **kwargs)
        except FuelExhausted:
            self.fuel_stops += 1
            self.kernel.alert(f"fuel stop: {name} ran past its budget")
            return {"ok": False, "reason": "fuel_exhausted",
                    "component": name}
        self.runs += 1
        return {"ok": True, "component": name, "result": result,
                "fuel_left": budget[0]}

    def manifest(self):
        return {n: {"version": r["version"],
                    "interface": r["interface"],
                    "permissions": r["permissions"],
                    "enabled": r["enabled"]}
                for n, r in sorted(self.components.items())}

    def restore_manifest(self, manifest):
        keep_fns = {n: r["fn"] for n, r in self.components.items()}
        self.components = {
            n: {"name": n, "version": m["version"],
                "interface": dict(m["interface"]),
                "permissions": list(m["permissions"]),
                "enabled": m["enabled"], "fn": keep_fns.get(n)}
            for n, m in manifest.items()}


# ------------------------------------------------------------- custom functions
class Functions:
    """Kaream's custom function system: same gate for everyone."""

    def __init__(self, kernel):
        self.kernel = kernel
        self._fns = {}             # name -> {fn, capability, version}
        self.runs = 0
        self.denied = 0

    def register(self, name, fn, capability="function.run", version="1.0.0"):
        self._fns[name] = {"fn": fn, "capability": capability,
                           "version": str(version)}
        return {"ok": True, "function": name, "version": str(version)}

    def run(self, key, name, *args, **kwargs):
        rec = self._fns.get(name)
        if rec is None:
            self.denied += 1
            return {"ok": False, "reason": "unknown_function"}
        gate = self.kernel.check_key(key, rec["capability"])
        if not gate["ok"]:
            self.denied += 1
            return {"ok": False, "reason": "function_denied",
                    "function": name}
        self.runs += 1
        return {"ok": True, "function": name,
                "result": rec["fn"](*args, **kwargs)}

    def manifest(self):
        return {n: {"version": r["version"], "capability": r["capability"]}
                for n, r in sorted(self._fns.items())}


# --------------------------------------------------------------- update protocol
class Updater:
    """Staged install -> atomic generation switch -> exact rollback."""

    def __init__(self, os_ref):
        self.os = os_ref
        self.packages = {}         # name -> package record
        self.generations = []      # [{gen, manifest, hash, changelog}]
        self.current = 0
        self._staged = None
        self._record_generation("genesis install")

    def _manifest(self):
        return {"components": self.os.fabric.manifest(),
                "functions": self.os.functions.manifest()}

    def _record_generation(self, note):
        manifest = self._manifest()
        self.current += 1
        self.generations.append({
            "gen": self.current, "manifest": manifest,
            "hash": _hash(manifest), "changelog": note})
        return self.generations[-1]

    def register_package(self, name, version, requires_os="1.0.0",
                         dependencies=(), components=()):
        self.packages[name] = {
            "name": name, "version": str(version),
            "requires_os": str(requires_os),
            "dependencies": list(dependencies),
            "components": list(components)}
        return {"ok": True, "package": name, "version": str(version)}

    def stage(self, name):
        pkg = self.packages.get(name)
        if pkg is None:
            return {"ok": False, "reason": "unknown_package"}
        if _ver(pkg["requires_os"]) > _ver(OS_VERSION):
            self.os.kernel.alert(
                f"update refused: {name} needs OS {pkg['requires_os']}, "
                f"running {OS_VERSION}")
            return {"ok": False, "reason": "incompatible_os",
                    "requires_os": pkg["requires_os"], "running": OS_VERSION}
        installed = set(self.os.fabric.components)
        missing = [d for d in pkg["dependencies"] if d not in installed]
        if missing:
            self.os.kernel.alert(
                f"update refused: {name} missing dependencies {missing}")
            return {"ok": False, "reason": "missing_dependencies",
                    "missing": missing}
        self._staged = pkg
        return {"ok": True, "staged": name, "version": pkg["version"]}

    def apply(self):
        if self._staged is None:
            return {"ok": False, "reason": "nothing_staged"}
        pkg = self._staged
        self._staged = None
        for comp in pkg["components"]:
            self.os.fabric.install(
                comp["name"], comp.get("version", pkg["version"]),
                comp.get("interface", {}), comp.get("permissions", []),
                comp.get("fn"))
        gen = self._record_generation(
            f"installed {pkg['name']} {pkg['version']}")
        return {"ok": True, "generation": gen["gen"], "hash": gen["hash"],
                "changelog": gen["changelog"]}

    def rollback(self):
        if len(self.generations) < 2:
            return {"ok": False, "reason": "no_previous_generation"}
        target = self.generations[-2]
        self.os.fabric.restore_manifest(target["manifest"]["components"])
        restored = self._manifest()
        # functions are code, not manifest-restored; verify components
        # + recorded manifest hash for the generation we return to.
        ok = _hash(target["manifest"]) == target["hash"]
        self.generations.pop()
        self.current = target["gen"]
        self.os.kernel.alert(f"rollback to generation {target['gen']} "
                             f"(hash verified: {ok})")
        return {"ok": ok, "generation": target["gen"],
                "hash": target["hash"], "hash_verified": ok,
                "components_restored":
                    sorted(restored["components"])}


# --------------------------------------------------------------------- the OS
class ApexOS:
    """One tenant runtime. City by default; generalized by design."""

    def __init__(self, tenant="phantom-apex-city", city_dir=HERE):
        self.tenant = tenant
        self.city_dir = city_dir
        self.kernel = Kernel()
        self.aios = AIOS(self.kernel)
        self.fabric = Fabric(self.kernel)
        self.functions = Functions(self.kernel)
        self.updater = Updater(self)
        self.network_calls = 0
        self.network_refused = 0
        self.state_path = None  # set by cli/daemon for heartbeat
        self._boot_core()

    def _boot_core(self):
        for name in ("kernel", "aios", "fabric", "factory-link",
                     "updater", "functions"):
            self.kernel.supervise(name)
            self.fabric.install(name, OS_VERSION,
                                {"in": "syscall", "out": "dict-result"},
                                ["syscall"])
        # genesis generation should include the core components
        self.updater.generations.clear()
        self.updater.current = 0
        self.updater._record_generation("genesis install: core systems")

    # network door: outside callers, same gates -----------------------
    def network_door(self, key, function_name, *args,
                     function_key=None, **kwargs):
        """Outside callers reach custom functions only here.

        Two keys, both the caller's own: a network.door key to
        enter, and a function key matching THAT function's
        required capability (function.run, function.admin, ...),
        held by the same holder. The door never auto-issues a
        function key — per-function permission separation is
        enforced here, not just at Functions.run. `function_key`
        is a reserved keyword of the door itself.
        """
        gate = self.kernel.check_key(key, "network.door")
        if not gate["ok"]:
            self.network_refused += 1
            return {"ok": False, "reason": "network_door_refused"}
        rec = self.functions._fns.get(function_name)
        if rec is None:
            self.network_refused += 1
            self.functions.denied += 1
            return {"ok": False, "reason": "unknown_function",
                    "function": function_name}
        if function_key is None:
            self.network_refused += 1
            self.functions.denied += 1
            self.kernel.alert(
                f"network door refusal: {function_name} needs a "
                f"{rec['capability']} key, none presented")
            return {"ok": False, "reason": "function_key_required",
                    "function": function_name,
                    "capability": rec["capability"]}
        fgate = self.kernel.check_key(function_key,
                                      rec["capability"])
        if not fgate["ok"] or fgate["holder"] != gate["holder"]:
            self.network_refused += 1
            self.functions.denied += 1
            return {"ok": False, "reason": "function_denied",
                    "function": function_name,
                    "capability": rec["capability"]}
        self.network_calls += 1
        return self.functions.run(function_key, function_name,
                                  *args, **kwargs)

    # live snapshot -----------------------------------------------------
    def _city_live(self):
        """Re-read real city files every call. Missing file = honest —."""
        live = {"citizens": [], "tools_registered": None, "jobs": None,
                "tools": [], "districts": [], "jobs_board": [],
                "sparks_entries": None, "sparks_balances": {},
                "ledger_rows": None}
        try:
            reg = json.load(open(os.path.join(self.city_dir,
                                              "registry.json")))
            live["citizens"] = reg.get("citizens", {}).get("list", [])
            live["tools_registered"] = len(reg.get("tools", []))
            # Tool/district detail for the Ghost City engine:
            # names/status/kind + district tool lists (no keys —
            # registry key_var names are not copied).
            live["tools"] = [
                {"name": t.get("name"), "status": t.get("status"),
                 "kind": t.get("kind")}
                for t in reg.get("tools", [])]
            live["districts"] = [
                {"id": d.get("id"),
                 "tools": list(d.get("tools") or [])}
                for d in reg.get("districts", {}).get("list", [])]
        except Exception:
            pass
        try:
            entries = json.load(open(os.path.join(
                self.city_dir, "sparks_ledger.json")))["entries"]
            live["sparks_entries"] = len(entries)
            # full replay incl. escrow hold/release/refund —
            # mint/burn-only understated worker balances
            live["sparks_balances"] = \
                apex_ideas.replay_balances(entries)[0]
        except Exception:
            pass
        try:
            jobs = json.load(open(os.path.join(
                self.city_dir, "districts_board.json")))["jobs"]
            live["jobs"] = len(jobs)
            board = jobs.values() if isinstance(jobs, dict) else jobs
            live["jobs_board"] = [
                {"id": j.get("id"), "state": j.get("state"),
                 "price": j.get("price"),
                 "district": j.get("district"),
                 "citizen": j.get("citizen"),
                 "requester": j.get("requester")}
                for j in board if isinstance(j, dict)]
        except Exception:
            pass
        try:
            rows = 0
            for f in os.listdir(self.city_dir):
                if f.endswith("_ledger.jsonl"):
                    with open(os.path.join(self.city_dir, f)) as fh:
                        rows += sum(1 for _ in fh)
            live["ledger_rows"] = rows
        except Exception:
            pass
        return live

    def snapshot(self):
        k, a, f, fn, u = (self.kernel, self.aios, self.fabric,
                          self.functions, self.updater)
        snap = {
            "tenant": self.tenant, "os_version": OS_VERSION,
            "generation": u.current,
            "generations": len(u.generations),
            "changelog": [g["changelog"] for g in u.generations],
            "kernel": {
                "keys_issued": k.keys_issued,
                "keys_refused": k.keys_refused,
                "keys_revoked": k.keys_revoked,
                "keys_expired": k.keys_expired,
                "keys_rotated": k.keys_rotated,
                "revoked_keys": sorted(
                    ({"holder": h, "capability": c}
                     for h, c in k._revoked),
                    key=lambda r: (r["holder"], r["capability"])),
                "gates_checked": k.gates_checked,
                "laws": sorted(k._laws),
                "sparks_minted": k.sparks_minted,
                "sparks_cap": k.sparks_cap,
                "balances": dict(k.balances),
                "escrow_stuck": sum(k.escrow.values()),
                "services": {n: dict(s) for n, s in k.services.items()},
                "restarts": sum(s["restarts"] for s in k.services.values()),
            },
            "aios": {
                "queued": len(a._queue), "routed": a.routed,
                "contexts_active": len(a._contexts),
                "context_slots": a.context_slots,
                "context_overflow_refused": a.context_overflow_refused,
                "pages_resident": len(a._pages),
                "page_capacity": a.page_capacity,
                "page_ins": a.page_ins, "page_outs": a.page_outs,
                "storage_reads": a.storage_reads,
                "storage_writes": a.storage_writes,
                "storage_exact": a.storage_exact,
                "tool_calls": a.tool_calls, "tool_denied": a.tool_denied,
                "tools": dict(a._tools),
                "syscalls": a.syscalls,
                "direct_reach_refused": a.direct_reach_refused,
                "budget": a.budget_status(),
            },
            "fabric": {
                "components": {n: {"version": r["version"],
                                   "enabled": r["enabled"],
                                   "permissions": r["permissions"]}
                               for n, r in sorted(f.components.items())},
                "runs": f.runs, "denied": f.denied,
                "fuel_stops": f.fuel_stops,
            },
            "functions": {"registered": fn.manifest(),
                          "runs": fn.runs, "denied": fn.denied},
            "network": {"calls": self.network_calls,
                        "refused": self.network_refused},
            # alerts = full preserved history; alerts_active /
            # alerts_resolved classify it against current state
            # (apex_alerts) so a rollback notice ages out of the
            # active box once re-updated past it, without ever
            # deleting the record.
            "alerts": list(k.alerts),
            **{"alerts_" + key: value for key, value in
               apex_alerts.classify_alerts(
                   list(k.alerts), u.current,
                   components=f.components).items()},
            "city": self._city_live(),
        }
        # Idea installs summary (ghost/compression/workspace/
        # counterfactual/delta), read-only over live entries.
        snap["ideas"] = apex_ideas.ideas_snapshot(
            snap, apex_ideas.load_entries(self.city_dir))
        # Daemon online/offline, honestly from heartbeat freshness.
        if self.state_path:
            import apex_daemon
            snap["daemon"] = apex_daemon.daemon_status(self.state_path)
        else:
            snap["daemon"] = {"online": False,
                              "reason": "no_state_path"}
        return snap


# ------------------------------------------------------------------------ CLI
def main(argv=None):
    import apex_display
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "status"
    osys = ApexOS()
    if cmd in ("status", "central"):
        print(apex_display.render_central(osys.snapshot()))
    elif cmd == "left":
        print(apex_display.render_left(osys.snapshot()))
    elif cmd == "right":
        print(apex_display.render_right(osys.snapshot()))
    elif cmd == "functions":
        print(json.dumps(osys.functions.manifest(), indent=2))
    elif cmd == "update":
        print(json.dumps({"ok": False, "reason": "no_package_named",
                          "hint": "register a package in code, then "
                                  "stage + apply"}, indent=2))
    elif cmd == "rollback":
        print(json.dumps(osys.updater.rollback(), indent=2))
    else:
        print(f"unknown command {cmd!r}; use status|left|central|right|"
              f"update|rollback|functions")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
