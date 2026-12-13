"""Phantom City Guild Cookbook — Phantom never writes SQL again.

The R52 exam's plainest garble was a query: SELECT 1 came back
SELECT 2. The Guild Cookbook (Installment 4, system #10) removes
the opportunity: Phantom names a versioned recipe and fills its
named slots; the hub cooks. Free-form SQL from the citizen is
refused at the doorway — the kitchen (workshops.neon_query) still
exists, but it takes its orders from the Cookbook, not from the
brain.

  * Recipe Vault — Neon tables recipes(name, version, sql_template,
    slots_json, status, superseded_by, status_before, author) and
    recipe_runs(recipe, version, ok, error, at). Templates are
    byte-exact and hub-held; slot values bind as query parameters
    in declared order (the runner's params channel), so a value is
    never spliced into SQL text by anyone's hand.
  * Slot Clerk — declared slots are validated by type (text / int /
    date) before anything runs; a missing, extra, or ill-typed
    slot refuses the call with the problem named.
  * Quarantine — a new recipe starts as draft, and a draft may not
    run a write operation (anything whose first keyword is not
    SELECT) until it is trusted.
  * Promotion Ladder — every cook is logged. Three logged
    successes promote draft -> trusted. A failure demotes a
    trusted recipe back to draft; if the failing version superseded
    an older one, the ladder rolls back instead: the old version
    becomes current again with its former status restored.

The call form, in the canonical args string:

    RECIPE: <name>
    RECIPE: <name> SLOTS: <slot>=<value>; <slot>=<value>

Slot values may ride Pigeonhole Relay tickets — the hub's relay
pass resolves them before the Cookbook ever sees the call, so the
Copy-Lock's guarantee covers recipe slots too.

Routing law (hub): the Cookbook binds only when the kitchen is lit
(PHANTOM_NEON_CONN present in the runtime). With no connection
string, neon_query keeps its honest registered_not_wired answer
for every call, exactly as before the Cookbook existed.
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import workshops  # noqa: E402  the kitchen: workshops.neon_query runs the SQL

TOOL = "neon_query"
PROMOTE_AFTER = 3  # logged successes that promote draft -> trusted

_CREATE_RECIPES = (
    "CREATE TABLE IF NOT EXISTS recipes ("
    "name text NOT NULL, version integer NOT NULL, "
    "sql_template text NOT NULL, slots_json jsonb NOT NULL DEFAULT '[]'::jsonb, "
    "status text NOT NULL DEFAULT 'draft', superseded_by integer, "
    "status_before text, author text, "
    "created_at timestamptz NOT NULL DEFAULT now(), "
    "PRIMARY KEY (name, version))"
)
_CREATE_RUNS = (
    "CREATE TABLE IF NOT EXISTS recipe_runs ("
    "id bigserial PRIMARY KEY, recipe text NOT NULL, "
    "version integer NOT NULL, ok boolean NOT NULL, error text, "
    "run_token text, at timestamptz NOT NULL DEFAULT now())"
)
# The run_token column and its unique index are the ladder's
# idempotency key (see _log_run); the ALTER form adds them to a
# vault created before they existed.
_RUN_TOKEN_COLUMN = (
    "ALTER TABLE recipe_runs ADD COLUMN IF NOT EXISTS run_token text"
)
_RUN_TOKEN_INDEX = (
    "CREATE UNIQUE INDEX IF NOT EXISTS recipe_runs_token_idx "
    "ON recipe_runs (run_token) WHERE run_token IS NOT NULL"
)

_CALL_RE = re.compile(
    r"^RECIPE:\s*([A-Za-z0-9][A-Za-z0-9_-]*)\s*(?:SLOTS:\s*(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_SLOT_TYPES = ("text", "int", "date")


# ------------------------------------------------------------------ wiring

def is_wired(entry):
    """True when the kitchen is lit: the runtime carries the conn var."""
    var = entry.get("conn_var") or entry.get("key_var")
    return bool(var and os.environ.get(var))


# The Neon HTTP endpoint occasionally drops a connection outright
# (RemoteDisconnected, no response — measured live during the
# Installment 4 proof, roughly one call in five). A dropped call is
# a transport event, not an answer: idempotent vault traffic (DDL,
# reads, status writes) retries a bounded number of times. A
# recipe's own execution retries only when the recipe is a SELECT
# (a read cannot double-apply); a write execution that drops is
# reported honestly instead. The run-log insert carries a
# run_token so a lost response can be verified against the book
# instead of double-logging (see _log_run), and authoring verifies
# a lost INSERT the same way (see author_recipe).
_TRANSPORT_MARKS = (
    "RemoteDisconnected", "Connection reset", "Connection aborted",
    "BrokenPipe", "EOF occurred", "timed out", "Timeout",
    "http 500", "http 502", "http 503", "http 504",
)
_ATTEMPTS = 3
_BACKOFF = (0.4, 1.2)


def _transport_failure(payload):
    if payload.get("ok"):
        return False
    error = str(payload.get("error") or "")
    return any(mark in error for mark in _TRANSPORT_MARKS)


def _sql(entry, query, params=None, retry=True):
    """One trip to the kitchen. Returns workshops.run's payload."""
    attempts = _ATTEMPTS if retry else 1
    out = {}
    for attempt in range(attempts):
        out = workshops.run(TOOL, {"query": query, "params": params or []}, entry)
        if out.get("ok") or not _transport_failure(out):
            return out
        if attempt < len(_BACKOFF):
            time.sleep(_BACKOFF[attempt])
    return out


