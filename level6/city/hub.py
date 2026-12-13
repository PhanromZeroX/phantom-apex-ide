"""Phantom City hub — the one doorway every tool call walks through.

Flow for every call:
  1. Registry check: unregistered tools are denied by default.
  2. Data Gate check: the call is inspected by the real Level 5 Data Gate
     (level5/data_gate.py). BLOCK or QUARANTINE means the call does not run.
  3. Glove Fitting: the call's shape is validated against its written
     contract (contracts.py). A violation is an honest refusal.
  4. Treasury: metered workshops (tavily_search, firecrawl_fetch) are
     checked against the month's call ledger (treasury.py) and blocked
     when the allowance is exhausted; successful metered calls are
     recorded. Skipped in stage mode — rehearsal spends nothing real.
  5. Dispatch: built-in tools run locally; API tools run through the
     workshops (workshops.py) when their runtime key variable is present,
     and honestly report registered_not_wired until it is. In stage
     mode (set_stage_mode), API calls go to the Rehearsal Stage
     (rehearsal.py) instead — fixture replays, never live workshops.

City law: only Phantom talks to Kaream. Amigos will reach tools through
this same hub, under their own names, when Phase 2 opens.

The Gearbox (2026-12-05, Kaream's transmission idea;
GEARBOX.md): a torque multiplier beside the Dynamo. A job
is weighed from observable features; the ratio of the
Dynamo's forecast power to that weight selects a gear —
OVERDRIVE (today's fast path), CRUISE (the standard
stack), LOW (the job runs staged: one ticketed pull at a
time through this same doorway, coupled by gearbox.py).
Two additive hooks live here: a doorway bounce on a
LOW-geared desk carries a downshift offer (the refusal
itself is untouched), and dispatch_job executes a
LOW-geared job's calls through the Gearbox's staged
runner (stop-on-bounce; lighter jobs execute exactly as
before). Gears never remove a check.

Two more doorway fittings (Installment 1, 2026-12-04): string args
pass the Pigeonhole Relay (relay.py) before the Gate — known tickets
are resolved to their byte-exact strings, invented tickets are
refused — and every call is timed into the Dynamo's power log
(metering.py, Phase 0: observation only, never a gate).

Installment 2 (2026-12-04): get_date's questions are answered by
the Almanac Office (almanac.py) and calculate runs in the Counting
House (counting.py) — step plans, conversions, and a two-path
cross-check behind the same two tool names. Four keyless workshops
(get_weather, define_word, wiki_lookup, music_lookup) join the
registry as API tools and walk this same doorway.

Installment 3 (2026-12-04): the Relay mints word tickets
(⟦word-word⟧) alongside the 4-character codes — both shapes are
recognised at the doorway below — and a successful call whose
result leaves a question open (an ambiguity, a set of candidate
pages) carries the result-voice's canonical render as
"result_turn" (resultvoice.py), the bracketed turn the brain
sees before it replies. All other results flow unchanged.

Copy-Lock (2026-12-04): two doorway reinforcements against the
brain's string substitution (see copylock.py). prepare_turn()
deposits a raw user turn's string-like values with the Relay
before the brain ever sees the turn, and the unknown-ticket
refusal now names the one outstanding deposit a wrong ticket
could have meant (did_you_mean) when exactly one candidate of
that kind is live — a wrong emission fails loudly, never
silently.

Installment 4 (2026-12-04): the memory & trust surface. list_files
answers with the Land Registry's dated census card (landregistry.py)
and read_text_file resolves `file #n` references against the
latest survey; remember_note files through the Notary's Desk
(notary.py), so every hub-filed note carries its receipt and its
place in the chain of currency; read_note returns the note
through the Verification Window (window.py) — status, answer
stamp, claim re-check; list_notes returns the Card Catalogue
(catalogue.py) — subject rows, and with a topic, one of its three
computed verdicts; run_diagnostics runs the Night Inspector's
Round (inspector.py) — fingerprinted issues and a verdict that
only a complete round can clear; and neon_query, when the kitchen
is lit, is served by the Guild Cookbook (cookbook.py): Phantom
names a recipe, the hub cooks, raw SQL is refused.

Installment 5 (2026-12-05): the Seven Districts + Dynamo Boost
(Flagship 1 W1-W2, Flagship 3's dispatcher). dispatch_job()
below runs a whole JOB through the city: the Districts router
(districts.py) resolves it to a district and prices it by the
owner's formula; the scheduler (scheduler.py) assigns it when
no citizen is named; the Dynamo (dynamo.py) grants power under
the Two-Key Rule — a reservation on a rated source plus the
Sparks key (sparks.py: escrow held, or an owner job's price
authorized); the job's calls then walk this same doorway one by
one; verification settles both keys — Sparks from delivered
work (mint on an owner job, escrow release on a funded one,
refund on failure), GU from the grant's estimate until
executors report measured consumption. Districts route and
price work; they never bypass the doorway.

Ticket-Everything (2026-12-05, Kaream's ruling after the
Round 59 exam): the loading rule is finished — no value
rides in raw words. prepare_turn's deposit passes are joined
by ticketeverything's (bare codes, bare filenames); cards
and ambiguous results deposit their quotable values at
presentation time and the deposit line rides the result as
"deposits"; check_reply redeems a prose reply's ticket spans
to their byte-exact deposits before the Foreman judges it,
and an invented span bounces instead of shipping. Nothing
about the doorway's order or any existing check changes —
see TICKETEVERYTHING.md.

Choice Guard (2026-12-05, on Kaream's directive after the
Round 55 exam): prepare_turn also registers the turn's desk
with the Choice Guard (choicerguard.py) — the deposits in
presentation order, their designation phrases, the parsed
ask — and _dispatch consults the Guard before the Relay
resolves anything: a call that duplicates one ticket into
two slots, carries a deposit the ask did not designate, or
re-issues a consumed deposit on a follow-up is refused with
the reason (and the designated deposit, when exactly one
fits) instead of shipping the wrong value to a tool.

The Foreman (2026-12-05, same directive, second system):
foreman.py walks the same doorway with four more checks —
the Manifest Check reads outgoing prose (check_reply below)
against the card the hub last presented; the Right-Truck
Check refuses a structural-kind deposit (URL / path /
coordinates) carried into a tool whose contract does not
consume that kind; the Unclear-Order Rule bounces a guessed
pick on an ambiguous desk into a clarification naming the
real candidates; and the Second-Chance Desk records every
bounce (the Guard's and the Foreman's alike), re-presents
the narrowed desk as the next turn's prepared context
(prepare_turn appends it), and escalates a twice-bounced
ask to a plain refusal. Every bounce and recovery is
written to the Foreman's ledger for the lesson builders.
"""

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
MODEL_ROOT = HERE.parents[1]
LEVEL5 = MODEL_ROOT / "level5"
SANDBOX = MODEL_ROOT / "sandbox"
sys.path.insert(0, str(LEVEL5))

