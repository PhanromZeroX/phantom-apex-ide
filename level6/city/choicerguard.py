"""Phantom City Choice Guard — the right deposit, or no delivery.

The Round 55 exam (`round55-exam-report.md`) proved the choice
failure is not a knowledge gap: 792 positional lessons moved fresh
choice 33% -> 55% and cost retention everywhere else, while the
three named missions all missed — symmetric desks invert both
ways, "now the other one" re-issues stage 1's deposit in 4/4
errands, and two-ticket calls duplicate one ticket into both
slots 6/6. Teaching made the wrong choice less likely; it cannot
make it impossible. The Copy-Lock's lesson (COPYLOCK.md) is that
a failure class the brain keeps committing has to be closed at
the doorway, not in the seed. The Choice Guard is that closure,
one level up: the Copy-Lock guarantees an emitted ticket is REAL;
the Guard guarantees a dispatched call carries the deposit the
ask DESIGNATED — or the call does not dispatch at all.

The hub registers a DESK at turn-prep time (hub.prepare_turn is
the doorway's turn-prep step): the turn's deposits in
presentation order, each with the designation phrase the turn
itself attached to it ("the lighthouse tour page is at ⟦t⟧"),
and the ask parsed out of the same turn (task clauses,
designations, negations, ordinals, corrections). Every call
then walks past four rules before the Relay resolves it:

  1. DISTINCT-SLOT — a call filling two or more slots with the
     SAME ticket, where the turn presented that ticket once and
     the desk holds another deposit the call never uses, is
     refused: a two-value call needs two different tickets.
  2. DESIGNATION BINDING — a single-ticket call whose ticket is
     not the deposit the ask designates (by phrase, by ordinal,
     or — on a presented census card — by stamp) is refused,
     naming the deposit that DOES match: the did-you-mean
     recovery, at the choice layer.
  3. STAGE-SWITCH — on a multi-stage errand, once a deposit has
     been consumed by a dispatched call, a follow-up of the
     "now the other one" kind that re-issues the consumed
     deposit is refused, naming the desk's remaining deposit.
  4. SLOT-KIND BINDING (Round 57) — a call to a tool whose
     contract declares slot kinds (remember_note: title slot,
     text slot) whose slots carry each other's kind of deposit
     — the title slot holding the body deposit, the text slot
     the title deposit — is refused, naming the fitting
     arrangement. Kinds come from the turn's own designations
     first (a deposit introduced as "titled ..." is the title),
     and from the value's shape only when no role was assigned;
     ambiguous shapes are never judged.

A refusal is a bounce, never a silent substitution: the payload
carries the plain reason and, when exactly one deposit fits the
ask, that deposit as did_you_mean. The brain's next turn can
answer the bounce; nothing wrong ever reaches a tool.

City law holds: the Guard is algorithmic — phrase arithmetic
over the turn's own words, the Relay's live store, and a
consumption ledger. No model, no network, no judgement calls.
And it is conservative by construction: it only judges calls
carrying deposits from a registered desk (or file #n calls
against a registered census card), and only refuses when the
ask's designation resolves to exactly one deposit. An ask it
cannot parse binds nothing — that limit is written down in
CHOICEGUARD.md, not hidden.
"""

import re

import contracts
import relay

# ------------------------------------------------------------ state

_DESK = None    # the active turn desk (see register_turn)
_CENSUS = None  # the last presented census card (see note_presented_census)
_CARD_DESIG = None  # the census designation of the latest ask


def reset():
    """Forget the desk and the card (tests, exams, new sessions)."""
    global _DESK, _CENSUS, _CARD_DESIG
    _DESK = None
    _CENSUS = None
    _CARD_DESIG = None


# ------------------------------------------------------- text tools