def _rows(payload):
    return payload.get("result", {}).get("rows", []) if payload.get("ok") else []


def ensure_vault(entry):
    """Create the Cookbook's tables if they are not there yet."""
    for ddl in (_CREATE_RECIPES, _CREATE_RUNS,
                _RUN_TOKEN_COLUMN, _RUN_TOKEN_INDEX):
        out = _sql(entry, ddl)
        if not out.get("ok"):
            return out
    return {"ok": True}


# ------------------------------------------------------------------- vault

def current_recipe(entry, name):
    """The live version of a recipe (highest non-superseded), or None."""
    out = _sql(
        entry,
        "SELECT name, version, sql_template, slots_json, status, author "
        "FROM recipes WHERE name = $1 AND status <> 'superseded' "
        "ORDER BY version DESC LIMIT 1",
        [name],
    )
    rows = _rows(out)
    if not rows:
        return None
    rec = dict(rows[0])
    slots = rec.get("slots_json") or []
    if isinstance(slots, str):
        slots = json.loads(slots)
    rec["slots"] = slots
    return rec


def list_recipes(entry):
    """Every live recipe: [{name, version, status}], name order."""
    out = _sql(
        entry,
        "SELECT name, version, status FROM recipes "
        "WHERE status <> 'superseded' ORDER BY name, version",
    )
    return _rows(out)


def author_recipe(entry, name, sql_template, slots=None, author=""):
    """File a new version of a recipe, as draft. The previous live
    version (if any) is superseded — kept, never deleted, with its
    status remembered for a possible rollback."""
    name = str(name or "").strip().lower()
    if not _NAME_RE.match(name):
        return {"ok": False, "error": f"recipe name '{name}' is not a "
                "cookbook name (lowercase letters, digits, - and _)"}
    slots = slots or []
    for slot in slots:
        if slot.get("type") not in _SLOT_TYPES or not slot.get("name"):
            return {"ok": False, "error": f"bad slot declaration: {slot}"}
    ready = ensure_vault(entry)
    if not ready.get("ok"):
        return ready
    # Filing is a small loop, not a single shot: if an INSERT's
    # response is lost in transport after the row landed, the retry
    # meets a duplicate-key error — the honest recovery is to
    # re-read the book and file the NEXT version, not to report a
    # failure for a recipe that is in fact filed.
    for _attempt in range(3):
        old = current_recipe(entry, name)
        out = _sql(entry, "SELECT COALESCE(MAX(version), 0) AS v FROM recipes "
                          "WHERE name = $1", [name])
        rows = _rows(out)
        version = int(rows[0]["v"]) + 1 if rows else 1
        if old is not None:
            _sql(entry,
                 "UPDATE recipes SET status = 'superseded', superseded_by = $3, "
                 "status_before = status WHERE name = $1 AND version = $2",
                 [name, old["version"], version])
        out = _sql(
            entry,
            "INSERT INTO recipes (name, version, sql_template, slots_json, "
            "status, author) VALUES ($1, $2, $3, $4, 'draft', $5)",
            [name, version, sql_template, json.dumps(slots), author],
        )
        if out.get("ok"):
            return {
                "ok": True,
                "recipe": name,
                "version": version,
                "status": "draft",
                "supersedes": old["version"] if old else None,
                "receipt": f"RECIPE {name} v{version} FILED AS DRAFT",
            }
        error = str(out.get("error") or "")
        if "duplicate key" not in error and "already exists" not in error:
            break
    # The book is the ground truth: if a lost response hid a landed
    # INSERT, the recipe IS filed — confirm it by re-reading rather
    # than reporting a failure for a filing that exists.
    rec = current_recipe(entry, name)
    if rec is not None and rec["sql_template"] == sql_template:
        return {
            "ok": True,
            "recipe": name,
            "version": rec["version"],
            "status": rec["status"],
            "receipt": f"RECIPE {name} v{rec['version']} FILED AS DRAFT",
            "note": "filing confirmed by re-reading the book after a "
                    "lost response",
        }
    return out