import data_gate  # noqa: E402  the real Gate (level5/data_gate.py)
import memory_tools  # noqa: E402  the real memory system (level5/memory_tools.py)

sys.path.insert(0, str(HERE))
import almanac  # noqa: E402  the Almanac Office (city/almanac.py)
import catalogue  # noqa: E402  the Card Catalogue (city/catalogue.py)
import census  # noqa: E402  the city census (city/census.py)
import choicerguard  # noqa: E402  the Choice Guard (city/choicerguard.py)
import contracts  # noqa: E402  the Glove Fitting (city/contracts.py)
import cookbook  # noqa: E402  the Guild Cookbook (city/cookbook.py)
import copylock_prose  # noqa: E402  Copy-Lock, prose span (city/copylock_prose.py)
import counting  # noqa: E402  the Counting House (city/counting.py)
import districts  # noqa: E402  the Seven Districts (city/districts.py)
import dynamo  # noqa: E402  the Dynamo dispatcher (city/dynamo.py)
import foreman  # noqa: E402  the Foreman (city/foreman.py)
import formguard  # noqa: E402  the Form Guard (city/formguard.py)
import gearbox  # noqa: E402  the Gearbox (city/gearbox.py)
import imagescale  # noqa: E402  the Image Scaler (city/imagescale.py)
import inspector  # noqa: E402  the Night Inspector's Round (city/inspector.py)
import landregistry  # noqa: E402  the Land Registry (city/landregistry.py)
import notary  # noqa: E402  the Notary's Desk (city/notary.py)
import rehearsal  # noqa: E402  the Rehearsal Stage (city/rehearsal.py)
import relay  # noqa: E402  the Pigeonhole Relay (city/relay.py)
import resultvoice  # noqa: E402  the result-voice (city/resultvoice.py)
import scheduler  # noqa: E402  the citizen scheduler (city/scheduler.py)
import sparks  # noqa: E402  the Sparks ledger (city/sparks.py)
import ticketeverything  # noqa: E402  Ticket-Everything (city/ticketeverything.py)
import treasury  # noqa: E402  the treasury ledger (city/treasury.py)
import window  # noqa: E402  the Verification Window (city/window.py)
import workshops  # noqa: E402  the Wave 1 API workshops (city/workshops.py)

REGISTRY = json.loads((HERE / "registry.json").read_text())
TOOLS = {t["name"]: t for t in REGISTRY["tools"]}

# ---------------------------------------------------------------- built-ins

def _sandbox_path(rel):
    p = (SANDBOX / rel).resolve()
    if not str(p).startswith(str(SANDBOX.resolve())):
        raise ValueError("outside the sandbox")
    return p


# Phantom's home clock: Mississippi time (America/Chicago), 12-hour AM/PM.
# A call may name another IANA timezone (or a known alias) and the clock
# answers for that place instead — same trick Toko's clock uses.
HOME_TZ = "America/Chicago"
_TZ_ALIASES = {
    "mississippi": HOME_TZ,
    "central": HOME_TZ,
    "chicago": HOME_TZ,
    "eastern": "America/New_York",
    "new york": "America/New_York",
    "mountain": "America/Denver",
    "pacific": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles",
    "london": "Europe/London",
    "tokyo": "Asia/Tokyo",
    "utc": "UTC",
}


def _zone(args):
    raw = str(args.get("tz") or args.get("place") or "").strip().lower()
    if not raw:
        return ZoneInfo(HOME_TZ)
    try:
        return ZoneInfo(_TZ_ALIASES.get(raw, raw))
    except Exception:
        return ZoneInfo(HOME_TZ)


def _run_builtin(name, args):
    if name == "get_time":
        return datetime.now(_zone(args)).strftime("%I:%M:%S %p")
    if name == "get_date":
        today = datetime.now(_zone(args)).date()
        if args.get("op"):
            return almanac.answer(args, today)
        return today.strftime("%Y-%m-%d")
    if name == "calculate":
        if isinstance(args.get("steps"), list):
            return counting.evaluate_expression(
                "; ".join(str(s) for s in args["steps"])
            )
        return counting.evaluate_expression(str(args.get("expression", "")))
    if name == "list_files":
        rel = str(args.get("path", ""))
        card = landregistry.survey(rel, _sandbox_path(rel))
        try:
            # The Choice Guard keeps the presented card: a later
            # "read the changed file" call is bound against it.
            choicerguard.note_presented_census(card)
            # The Foreman keeps it too: outgoing prose is read
            # against the card the hub actually presented.
            foreman.note_presented_card("census", card)
        except Exception:
            pass
        return card
    if name == "read_text_file":
        raw = str(args.get("path", ""))
        number = landregistry.parse_reference(raw)
        if number is not None:
            resolved = landregistry.resolve_reference(number)
            if resolved is None:
                raise ValueError(
                    f"no file #{number} in the latest Land Registry survey"
                )
            raw = resolved
        return _sandbox_path(raw).read_text()
    if name == "remember_note":
        receipt = notary.file_note(
            args["title"],
            args["text"],
            subject=args.get("subject"),
            source=str(args.get("source") or ""),
        )
        if not receipt.get("ok"):
            raise ValueError(receipt.get("error", "the note was not filed"))
        return receipt
    if name == "read_note":
        card = window.read(args["title"],
                           important=bool(args.get("important")))
        try:
            # The Foreman keeps the presented Window card (and,
            # for a superseded note, the chain to its current
            # replacement, resolved through the Notary's books).
            foreman.note_presented_card("window", card)
        except Exception:
            pass
        return card
    if name == "list_notes":
        card = catalogue.build(topic=args.get("topic") or args.get("query"))
        try:
            foreman.note_presented_card("catalogue", card)
        except Exception:
            pass
        return card
    if name == "run_diagnostics":
        card = inspector.run_round(args)
        try:
            foreman.note_presented_card("inspector", card)
        except Exception:
            pass
        return card
    if name == "scale_image":
        return imagescale.scale_image(args, _sandbox_path)
    raise KeyError(name)