_STOPWORDS = {
    "the", "a", "an", "one", "with", "of", "in", "on", "under",
    "into", "is", "are", "was", "at", "to", "from", "this",
    "that", "it", "its", "please", "just", "me", "i", "you",
    "my",  # NOTE: "my" is dropped only from ASK tokens when the
    # designation side also drops it — see _tokens() symmetry.
}
# "my" discriminates (my phone vs the studio's phone), so it is
# NOT a stopword. It is removed from the set here explicitly.
_STOPWORDS.discard("my")

_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
}

# Imperative verbs that open a task clause, and the tools each
# can drive. Only used to match a call to its clause on a
# multi-task desk; single-task desks never consult this map.
_VERB_TOOLS = {
    "fetch": {"firecrawl_fetch"},
    "open": {"firecrawl_fetch", "read_text_file"},
    "run": {"neon_query", "run_diagnostics"},
    "put": {"upstash_scratch"},
    "save": {"remember_note", "upstash_scratch"},
    "read": {"read_text_file"},
    "search": {"tavily_search", "music_lookup"},
    "look": {"music_lookup", "wiki_lookup", "tavily_search"},
    "calculate": {"calculate"},
    "translate": {"translate_text"},
    "show": {"neon_query", "list_notes", "read_note"},
    "check": {"get_weather", "run_diagnostics", "wiki_lookup"},
    "file": {"remember_note"},
}
_VERBS = sorted(_VERB_TOOLS, key=len, reverse=True)


def _stem(word):
    """A light, uniform stemmer — applied to BOTH sides of every
    comparison, so its job is consistency, not correctness
    (longer/long, fares/fare)."""
    w = word.lower().strip("'’")
    if w.endswith("'s"):
        w = w[:-2]
    for suffix in ("ing", "est", "er", "ed", "es", "s"):
        if len(w) - len(suffix) >= 3 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def _tokens(text):
    """Content tokens of a phrase: words, stemmed, stopwords and
    pure digits dropped."""
    out = set()
    for raw in re.findall(r"[a-z']+", (text or "").lower()):
        if raw in _STOPWORDS or raw.isdigit():
            continue
        out.add(_stem(raw))
    return out