# -------------------------------------------------------------- slot clerk

def _coerce(slot, value):
    """Validate one slot value against its declared type."""
    kind = slot["type"]
    if kind == "int":
        try:
            return int(str(value).strip()), None
        except (TypeError, ValueError):
            return None, f"slot '{slot['name']}' must be a whole number, got '{value}'"
    if kind == "date":
        try:
            datetime.strptime(str(value).strip(), "%Y-%m-%d")
            return str(value).strip(), None
        except (TypeError, ValueError):
            return None, f"slot '{slot['name']}' must be a date (YYYY-MM-DD), got '{value}'"
    return str(value), None


def _validate_slots(rec, given):
    declared = {s["name"]: s for s in rec.get("slots", [])}
    problems = []
    for name in declared:
        if name not in given:
            problems.append(f"missing slot '{name}'")
    for name in given:
        if name not in declared:
            problems.append(f"recipe '{rec['name']}' has no slot '{name}'")
    if problems:
        return None, problems
    params = []
    for slot in rec.get("slots", []):
        value, problem = _coerce(slot, given[slot["name"]])
        if problem:
            problems.append(problem)
        else:
            params.append(value)
    return (params, []) if not problems else (None, problems)


def _first_keyword(sql):
    match = re.match(r"[\s(]*([A-Za-z]+)", sql or "")
    return match.group(1).upper() if match else ""


# ------------------------------------------------------------------ ladder

def _log_run(entry, name, version, ok, error=None):
    """Log one cook on the ladder, exactly once.

    Each log line carries a run_token minted here; if the INSERT's
    response is lost in transport, the retry asks the book whether
    the token already landed instead of writing a second line —
    a doubled success could promote a recipe a cook early.
    """
    token = uuid.uuid4().hex
    insert = ("INSERT INTO recipe_runs (recipe, version, ok, error, run_token) "
              "VALUES ($1, $2, $3, $4, $5)")
    params = [name, version, bool(ok), error, token]
    out = _sql(entry, insert, params, retry=False)
    if out.get("ok"):
        return out
    check = _sql(entry, "SELECT COUNT(*) AS n FROM recipe_runs "
                        "WHERE run_token = $1", [token])
    rows = _rows(check)
    if rows and int(rows[0]["n"]) >= 1:
        return {"ok": True}
    if "duplicate key" in str(out.get("error") or ""):
        return {"ok": True}
    return _sql(entry, insert, params)


def _successes(entry, name, version):
    out = _sql(entry,
               "SELECT COUNT(*) AS n FROM recipe_runs "
               "WHERE recipe = $1 AND version = $2 AND ok = true",
               [name, version])
    rows = _rows(out)
    return int(rows[0]["n"]) if rows else 0


def _set_status(entry, name, version, status):
    return _sql(entry, "UPDATE recipes SET status = $3 "
                       "WHERE name = $1 AND version = $2",
                [name, version, status])


def _ladder(entry, rec, ok):
    """Apply the promotion ladder after a logged cook. Returns a
    note describing what moved, or None when nothing did."""
    name, version = rec["name"], rec["version"]
    if ok:
        if rec["status"] == "draft" and _successes(entry, name, version) >= PROMOTE_AFTER:
            _set_status(entry, name, version, "trusted")
            return (f"promoted to trusted ({PROMOTE_AFTER} logged successes)")
        return None
    # A failure. Rollback first: an older version this one superseded
    # becomes current again, with its remembered status restored.
    out = _sql(entry, "SELECT version FROM recipes "
                      "WHERE name = $1 AND superseded_by = $2",
               [name, version])
    rows = _rows(out)
    if rows:
        prior = int(rows[0]["version"])
        _sql(entry,
             "UPDATE recipes SET status = 'superseded', superseded_by = $3, "
             "status_before = status WHERE name = $1 AND version = $2",
             [name, version, prior])
        _sql(entry,
             "UPDATE recipes SET status = COALESCE(status_before, 'draft'), "
             "superseded_by = NULL, status_before = NULL "
             "WHERE name = $1 AND version = $2",
             [name, prior])
        return f"rolled back to version {prior} after the failure"
    if rec["status"] == "trusted":
        _set_status(entry, name, version, "draft")
        return "demoted to draft after the failure"
    return None