# ------------------------------------------------------------- stage mode

# The Rehearsal Stage switch. OFF by default: API calls run the real
# workshops. ON: API calls are dispatched to rehearsal.stage_dispatch
# (fixture replays of real captured response shapes) and the treasury
# is neither checked nor charged — rehearsal spends nothing real.
STAGE_MODE = False


def set_stage_mode(on):
    """Turn the Rehearsal Stage on or off; returns the new state."""
    global STAGE_MODE
    STAGE_MODE = bool(on)
    return STAGE_MODE


# ------------------------------------------------------- contract arg form

def _args_string(name, args):
    """Render a call's dict args in the canonical ARGS-string form.

    contracts.validate_call checks the shape Phantom is taught
    (TOOL: <name> ARGS: <args string>); this renders that string from
    the hub's dict args, per tool. An explicit args["args"] string,
    when a caller supplies one, wins verbatim.
    """
    if args.get("args") is not None:
        return str(args["args"])
    g = lambda k: str(args.get(k) or "")  # noqa: E731
    if name == "get_time":
        return g("place") or g("tz")
    if name == "get_date":
        return almanac.args_string(args)
    if name == "calculate":
        if isinstance(args.get("steps"), list):
            return "; ".join(str(s) for s in args["steps"])
        return g("expression")
    if name == "get_weather":
        return g("place") or (f"{g('lat')}, {g('lon')}" if (g("lat") or g("lon")) else "")
    if name == "define_word":
        return g("word")
    if name == "wiki_lookup":
        return g("query") or g("title")
    if name == "music_lookup":
        return f"{g('kind')}: {g('query')}" if g("kind") else g("query")
    if name in ("list_files", "read_text_file"):
        return g("path")
    if name == "remember_note":
        return f"{g('title')} | {g('text')}".strip(" |") if (g("title") or g("text")) else ""
    if name == "read_note":
        return g("title")
    if name == "list_notes":
        return g("topic") or g("query")
    if name == "run_diagnostics":
        return g("scope")
    if name == "scale_image":
        target = g("target")
        if not target and args.get("scale") is not None:
            target = f"{args['scale']:g}x" if isinstance(args.get("scale"), (int, float)) else str(args["scale"])
        if not target and (g("width") or g("height")):
            target = f"{g('width')}x{g('height')}"
        return f"{g('path')} | {target}".strip(" |") if (g("path") or target) else ""
    if name in ("tavily_search", "neon_query"):
        return g("query")
    if name == "upstash_scratch":
        base = f"{g('op')} {g('key')}".strip()
        return f"{base} | {g('value')}" if g("value") else base
    if name == "firecrawl_fetch":
        return g("url")
    if name == "translate_text":
        return f"{g('text')} | {g('source') or 'auto'} | {g('target') or 'en'}" if g("text") else ""
    return ""


# ------------------------------------------------------- pigeonhole relay

_EMPTY_SPAN_RE = re.compile(r"⟦\s*⟧")


def _mangled_span(args):
    """The first mangled ticket span in a call's string args.

    Round 57 fix 2: an empty span (⟦⟧, ⟦ ⟧) or a broken one (a
    stray ⟧ with no ⟦ before it, an unclosed ⟦) names no
    deposit — the Relay's ticket patterns require content, so
    the old doorway could not even see it, and a Round 56 retry
    carrying `set phone | ⟧` dispatched and stored scratchpad
    junk. A mangled span is refused at the doorway, before any
    checker or tool runs: nothing is dispatched, nothing is
    stored, nothing is consumed. (At decode time the Copy-Lock
    already makes such a span unemittable — inside ⟦...⟧ only a
    real deposit's continuation is a legal token — so this is
    the same law stated at the doorway for calls that arrive by
    any other road.)
    """
    for value in (args or {}).values():
        if not isinstance(value, str):
            continue
        if _EMPTY_SPAN_RE.search(value):
            return "⟦⟧"
        if value.count("⟦") != value.count("⟧"):
            return "⟧" if value.count("⟧") > value.count("⟦") \
                else "⟦"
    return None


def _relay_prepare(name, args):
    """The Pigeonhole Relay pass over a call's string args.

    Returns (args_to_use, refusal). Known tickets (⟦XXXX⟧ codes or
    ⟦word-word⟧ word tickets) in any string value are resolved to
    the byte-exact strings they carry,
    on a copy of the args — the hub then runs the real string
    through the Gate and the contracts, exactly as if Phantom had
    carried it himself. An invented ticket (one the Relay never
    issued) refuses the call honestly: resolving a guess would put
    words in the caller's mouth.
    """
    has_ticket = any(
        isinstance(value, str) and relay.find_tickets(value)
        for value in args.values()
    )
    if not has_ticket:
        return args, None
    unknown = []
    for value in args.values():
        if isinstance(value, str):
            for code in relay.unknown_tickets(value):
                if code not in unknown:
                    unknown.append(code)
    if unknown:
        refusal = {
            "ok": False,
            "status": "unknown_ticket",
            "tool": name,
            "tickets": unknown,
            "error": (
                "unknown ticket(s) "
                + ", ".join(f"⟦{code}⟧" for code in unknown)
                + ": the Relay holds no such deposit, so the call "
                "does not run"
            ),
        }
        meant = _relay_could_have_meant(unknown)
        if meant is not None:
            refusal["did_you_mean"] = meant
        return args, refusal
    resolved = {
        key: relay.resolve_text(value) if isinstance(value, str) else value
        for key, value in args.items()
    }
    return resolved, None