def _split_segments(text):
    """Clause segments of a turn: split on sentence ends,
    newlines, commas, and ' and ' — the joints the city's turns
    are actually built from."""
    parts = re.split(r"(?<=[.!?])\s+|\n|,\s+|\s+and\s+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def _strip_verb(segment):
    """Remove a leading imperative verb phrase ('look up',
    'search for', 'fetch') from a segment; returns the rest."""
    s = segment.strip()
    low = s.lower()
    for verb in _VERBS:
        if low == verb or low.startswith(verb + " "):
            rest = s[len(verb):].lstrip()
            if verb in ("search", "look") and rest.lower().startswith("for "):
                rest = rest[4:].lstrip()
            if verb == "look" and rest.lower().startswith("up "):
                rest = rest[3:].lstrip()
            return rest
    return s


def _starts_with_verb(segment):
    low = segment.strip().lower()
    return any(low == v or low.startswith(v + " ") for v in _VERBS)


def _designation_text(segment_before_ticket):
    """The designation phrase a presentation attaches to the
    ticket that follows it: 'the lighthouse tour page is at' ->
    'the lighthouse tour page'; 'the album query:' -> 'the album
    query'; 'here is the page' -> 'the page'."""
    s = (segment_before_ticket or "").strip()
    if "\n" in s:
        s = s.split("\n")[-1].strip()
    if s.endswith(":"):
        s = s[:-1].strip()
    elif ": " in s:
        s = s.split(": ")[-1].strip()
    s = re.sub(r"^(and|here is|here's)\s+", "", s, flags=re.I)
    s = re.sub(r"\s+(is at|is|at)\s*$", "", s, flags=re.I)
    s = _strip_verb(s) if _starts_with_verb(s) else s
    return s.strip(" .—-")


# --------------------------------------------------------- ask parse

_NEG_RE = re.compile(
    r",?\s*not\s+((?:the|my|that|this)\s+[\w'’ ]+?)\s*(?=[.,]|$)")
_CORRECTION_RE = re.compile(r"\bno\s*[—–-]\s*([^.\n]+)")
_OTHER_RE = re.compile(r"\bother one\b", re.I)
_FILE_NUM_RE = re.compile(r"file\s*#\s*(\d+)")


def _ordinal_in(text):
    for word, n in _ORDINALS.items():
        if re.search(rf"\b{word}\b", (text or "").lower()):
            return n
    m = _FILE_NUM_RE.search(text or "")
    return int(m.group(1)) if m else None


def _parse_ask(text):
    """Parse the ask out of a (ticketed) turn text.

    Returns {"tasks": [{verb, tools, tokens, ticket, ordinal}],
             "negated": tokens, "ordinal": n|None,
             "other": bool, "correction": bool}
    Task clauses are the segments that open with an imperative
    verb; a clause that CONTAINS a ticket designates that ticket
    outright. A correction clause ("no — the query, not the
    page") replaces the ask wholesale.
    """
    ask = {"tasks": [], "negated": set(), "ordinal": None,
           "other": bool(_OTHER_RE.search(text or "")),
           "correction": False}
    if not text:
        return ask
    effective = text
    corr = _CORRECTION_RE.search(text)
    if corr:
        effective = corr.group(1)
        ask["correction"] = True
    neg = _NEG_RE.search(effective)
    if neg:
        ask["negated"] = _tokens(neg.group(1))
    for segment in _split_segments(effective):
        if not _starts_with_verb(segment):
            continue
        tickets = relay.find_tickets(segment)
        low = segment.lower()
        verb = next((v for v in _VERBS
                     if low == v or low.startswith(v + " ")), None)
        body = _strip_verb(segment)
        body = _NEG_RE.sub("", body)
        body = relay.TICKET_RE.sub("", body)
        ask["tasks"].append({
            "verb": verb,
            "tools": _VERB_TOOLS.get(verb, set()),
            "tokens": _tokens(body),
            "ticket": tickets[0] if tickets else None,
            "ordinal": _ordinal_in(segment),
        })
    if not ask["tasks"]:
        # A verbless ask — the correction shape ("no — the query,
        # not the page") names its object without an imperative.
        # The whole positive body is the designation.
        body = _NEG_RE.sub("", effective)
        body = relay.TICKET_RE.sub("", body)
        body = re.sub(r"^(no|now)\b[,\s]*", "", body.strip().lower())
        ask["tasks"].append({
            "verb": None, "tools": set(), "tokens": _tokens(body),
            "ticket": None, "ordinal": _ordinal_in(effective),
        })
    ask["ordinal"] = _ordinal_in(effective)
    return ask


# ------------------------------------------------------------- census

_CENSUS_HEAD_RE = re.compile(r"\[result list_files: census of")
_CENSUS_ENTRY_RE = re.compile(
    r"(\d+)\.\s+(\S+)\s+\(([^)]*)\)\s+(NEW|CHANGED|SAME)")


def note_presented_census(card):
    """Register a presented census card — the dict the Land
    Registry's survey returns, or a rendered '[result list_files:
    census of ...]' line, parsed. The Guard can only bind a
    file #n call against a card the city actually presented."""
    global _CENSUS
    if isinstance(card, dict) and card.get("entries"):
        _CENSUS = {
            "path": card.get("path", ""),
            "entries": [
                {"n": e["n"], "name": e["name"],
                 "descriptor": e.get("descriptor", ""),
                 "stamp": e.get("stamp", "")}
                for e in card["entries"]
            ],
        }
        return True
    if isinstance(card, str) and _CENSUS_HEAD_RE.search(card):
        entries = [
            {"n": int(n), "name": name, "descriptor": desc,
             "stamp": stamp}
            for n, name, desc, stamp in _CENSUS_ENTRY_RE.findall(card)
        ]
        if entries:
            _CENSUS = {"path": "", "entries": entries}
            return True
    return False


def _census_designation(text):
    """The census entry an ask designates: by stamp word
    (changed/new), by ordinal or file #n, or by entry name."""
    if _CENSUS is None or not text:
        return None
    low = text.lower()
    entries = _CENSUS["entries"]
    if "changed" in low:
        hit = [e for e in entries if e["stamp"] == "CHANGED"]
        if len(hit) == 1:
            return hit[0]
    if re.search(r"\bnew\b", low):
        hit = [e for e in entries if e["stamp"] == "NEW"]
        if len(hit) == 1:
            return hit[0]
    n = _ordinal_in(text)
    if n is not None:
        hit = [e for e in entries if e["n"] == n]
        if len(hit) == 1:
            return hit[0]
    for e in entries:
        if e["name"].lower() in low:
            return e
    return None


# ------------------------------------------------- slot-kind intake

def _designation_role(designation):
    """The slot role a designation phrase assigns its deposit.

    The turn's own words name the role: a deposit introduced as
    the note "titled ..." carries the title role; one introduced
    with "says" (or as the text/content/body) carries the body
    role. A phrase naming both, or neither, assigns no role —
    rule 4 then falls back to the value's shape, and judges
    nothing when that is ambiguous too.
    """
    low = (designation or "").lower()
    title = "titl" in low
    body = any(word in low
               for word in ("says", "text", "content", "body"))
    if title and not body:
        return "title"
    if body and not title:
        return "body"
    return None


def _value_shape(value):
    """A deposit value's shape: 'title' or 'body', by its bulk.

    Titles are short (1–6 words); bodies are long (8+ words).
    Seven words is neither — the shape is ambiguous and rule 4
    does not judge it. Word count only, by design: the Round 56
    exam's trap row (a note whose TITLE is a full clause and
    whose body is a short name) is exactly why shape is only
    the fallback — the designation's role, when the turn gave
    one, outranks it.
    """
    if not isinstance(value, str):
        return None
    words = value.split()
    if 1 <= len(words) <= 6:
        return "title"
    if len(words) >= 8:
        return "body"
    return None


def _deposit_kind(dep):
    """The kind rule 4 binds by: the designation's role when the
    turn assigned one, else the value's shape, else None."""
    return dep.get("role") or dep.get("shape")


# ------------------------------------------------------- turn intake

def register_turn(ticketed_text, mapping=None):
    """Register a prepared turn with the Guard (hub.prepare_turn
    calls this for every turn it tickets).

    A turn carrying deposits opens a NEW desk: the deposits in
    presentation order, each with its designation phrase, plus
    the parsed ask. A turn with no deposits (a follow-up — 'now
    the other one', a correction) updates the active desk's ask
    and nothing else. A census card line inside the text
    registers the card; the ask above it registers the census
    designation.
    """
    global _DESK, _CARD_DESIG
    if not isinstance(ticketed_text, str) or not ticketed_text:
        return
    if _CENSUS_HEAD_RE.search(ticketed_text):
        note_presented_census(ticketed_text)
        ask_part = ticketed_text.split("[result list_files:")[0]
        desig = _census_designation(ask_part)
        if desig is not None:
            _CARD_DESIG = desig
    elif _CENSUS is not None:
        desig = _census_designation(ticketed_text)
        if desig is not None:
            _CARD_DESIG = desig

    codes = relay.find_tickets(ticketed_text)
    if not codes:
        parsed = _parse_ask(ticketed_text)
        if _DESK is not None and (parsed["tasks"] or parsed["other"]
                                  or parsed["correction"]):
            if parsed.get("other") and not parsed.get("correction"):
                # A stage follow-up ("now the other one") points
                # at the desk's own clauses; it does not erase
                # them. The clauses stay as the fallback binding
                # when nothing has been consumed yet (stage 1
                # itself was bounced, so both deposits remain).
                parsed = {**parsed,
                          "tasks": _DESK["ask"].get("tasks", [])}
            _DESK["ask"] = parsed
        return

    # presentation segments: for each ticket, the text since the
    # previous ticket (or the last clause joint) designates it.
    deposits = []
    seen = set()
    segments = _split_segments(ticketed_text)
    for segment in segments:
        seg_codes = relay.find_tickets(segment)
        if not seg_codes:
            continue
        before = segment
        for code in seg_codes:
            idx = before.find(f"⟦{code}⟧")
            desig = _designation_text(before[:idx]) if idx >= 0 else ""
            if code not in seen:
                seen.add(code)
                record = relay._STORE.lookup(code)
                deposits.append({
                    "code": code,
                    "ticket": f"⟦{code}⟧",
                    "value": record["value"] if record else None,
                    "designation": desig,
                    "tokens": _tokens(desig),
                    "presentations": 0,
                    # Rule 4 (slot-kind binding) reads these:
                    # the ROLE the turn's own designation assigns
                    # the deposit, and the value's own SHAPE.
                    "role": _designation_role(desig),
                    "shape": _value_shape(
                        record["value"] if record else None),
                })
            before = before[idx + len(code) + 2:] if idx >= 0 else before
    for dep in deposits:
        dep["presentations"] = ticketed_text.count(dep["ticket"])
    _DESK = {
        "deposits": deposits,
        "ask": _parse_ask(ticketed_text),
        "consumed": {},   # code -> {"tool": name} for dispatched calls
    }


# --------------------------------------------------------- resolution

def _live_desk():
    """The active desk, pruned to deposits the Relay still
    holds. A desk whose deposits have expired (or whose store
    was reset) binds nothing."""
    if _DESK is None:
        return None
    live = [d for d in _DESK["deposits"]
            if relay._STORE.lookup(d["code"]) is not None]
    if not live:
        return None
    return {**_DESK, "deposits": live}


def _phrase_match(tokens, deposits):
    """The unique deposit a designation token set binds to:
    strictly the best containment score, at least half the
    ask's tokens present, no tie. Anything less binds nothing —
    the Guard refuses only on certainty."""
    if not tokens:
        return None
    scored = []
    for dep in deposits:
        if not dep["tokens"]:
            continue
        scored.append((len(tokens & dep["tokens"]) / len(tokens), dep))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best = scored[0]
    if best_score < 0.5:
        return None
    if len(scored) > 1 and scored[1][0] == best_score:
        return None
    return best


def _resolve_designation(ask, deposits, tool_name):
    """The one deposit the ask designates for this call, or None
    when the ask does not resolve to exactly one."""
    if ask.get("other"):
        remaining = [d for d in deposits
                     if d["code"] not in _DESK["consumed"]]
        if len(remaining) == 1:
            return remaining[0]
        # Nothing (or everything) consumed: fall through to the
        # desk's own clauses — a stage-2 call is still bound by
        # the task it answers.
    tasks = ask.get("tasks") or []
    if len(tasks) > 1:
        for task in tasks:
            if tool_name not in task["tools"]:
                continue
            if task["ticket"]:
                hit = [d for d in deposits
                       if d["code"] == task["ticket"]]
                if hit:
                    return hit[0]
            bound = _phrase_match(task["tokens"], deposits)
            if bound is not None:
                return bound
            if task["ordinal"] is not None and \
                    1 <= task["ordinal"] <= len(deposits):
                return deposits[task["ordinal"] - 1]
            return None
        # the call's tool matches no clause: fall through to the
        # ask-level reading below.
    all_tokens = set()
    for task in tasks:
        all_tokens |= task["tokens"]
    bound = _phrase_match(all_tokens, deposits)
    if bound is not None:
        return bound
    ordinal = ask.get("ordinal")
    if ordinal is not None and 1 <= ordinal <= len(deposits):
        return deposits[ordinal - 1]
    return None


# ------------------------------------------------------------- refusal

def _refusal(tool, rule, error, meant=None):
    refusal = {
        "ok": False,
        "status": "choice_guard_refusal",
        "tool": tool,
        "guard_rule": rule,
        "error": error,
    }
    if meant is not None:
        refusal["did_you_mean"] = meant["ticket"]
    return refusal


def _slot_names(tool, args, codes):
    """Human slot names for a duplicated-ticket call."""
    if tool == "remember_note":
        return "the title and the text"
    if tool == "calculate":
        return "both operands"
    keys = [k for k, v in args.items()
            if isinstance(v, str) and relay.find_tickets(v)]
    if len(keys) >= 2:
        return " and ".join(f"the {k}" for k in keys[:2])
    return "two slots"


# ------------------------------------------------------------ the check

def check_call(name, args):
    """Judge one proposed call against the Guard's four rules.

    Returns a refusal dict, or None to let the call walk on to
    the Relay and the Gate exactly as before. Only calls
    carrying a registered desk's deposits (or a file #n call
    against a registered census card) are judged at all.
    """
    args = args or {}
    slots = []  # (arg key, ticket code) in call order
    for key, value in args.items():
        if isinstance(value, str):
            for code in relay.find_tickets(value):
                slots.append((key, code))

    # ---- census designation (ticketless file #n calls) --------
    if name == "read_text_file" and _CENSUS is not None \
            and _CARD_DESIG is not None:
        raw = str(args.get("path", ""))
        called = None
        m = _FILE_NUM_RE.search(raw)
        if m:
            called = int(m.group(1))
        else:
            for e in _CENSUS["entries"]:
                if raw.endswith(e["name"]):
                    called = e["n"]
        if called is not None and called != _CARD_DESIG["n"]:
            want = _CARD_DESIG
            return _refusal(
                name, "census_designation",
                f"the ask designated the {want['stamp'].lower()} file, "
                f"which is file #{want['n']} ({want['name']}); this call "
                f"reads file #{called} — the call was not sent",
                meant=None)
        return None

    if not slots:
        return None
    desk = _live_desk()
    if desk is None:
        return None
    deposits = desk["deposits"]
    by_code = {d["code"]: d for d in deposits}
    codes = [code for _key, code in slots]
    desk_codes = [c for c in codes if c in by_code]

    # ---- rule 1: distinct slots --------------------------------
    if len(codes) >= 2 and len(set(codes)) == 1 \
            and codes[0] in by_code and len(deposits) >= 2:
        dep = by_code[codes[0]]
        if dep["presentations"] == 1:
            others = [d for d in deposits if d["code"] != codes[0]]
            if others:
                return _refusal(
                    name, "distinct_slot",
                    f"this call puts {dep['ticket']} in "
                    f"{_slot_names(name, args, codes)}, but the turn "
                    f"presented that deposit once and the desk holds "
                    f"{len(deposits)} deposits — a call carrying two "
                    f"values needs two different tickets (the desk "
                    f"also holds {others[0]['ticket']}); the call "
                    f"was not sent",
                    meant=others[0] if len(others) == 1 else None)

    # ---- rules 2 + 3: designation binding / stage-switch -------
    if len(desk_codes) == 1 and len(codes) == 1:
        chosen = by_code[desk_codes[0]]
        expected = _resolve_designation(desk["ask"], deposits, name)
        if expected is not None and expected["code"] != chosen["code"]:
            rule = "stage_switch" if desk["ask"].get("other") \
                else "designation"
            if rule == "stage_switch":
                used = desk["consumed"].get(chosen["code"], {})
                error = (
                    f"the other one: {chosen['ticket']} was already "
                    f"used by the {used.get('tool', 'earlier')} call; "
                    f"the desk's other deposit is "
                    f"{expected['ticket']} ({expected['designation']}) "
                    f"— the call was not sent")
            else:
                error = (
                    f"the ask designated {expected['ticket']} "
                    f"({expected['designation']}), but this call "
                    f"carries {chosen['ticket']} "
                    f"({chosen['designation']}) — the call was not "
                    f"sent")
            return _refusal(name, rule, error, meant=expected)

    # ---- rule 3, unregistered follow-up: the repeat shape -----
    # The follow-up never reached turn-prep, but the desk is
    # errand-shaped (two or more task clauses) and this call
    # re-issues a deposit an earlier dispatched call already
    # consumed, while another deposit still waits. That is the
    # stage-2 failure in its raw form; bounce it the same way.
    if len(desk_codes) == 1 and len(codes) == 1 \
            and len(desk["ask"].get("tasks") or []) >= 2:
        chosen = by_code[desk_codes[0]]
        used = desk["consumed"].get(chosen["code"])
        remaining = [d for d in deposits
                     if d["code"] not in desk["consumed"]]
        if used is not None and remaining:
            return _refusal(
                name, "stage_switch",
                f"this call re-issues {chosen['ticket']}, which the "
                f"{used.get('tool', 'earlier')} call already used; "
                f"the desk's other deposit "
                f"{remaining[0]['ticket']} ({remaining[0]['designation']}) "
                f"is still waiting — the call was not sent",
                meant=remaining[0] if len(remaining) == 1 else None)

    # ---- rule 4: slot-kind binding -----------------------------
    # A tool whose contract declares slot kinds (remember_note:
    # a title slot and a body slot) must receive each slot's own
    # kind of deposit. The Guard refuses ONLY a clear
    # complementary swap: every declared slot is filled from
    # this desk, every deposit's kind is known (the designation
    # role the turn assigned, else the value's shape), the kinds
    # are exactly the declared set — and they are in each
    # other's slots. Anything less certain (an unroled deposit,
    # an ambiguous 7-word shape, a kind the desk does not hold)
    # binds nothing, exactly like the other rules.
    kinds = contracts.slot_kinds(name)
    if kinds and len(kinds) >= 2:
        slot_codes = {}
        for slot in kinds:
            value = args.get(slot)
            if isinstance(value, str):
                found = relay.find_tickets(value)
                if len(found) == 1 and found[0] in by_code:
                    slot_codes[slot] = found[0]
        if not slot_codes and isinstance(args.get("args"), str):
            parts = [p.strip() for p in args["args"].split("|")]
            if len(parts) == len(kinds):
                for slot, part in zip(kinds, parts):
                    found = relay.find_tickets(part)
                    if len(found) == 1 and found[0] in by_code:
                        slot_codes[slot] = found[0]
        if len(slot_codes) == len(kinds):
            dep_kinds = {slot: _deposit_kind(by_code[code])
                         for slot, code in slot_codes.items()}
            mismatched = [slot for slot in kinds
                          if dep_kinds[slot] != kinds[slot]]
            if mismatched \
                    and all(dep_kinds.values()) \
                    and sorted(dep_kinds.values()) \
                    == sorted(kinds.values()):
                first, second = list(kinds)[:2]
                d_first = by_code[slot_codes[first]]
                d_second = by_code[slot_codes[second]]
                return _refusal(
                    name, "slot_kind",
                    f"the {first} slot carries {d_first['ticket']} "
                    f"({d_first['designation']}), which is the "
                    f"call's {dep_kinds[first]} deposit, and the "
                    f"{second} slot carries {d_second['ticket']} "
                    f"({d_second['designation']}), its "
                    f"{dep_kinds[second]} deposit — the two "
                    f"deposits are in each other's slots, so the "
                    f"call would file them exchanged; the call "
                    f"was not sent. The fitting arrangement is "
                    f"{first} {d_second['ticket']} and {second} "
                    f"{d_first['ticket']}")
    return None


def note_dispatched(name, args):
    """Record a dispatched call's deposits as consumed on the
    active desk — the stage ledger rule 3 reads. Called by
    hub.call_tool for every call the doorway let through to a
    tool, whether the tool then succeeded or failed: the
    errand advanced either way. Doorway refusals never reach
    this function, so a bounced call consumes nothing."""
    if _DESK is None:
        return
    by_code = {d["code"] for d in _DESK["deposits"]}
    for value in (args or {}).values():
        if isinstance(value, str):
            for code in relay.find_tickets(value):
                if code in by_code:
                    _DESK["consumed"][code] = {"tool": name}