# -------------------------------------------------------------------- cook

def _refusal(error, **extra):
    return {"ok": False, "status": "cookbook_refusal", "tool": TOOL,
            "error": error, **extra}


def cook(entry, name, given_slots):
    """Cook one recipe: validate, execute, log, climb the ladder."""
    ready = ensure_vault(entry)
    if not ready.get("ok"):
        return {"ok": False, "tool": TOOL,
                "error": ready.get("error", "the Cookbook vault is unreachable")}
    rec = current_recipe(entry, name)
    if rec is None:
        return _refusal(
            f"no recipe named '{name}' in the Guild Cookbook",
            recipes_available=[r["name"] for r in list_recipes(entry)],
        )
    params, problems = _validate_slots(rec, given_slots or {})
    if problems:
        return _refusal(
            f"recipe '{name}' cannot cook: " + "; ".join(problems),
            recipe=name, version=rec["version"],
        )
    if _first_keyword(rec["sql_template"]) != "SELECT" and rec["status"] != "trusted":
        return _refusal(
            f"recipe '{name}' is {rec['status']}: write operations stay "
            "quarantined until the recipe is trusted",
            recipe=name, version=rec["version"], status=rec["status"],
        )
    out = _sql(entry, rec["sql_template"], params,
               retry=_first_keyword(rec["sql_template"]) == "SELECT")
    logged = _log_run(entry, name, rec["version"], bool(out.get("ok")),
                      None if out.get("ok") else str(out.get("error"))[:500])
    note = _ladder(entry, rec, bool(out.get("ok"))) if logged.get("ok") else None
    fresh = current_recipe(entry, name)
    status_now = fresh["status"] if fresh else rec["status"]
    version_now = fresh["version"] if fresh else rec["version"]
    if not out.get("ok"):
        return {"ok": False, "tool": TOOL, "recipe": name,
                "version": rec["version"], "status": status_now,
                "ladder": note, "error": out.get("error")}
    return {
        "ok": True,
        "tool": TOOL,
        "result": {
            "recipe": name,
            "version": version_now,
            "status": status_now,
            "ladder": note,
            "rows": out.get("result", {}).get("rows", []),
            "row_count": out.get("result", {}).get("row_count", 0),
        },
    }


# ------------------------------------------------------------------- route

def parse_call(query):
    """Parse the canonical call form.

    Returns ("recipe", name, slots) for a RECIPE call, or
    ("raw", None, None) for anything else — free-form SQL included.
    """
    match = _CALL_RE.match(str(query or "").strip())
    if not match:
        return "raw", None, None
    name = match.group(1).lower()
    slots = {}
    raw_slots = (match.group(2) or "").strip()
    if raw_slots:
        for pair in raw_slots.split(";"):
            pair = pair.strip()
            if not pair:
                continue
            if "=" not in pair:
                return "raw", None, None
            key, value = pair.split("=", 1)
            slots[key.strip()] = value.strip()
    return "recipe", name, slots


def route(name, args, entry):
    """The hub's neon_query doorway, once the kitchen is lit."""
    kind, recipe_name, slots = parse_call(args.get("query"))
    if kind == "raw":
        extra = {}
        try:
            extra["recipes_available"] = [r["name"] for r in list_recipes(entry)]
        except Exception:
            pass
        return _refusal(
            "the Guild Cookbook serves recipes, not raw SQL: name a "
            "recipe (RECIPE: <name> SLOTS: <slot>=<value>) and the hub "
            "cooks it; raw SQL does not run",
            **extra,
        )
    return cook(entry, recipe_name, slots)


if __name__ == "__main__":
    print(parse_call("RECIPE: daily-summary SLOTS: day=2026-12-04"))
    print(parse_call("select 1"))