def _relay_could_have_meant(unknown):
    """The one outstanding deposit an unknown ticket could have meant.

    When every refused ticket is of one kind (word pair or
    4-character code) and the Relay holds exactly ONE live deposit
    of that kind, name it: a wrong ticket then fails loudly with
    the right one attached, instead of as a bare refusal. Any
    other shape — mixed kinds, or zero or several live candidates
    — names nothing; a guess dressed as a hint would be worse
    than no hint at all.
    """
    kinds = {relay.is_word_ticket(code) for code in unknown}
    if len(kinds) != 1:
        return None
    want_word = kinds.pop()
    live = [
        ticket for ticket in relay.active_tickets()
        if relay.is_word_ticket(ticket[1:-1]) == want_word
    ]
    return live[0] if len(live) == 1 else None


# ------------------------------------------------------ turn preparation

# The classes relay.deposit_text does not cover on its own. The
# Relay's dangerous set (URLs, SQL, 5+ digit runs, long ID tokens)
# is the canonical one; a raw user turn also carries string-like
# values the brain should never have to copy — an email address,
# a file path, a quoted name or title. prepare_turn deposits
# those too, so the turn the brain sees carries tickets only.
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PATH_RE = re.compile(r"(?<![\w@./-])(?:[\w.-]+/)+[\w.-]*\.[\w]+")
_QUOTED_RE = re.compile(r'"([^"\n]{2,})"|\'([^\'\n]{2,})\'')

# Operand normalization (Round 57 fix 1). A numeral means the
# same thing quoted or bare — 28 and "28" are one operand — but
# the two deposit passes used to store them in different shapes:
# the Relay's digit pass deposits a 5+ digit numeral BARE, while
# the quoted-span pass deposited a quoted short numeral WITH its
# quotes as the value. A calculate call then resolved to
# `613905 + "28"` and the calculator contract refused correct
# tickets (the hub's own fault in the Round 56 exam: 4 calc
# probes). The canonical shape is the BARE numeral: a quoted
# numeral is deposited under its bare digits (quotes are part of
# the replaced span, never part of the value), and quotes left
# wrapping a numeral ticket by the digit pass are stripped, so
# the turn the brain sees — and every value the Relay resolves —
# carries numerals in exactly one shape. Quoted numerals inside
# a larger deposited span (a SQL string, a URL) are untouched:
# deposit_text has already taken those spans whole, byte-exact,
# before this pass runs.
_QUOTED_NUMERAL_RE = re.compile(
    r'"(\d[\d,]*(?:\.\d+)?)"|\'(\d[\d,]*(?:\.\d+)?)\'')
_BARE_NUMERAL_RE = re.compile(r"^\d[\d,]*(?:\.\d+)?$")
_QUOTE_WRAPPED_TICKET_RE = re.compile(
    r"[\"'](⟦(?:[A-HJKMNP-Z2-9]{4}|[a-z]+-[a-z]+)⟧)[\"']")


def _deposit_quoted_numerals(text, mapping):
    """Deposit every standalone quoted numeral under its bare
    value, replacing the whole quoted span (quotes included)."""
    spans = []
    for match in _QUOTED_NUMERAL_RE.finditer(text):
        value = match.group(1) if match.group(1) is not None \
            else match.group(2)
        spans.append((match.start(), match.end(), value))
    for start, end, value in reversed(spans):
        ticket = relay.deposit_value(value)
        mapping[ticket[1:-1]] = value
        text = text[:start] + ticket + text[end:]
    return text


def _unwrap_numeral_tickets(text):
    """Strip quotes that directly wrap a numeral-valued ticket.

    The digit pass deposits a quoted big numeral's digits and
    leaves the quotes standing around the ticket (`"⟦t⟧"`); the
    brain may then carry the quotes into its call and the
    resolved operand arrives quoted — the mixed shape fix 1
    exists to end. A ticket whose value is not a bare numeral
    keeps its quotes exactly as they were.
    """
    def swap(match):
        record = relay._STORE.lookup(match.group(1)[1:-1])
        if record is not None and _BARE_NUMERAL_RE.match(
                str(record["value"])):
            return match.group(1)
        return match.group(0)

    return _QUOTE_WRAPPED_TICKET_RE.sub(swap, text)


def _deposit_spans(text, pattern, mapping):
    """Deposit every match of pattern (skipping spans that already
    carry a ticket), replacing right to left; records the mapping."""
    spans = []
    for match in pattern.finditer(text):
        value = match.group(0)
        if value and "⟦" not in value:
            spans.append((match.start(), match.end(), value))
    for start, end, value in reversed(spans):
        ticket = relay.deposit_value(value)
        mapping[ticket[1:-1]] = value
        text = text[:start] + ticket + text[end:]
    return text


def prepare_turn(text):
    """Deposit a raw user turn's string-like values with the Relay.

    Returns (ticketed_text, {ticket_code: original}) — the shape
    relay.deposit_text returns. This is the doorway's turn-prep
    step: it runs BEFORE the turn is formatted for the brain, so
    the brain only ever carries tickets for the strings it would
    otherwise garble (the Copy-Lock, copylock.py, then guarantees
    at decode time that any ticket it emits is one of these real
    deposits).

    The deposit lives here, not in the Data Gate: the Gate's own
    law is that it never modifies an item — it inspects calls and
    returns a verdict. Preparing the brain's input is the hub's
    job, and the Relay pass over tool calls above is its sibling.
    Text with nothing string-like in it comes back unchanged.
    """
    if not isinstance(text, str) or not text:
        return text, {}
    text, mapping = relay.deposit_text(text)
    text = _deposit_quoted_numerals(text, mapping)
    for pattern in (_QUOTED_RE, _EMAIL_RE, _PATH_RE):
        text = _deposit_spans(text, pattern, mapping)
    text = _unwrap_numeral_tickets(text)
    # Ticket-Everything (2026-12-05): the two classes the
    # passes above still leaked — bare mixed codes and bare
    # filenames — are deposited too, so no string-like value
    # in an incoming ask reaches the brain raw. The bracketed
    # [result ...] lines are the hub's own voice and are
    # never reached inside (ticketeverything.deposit_turn_values).
    text = ticketeverything.deposit_turn_values(text, mapping)
    try:
        # The Choice Guard registers the turn's desk (deposits,
        # designations, the parsed ask) at the same doorway step,
        # so a later call can be bound against what the turn
        # actually designated. Turn-prep never breaks on the
        # Guard: registration is bookkeeping, not a gate.
        choicerguard.register_turn(text, mapping)
    except Exception:
        pass
    try:
        # The Foreman registers the same turn (presented cards,
        # ambiguity, the pending retry's survival), and a
        # pending second-chance retry contributes its prepared
        # context — the narrowed desk, re-presented with the
        # bounce reason — to the text the brain sees. A fresh
        # desk retires the old retry inside register_turn, so
        # the context appears only on a genuine follow-up.
        foreman.register_turn(text, mapping)
        context = foreman.retry_context()
        if context is not None:
            text = f"{text}\n{context}"
    except Exception:
        pass
    return text, mapping


# ------------------------------------------------------------------- the hub

def _dispatch(name, args, source="phantom"):
    """The doorway itself, in city-law order.

    registry check -> Pigeonhole Relay -> Data Gate -> Glove
    Fitting contract -> treasury (metered tools) -> dispatch.
    """
    entry = TOOLS.get(name)
    if entry is None:
        return {"ok": False, "denied": "unregistered tool", "tool": name}

    # A mangled ticket span (empty, or a bracket with no mate)
    # is refused before any checker runs — it names no deposit,
    # so there is nothing to judge and nothing to dispatch
    # (Round 57 fix 2; see _mangled_span).
    mangled = _mangled_span(args)
    if mangled is not None:
        return {
            "ok": False,
            "status": "empty_ticket_span",
            "tool": name,
            "error": (
                f"the call carries a mangled ticket span "
                f"({mangled}): an empty or broken span names no "
                "deposit, so the call does not run and nothing "
                "is stored"
            ),
        }

    # The Form Guard (formguard.py, FORM_MISMATCH.md): on a
    # citation-expected turn — a designating question about
    # a presented card, with no errand verb — a call is the
    # dodge the Round 63 proof counted, whatever its tool
    # or tickets, so the form is judged before any checker
    # reads the call's contents. The bounce is recorded
    # with the Second-Chance Desk like any other; a retry
    # that repeats the call form is an insistence and
    # walks as a deliberate errand (the guard itself
    # returns None for it).
    try:
        form_refusal = formguard.check_call(name, args)
    except Exception:
        form_refusal = None
    if form_refusal is not None:
        try:
            foreman.note_bounce(form_refusal, name, args)
        except Exception:
            pass
        return form_refusal

    # The Foreman and the Choice Guard walk before the Relay:
    # they judge the call's tickets as emitted (the Relay
    # would resolve them away), against the desk the turn
    # registered. A refusal here means the wrong deposit
    # never reaches a tool — and every refusal is recorded
    # with the Foreman's Second-Chance Desk, so the retry
    # starts from a narrowed desk. Order: the Foreman's
    # second-chance binding first (an escalated ask's
    # terminal refusal pre-empts everything), then the
    # Guard's designation rules, then the Foreman's remaining
    # checks on whatever the Guard let past.
    try:
        early_refusal = foreman.check_call_early(name, args)
    except Exception:
        early_refusal = None
    if early_refusal is not None:
        try:
            foreman.note_bounce(early_refusal, name, args)
        except Exception:
            pass
        # The Gearbox (GEARBOX.md §4): a bounce on a heavy
        # desk carries the offer to re-drive the job staged.
        gearbox.attach_downshift(early_refusal)
        return early_refusal
    try:
        guard_refusal = choicerguard.check_call(name, args)
    except Exception:
        guard_refusal = None
    if guard_refusal is not None:
        try:
            foreman.note_bounce(guard_refusal, name, args)
        except Exception:
            pass
        gearbox.attach_downshift(guard_refusal)
        return guard_refusal
    try:
        foreman_refusal = foreman.check_call(name, args)
    except Exception:
        foreman_refusal = None
    if foreman_refusal is not None:
        try:
            foreman.note_bounce(foreman_refusal, name, args)
        except Exception:
            pass
        gearbox.attach_downshift(foreman_refusal)
        return foreman_refusal

    args, refusal = _relay_prepare(name, args)
    if refusal is not None:
        return refusal

    verdict = data_gate.inspect(
        {
            "source": source,
            "kind": "api" if entry["kind"] == "api" else "file",
            "text": json.dumps({"tool": name, "args": args}, default=str),
        }
    )
    action = verdict.get("verdict") if isinstance(verdict, dict) else str(verdict)
    if action != "PASS":
        return {"ok": False, "gate": action, "verdict": verdict, "tool": name}

    fitted = contracts.validate_call(name, _args_string(name, args))
    if not fitted["ok"]:
        return {
            "ok": False,
            "status": "contract_violation",
            "tool": name,
            "violations": fitted["violations"],
            "error": "contract violation: " + "; ".join(fitted["violations"]),
        }

    if entry["kind"] == "api":
        if STAGE_MODE:
            return rehearsal.stage_dispatch(name, args)
        if treasury.is_metered(name):
            gate_check = treasury.check(name)
            if gate_check["decision"] == "block":
                return {
                    "ok": False,
                    "status": "treasury_block",
                    "tool": name,
                    "treasury": gate_check,
                    "error": (
                        f"treasury: {name} has used {gate_check['count']} of "
                        f"{gate_check['limit']} calls for {gate_check['month']}; "
                        "the month's allowance is exhausted, so the call does "
                        "not fire"
                    ),
                }
        if name == "neon_query" and cookbook.is_wired(entry):
            # The Guild Cookbook serves neon_query once the kitchen
            # is lit: recipes cook, raw SQL is refused. Unwired, the
            # call falls through to the workshop's honest
            # registered_not_wired, exactly as before.
            return cookbook.route(name, args, entry)
        result = workshops.run(name, args, entry)
        if result.get("ok") and treasury.is_metered(name):
            treasury.record(name)
        return result

    if entry["status"] != "live":
        return {
            "ok": False,
            "status": "registered_not_wired",
            "tool": name,
            "note": "Registered in the city registry; wiring is construction step 2.",
        }
    try:
        return {"ok": True, "tool": name, "result": _run_builtin(name, args)}
    except Exception as exc:  # tool ran and failed honestly
        return {"ok": False, "tool": name, "error": f"{type(exc).__name__}: {exc}"}


def result_turn(name, dispatch_result):
    """The result-voice's canonical turn for a finished call, or None.

    The bracketed presentation of an outcome that leaves a question
    open (resultvoice.py; the exact strings live in
    RESULT_VOICE_FORMAT.md). call_tool attaches it to the result as
    "result_turn"; it is exposed here so a caller holding a dispatch
    result can render the same turn itself.
    """
    return resultvoice.turn_for(name, dispatch_result)


def check_reply(text):
    """The Foreman's manifest pass over an outgoing PROSE reply.

    The doorway for words that are not calls: the reply is read
    against the card the hub last presented (and the loop trip)
    before it ships. Returns the Foreman's refusal dict when
    the reply is bounced — with the presented card re-shown in
    "presented_card" — and {"ok": True} when it may ship. A
    bounce is recorded with the Second-Chance Desk, like any
    other. Call-shaped text is not judged here; calls walk
    call_tool.

    Ticket-Everything (2026-12-05): a reply carrying ticket
    spans is REDEEMED first — every span swapped for its
    byte-exact deposit — and the manifest check judges the
    redeemed text; a shippable reply then returns
    {"ok": True, "text": <the redeemed text>, "redeemed": True},
    and the redeemed text is what the user receives. A span
    the Relay does not hold can never redeem: it bounces as
    an unredeemed ticket instead of shipping. A reply with no
    spans walks exactly the path above, unchanged.

    Copy-Lock, prose span (2026-12-05, COPYLOCK_PROSE.md):
    a reply whose spans all redeem is then checked for
    citability — a span naming a real deposit this turn
    does not offer (the presented cards' deposits, the
    desk's deposits, an open ambiguity's candidates) bounces
    as prose_ticket_not_citable, and the unredeemed and
    completeness refusals carry the turn's citable list, so
    every prose retry names exactly the deposits the retry
    may cite.

    Form Guard (2026-12-06, FORM_MISMATCH.md): on a
    citation-expected turn (a designating question about a
    presented card, no errand verb), the reply's FORM is
    judged too — a call-shaped text at this gate, or
    span-free prose that passed the manifest pass, bounces
    as form_mismatch instead of shipping. Off such a turn
    the guard never engages, and every path above is
    untouched.
    """
    if isinstance(text, str) and text.strip().startswith("TOOL:"):
        # A call that reached the prose gate unparsed —
        # on a citation-expected turn it is the dodge in
        # its rawest shape (the proof's census_gone seam),
        # so the form is judged before redemption can
        # carry it out.
        try:
            form_refusal = formguard.check_call_shaped(text)
        except Exception:
            form_refusal = None
        if form_refusal is not None:
            try:
                foreman.note_bounce(form_refusal)
            except Exception:
                pass
            return form_refusal
    outcome, payload = ticketeverything.redeem_reply(text)
    if outcome == "unknown":
        refusal = {
            "ok": False,
            "status": "foreman_manifest",
            "guard_rule": "unredeemed_ticket",
            "error": (
                "the reply carries ticket(s) "
                + ", ".join(f"⟦{code}⟧" for code in payload)
                + " that the Relay holds no deposit for, so "
                "they cannot be redeemed — the reply does "
                "not ship"
            ),
        }
        # Copy-Lock, prose span (2026-12-05, COPYLOCK_PROSE.md):
        # the refusal also names the presented card and the
        # turn's citable deposits, so the second-chance retry
        # lists exactly the deposits the retry may cite —
        # the R60 retries invented a fresh span every time
        # because nothing named the only citable choices.
        try:
            if foreman._CARDS and foreman._CARDS[-1].get("line"):
                refusal["presented_card"] = \
                    foreman._CARDS[-1]["line"]
            refusal["citable"] = copylock_prose.citable_text()
        except Exception:
            pass
        try:
            foreman.note_bounce(refusal)
        except Exception:
            pass
        return refusal
    if outcome == "redeemed":
        # Copy-Lock, prose span: a span naming a REAL deposit
        # this turn does not offer for citation bounces with
        # the dedicated kind, before the manifest check
        # judges the redeemed text. Redemption was never a
        # pardon; now the citation itself is judged too.
        try:
            refusal = copylock_prose.check_citable(text)
        except Exception:
            refusal = None
        if refusal is not None:
            try:
                foreman.note_bounce(refusal)
            except Exception:
                pass
            return refusal
    judged = payload if outcome == "redeemed" else text
    refusal = foreman.check_reply(judged)
    if refusal is not None:
        # Copy-Lock, prose span: a completeness bounce on a
        # card that carries deposits of its own gets the
        # same citable list, so its retry is told which
        # deposits it may cite. The bounce itself — its
        # status, rule, and error — is untouched.
        if refusal.get("guard_rule") == "manifest_incomplete":
            try:
                card = foreman._CARDS[-1] if foreman._CARDS \
                    else None
                if card is not None and card.get("deposits_line"):
                    refusal["citable"] = \
                        copylock_prose.citable_text()
            except Exception:
                pass
        try:
            foreman.note_bounce(refusal)
        except Exception:
            pass
        return refusal
    # The Form Guard's prose leg: a reply that passed the
    # manifest pass but carries no citation, on a turn
    # whose ask requested one, bounces as form_mismatch.
    # A reply with spans never reaches the guard (it
    # returns None for it), and off a citation-expected
    # turn nothing here engages.
    try:
        form_refusal = formguard.check_prose(text)
    except Exception:
        form_refusal = None
    if form_refusal is not None:
        try:
            foreman.note_bounce(form_refusal)
        except Exception:
            pass
        return form_refusal
    if outcome == "redeemed":
        return {"ok": True, "text": judged, "redeemed": True}
    return {"ok": True}


def call_tool(name, args=None, source="phantom"):
    """Route one tool call through the city's doorway, then run it.

    Wraps _dispatch with the Dynamo's Phase 0 meter: every call is
    timed and written to the power log (metering.log_event). The
    meter only observes — a metering failure never breaks a call.
    A successful call whose result renders a result turn carries
    it as "result_turn"; every other result is returned untouched.
    """
    started = time.monotonic()
    result = _dispatch(name, args or {}, source)
    # The Choice Guard's stage ledger: a call the doorway let
    # through to a tool consumes its deposits on the active
    # desk — whether the tool then succeeded or failed. A
    # doorway refusal (unknown ticket, contract, Guard,
    # treasury, Gate, unwired) consumes nothing: the errand
    # never advanced.
    _blocked = {"unknown_ticket", "contract_violation",
                "choice_guard_refusal", "treasury_block",
                "registered_not_wired", "cookbook_refusal",
                "foreman_refusal", "foreman_clarification",
                "foreman_manifest", "empty_ticket_span"}
    if result.get("status") not in _blocked \
            and "denied" not in result and "gate" not in result:
        try:
            choicerguard.note_dispatched(name, args or {})
        except Exception:
            pass
    if result.get("ok"):
        try:
            # A dispatched call while a second-chance retry was
            # pending closes the bounce out as recovered.
            foreman.note_recovery(name, args or {})
        except Exception:
            pass
    turn = result_turn(name, result)
    if turn is not None:
        result = {**result, "result_turn": turn}
        try:
            # The Foreman keeps every presented card — a
            # result-voice ambiguity line registers its
            # candidates, so a guessed follow-up call is
            # judged against them.
            foreman.note_presented(turn)
            payload = result.get("result")
            if isinstance(payload, dict) and payload.get("candidates"):
                cands = []
                for cand in payload["candidates"]:
                    label = str(cand.get("name") or "")
                    area = cand.get("region") or cand.get("country") \
                        or cand.get("disambiguation")
                    if area:
                        label += f", {area}"
                    cands.append({"label": label,
                                  "value": cand.get("coords")})
                if len(cands) >= 2:
                    foreman.note_ambiguous_result(name, cands)
                    # Ticket-Everything: the candidates' values
                    # were deposited at registration; their
                    # deposit line rides with the result, so
                    # the follow-up can designate by ticket.
                    amb = foreman._AMBIG
                    if amb is not None and amb["kind"] == "result":
                        line = ticketeverything \
                            .candidate_deposits_line(amb["candidates"])
                        if line:
                            result = {**result, "deposits": line}
        except Exception:
            pass
    if result.get("ok"):
        try:
            # Ticket-Everything: a card this call presented
            # (the builtins note it with the Foreman as they
            # serve it) carries a deposit line for the values
            # a reply must quote — attached here, beside the
            # result turn, for the driver to show the brain.
            kind = {"list_files": "census", "read_note": "window",
                    "list_notes": "catalogue"}.get(name)
            if kind is not None and foreman._CARDS \
                    and foreman._CARDS[-1]["kind"] == kind \
                    and foreman._CARDS[-1].get("deposits_line"):
                result = {**result,
                          "deposits": foreman._CARDS[-1]["deposits_line"]}
        except Exception:
            pass
    try:
        import metering  # lazy: the meter never blocks the doorway

        metering.log_event(
            "tool_call",
            tool=name,
            ok=bool(result.get("ok")),
            ms=round((time.monotonic() - started) * 1000, 1),
        )
    except Exception:
        pass
    return result


def _verify_job(job, results):
    """Grade a finished job's calls: verified / partial / failed.

    verify_mode "recompute" (the calculate-with-check class):
    every calculate call is re-executed in the Counting House
    and its answer compared — tool ground truth, the design's
    E1 verification. Any other mode is the hub check: a call
    counts when the doorway returned ok. Verified means every
    call counted; partial means at least one did; failed, none.
    """
    mode = job.get("verify_mode") or "hub_check"
    counted = 0
    for call, result in zip(job.get("calls") or [], results):
        ok = bool(result.get("ok"))
        if ok and mode == "recompute" and call.get("tool") == "calculate":
            args = call.get("args") or {}
            try:
                if isinstance(args.get("steps"), list):
                    expected = counting.evaluate_expression(
                        "; ".join(str(s) for s in args["steps"]))
                else:
                    expected = counting.evaluate_expression(
                        str(args.get("expression", "")))
                ok = str(expected) == str(result.get("result"))
            except Exception:
                ok = False
        counted += 1 if ok else 0
    total = len(results)
    if total and counted == total:
        return "verified"
    if counted:
        return "partial"
    return "failed"


def dispatch_job(job):
    """Run one whole job through the city (Installment 5).

    The Districts flow, end to end:
      1. post: the job board routes it to a district and prices
         it by the owner's formula (districts.post_job) — a
         routing or self-dealing refusal ends the job here;
      2. assign: the scheduler names the worker (the job's own
         citizen when it names one, else the best-Standing
         eligible citizen; owner jobs preempt Phantom only);
      3. grant: the Dynamo's Two-Key Rule — a power reservation
         on a rated source plus the Sparks key (escrow for a
         funded job, price authorization for an owner job). A
         queued_no_power job stops here with its Sparks
         reserved, not spent;
      4. execute: the job's calls walk the doorway (call_tool),
         one by one, under the worker's name;
      5. settle: verification grades the work; Sparks settle
         from the verdict (E1 mint / escrow release / refund),
         the reservation settles its GU, Standing records the
         outcome, and the board files the final state.

    Returns the full receipt. Nothing here bypasses the
    doorway: districts route and price, the hub executes.
    """
    job = dict(job)
    requester = job.get("requester") or "owner"
    job["requester"] = requester
    job.setdefault("funding", "owner" if requester == "owner" else "escrow")

    posted = districts.post_job(job)
    if not posted["ok"]:
        return posted
    entry = posted["job"]
    job_id = entry["id"]
    receipt = {"ok": False, "job_id": job_id, "district": entry["district"],
               "price": entry["price"], "breakdown": entry["breakdown"]}

    # The Gearbox (2026-12-05, GEARBOX.md §6): the posted
    # job is weighed and geared. A LOW-geared job's calls
    # execute staged below (same calls, same order, same
    # doorway — one pull at a time, stop-on-bounce); any
    # lighter job executes exactly as before and its
    # receipt carries no Gearbox block.
    gb_assess = None
    gb_plan = None
    try:
        gb_assess = gearbox.assess_job(entry)
        if gb_assess["gear"] == "LOW":
            gb_plan = gearbox.plan_calls(entry.get("calls") or [])
    except Exception:
        gb_assess = None
        gb_plan = None

    prior_block = scheduler.current("phantom") if requester == "owner" else None
    if job.get("citizen"):
        assigned = scheduler.assign(entry, only=job["citizen"])
    else:
        assigned = scheduler.assign(entry)
    if not assigned["ok"]:
        districts.set_state(job_id, "unassigned", assigned.get("error", ""))
        return {**receipt, "status": "unassigned", "error": assigned.get("error")}
    citizen = assigned["citizen"]
    receipt["citizen"] = citizen
    if (requester == "owner" and citizen == "phantom" and prior_block
            and prior_block["kind"] in scheduler.DEFERRABLE
            and prior_block.get("job_id") != job_id):
        # Owner work preempts Phantom only: his deferrable block
        # was interrupted by this assignment (scheduler.assign
        # replaced it). Amigos' blocks are never interrupted.
        receipt["preempted"] = prior_block

    kind = job.get("kind") or (
        "verify" if entry["class"] in ("exam", "diagnostics")
        else "practice" if entry["class"] == "practice" else "task")
    grant = dynamo.request_grant({
        "id": job_id, "citizen": citizen, "kind": kind,
        "importance": job.get("importance", 0.5),
        "deadline_pressure": job.get("deadline_pressure", 0.0),
        "est_gu": job.get("est_gu", 60), "est_steps": job.get("est_steps"),
        "price": entry["price"],
        "payer": "owner" if job["funding"] == "owner" else requester,
        "district": entry["district"],
        "source": job.get("source"), "owner_flagged": job.get("owner_flagged"),
    })
    receipt["grant"] = grant
    if grant["status"] == "queued_no_power":
        districts.set_state(job_id, "queued_no_power", grant["error"])
        return {**receipt, "status": "queued_no_power", "error": grant["error"]}
    if not grant["ok"]:
        districts.set_state(job_id, "refused", grant.get("error", ""))
        scheduler.complete(job_id)
        return {**receipt, "status": "refused", "error": grant.get("error")}

    districts.set_state(job_id, "dispatched",
                        f"two-key grant {grant['reservation_id']} on "
                        f"{grant['source']} at dial {grant['dial']}")
    # The Gate's rulebook declares two citizen sources: "phantom"
    # for Phantom's own calls and "amigo" for any amigo's — the
    # Gate judges the class of the caller, while the citizen's
    # own name stays on the job, the board, and the ledger.
    gate_source = "phantom" if citizen == "phantom" else "amigo"
    if gb_plan is not None:
        receipt["gearbox"] = {**gb_assess, "staged": True,
                              "pulls": len(gb_plan["pulls"])}
        results = gearbox.execute_calls(
            entry.get("calls") or [],
            lambda call: call_tool(call["tool"],
                                   call.get("args") or {},
                                   source=gate_source))
    else:
        results = [call_tool(call["tool"], call.get("args") or {}, source=gate_source)
                   for call in entry.get("calls") or []]
    receipt["results"] = results
    verdict = _verify_job(entry, results)
    receipt["verdict"] = verdict

    actual_gu = job.get("actual_gu", job.get("est_gu", 60))
    receipt["power_settlement"] = dynamo.settle(
        grant["reservation_id"], actual_gu)
    receipt["gu_note"] = ("settled from the caller's measured consumption"
                           if "actual_gu" in job else
                           "settled at the grant estimate: tool jobs do "
                           "not yet report measured consumption (the "
                           "executor ConsumptionEvent path is later "
                           "Dynamo work)")
    price = entry["price"]
    if job["funding"] == "owner":
        if verdict == "verified" and price:
            receipt["sparks_settlement"] = sparks.mint(
                citizen, price, "E1", job_id, verifier="hub")
        elif verdict == "partial" and price > 1:
            receipt["sparks_settlement"] = sparks.mint(
                citizen, price // 2, "E1", job_id, verifier="hub")
        else:
            receipt["sparks_settlement"] = {"ok": True, "minted": 0,
                                             "note": "no verified work, no mint"}
        sparks.clear_authorization(job_id)
    else:
        if verdict == "verified":
            receipt["sparks_settlement"] = sparks.escrow_release(
                job_id, payee=citizen, fraction=1.0)
        elif verdict == "partial":
            receipt["sparks_settlement"] = sparks.escrow_release(
                job_id, payee=citizen, fraction=0.5)
        else:
            receipt["sparks_settlement"] = sparks.escrow_refund(job_id)
    sparks.record_outcome(citizen, entry["class"], verdict == "verified")
    scheduler.complete(job_id)
    final_state = {"verified": "settled_verified", "partial": "settled_partial",
                   "failed": "failed_refunded"}[verdict]
    districts.set_state(job_id, final_state,
                        f"verdict {verdict}; settled at {price} Sparks")
    try:
        import metering

        metering.log_event("job_dispatch", job_id=job_id, citizen=citizen,
                           district=entry["district"], verdict=verdict,
                           price=price)
    except Exception:
        pass
    return {**receipt, "ok": verdict != "failed", "status": final_state}


def city_snapshot():
    """The census's live snapshot, served by the hub.

    Fresh from the city's files at call time (census.live_snapshot),
    plus the hub's own stage-mode state, which only the hub knows.
    """
    snapshot = census.live_snapshot()
    snapshot["stage_mode"] = STAGE_MODE
    snapshot["served_by"] = "hub"
    return snapshot


if __name__ == "__main__":
    print(call_tool("get_time"))
    print(call_tool("calculate", {"expression": "12 * 8"}))
    print(call_tool("tavily_search", {"query": "test"}))
    print(call_tool("nuke_everything"))
