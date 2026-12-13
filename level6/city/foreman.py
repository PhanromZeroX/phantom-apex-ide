"""Phantom City Foreman — the hub's second checker, above the work.

The Choice Guard (choicerguard.py) closed the choice failures
the doorway can see in a CALL: the wrong deposit no longer
ships. The Round 55 exam left four honest edges the Guard
itself named — prose that recites a memorised card instead of
reading the presented one, a right ticket carried by the wrong
tool, asks too vague to bind anything, and a brain that still
has to answer a bounce well. Kaream's directive (2026-12-05)
was to fix all of them with a system, not more teaching. The
Foreman is that system: four checks, all algorithmic, wired
into the same doorway (hub.py) beside the Guard.

  1. MANIFEST CHECK — the hub remembers every card it presents
     (a census card, a Verification Window read, a Card
     Catalogue verdict, an Inspector round, a result-voice
     ambiguity). An outgoing PROSE reply is read against the
     latest presented card before it ships: a file the card
     does not hold, a stamp the card contradicts, a window
     status or claim the reply garbles or replaces with a
     taught card's, a catalogue or inspector verdict the reply
     reverses — any of these bounces the reply, with the
     presented card re-shown. A repetition trip rides along:
     degenerate self-repetition and leaked turn markers
     ("Phantom:" re-emitted mid-reply — the exact shape that
     produced Round 55's four leak markers) bounce too.

  2. RIGHT-TRUCK CHECK — contracts.json now declares the
     deposit kinds each tool consumes as its subject
     (contracts.subject_kinds). A call carrying a deposit of an
     unambiguous structural kind (URL, path, coordinates) into
     a tool that does not consume that kind is refused, naming
     the one tool that does — but only when exactly one tool
     fits. Anything less certain ships untouched.

  3. UNCLEAR-ORDER RULE — when an ask's designation ties two
     deposits, or a call picks a desk deposit no clause of the
     ask grounds at all, the pick is a guess: it is bounced
     into a clarification that lists the real candidates (the
     Installment 3 ambiguity voice, generalised to every
     desk). The same holds after an ambiguous RESULT (a
     weather or music ambiguity card): a candidate call made
     before any designation turn answers is bounced into the
     clarification; a designation turn that names exactly one
     candidate resolves the desk, and a call for a different
     candidate is then refused with the designated one named.

  4. SECOND-CHANCE DESK — every bounce (the Guard's or the
     Foreman's) is recorded. The next turn's prepared context
     re-presents the desk narrowed to the correct deposit with
     the bounce reason attached, so the retry starts from a
     one-choice desk — and while a retry is pending, a call
     carrying any OTHER deposit from the bounced desk bounces
     again instead of shipping. A second bounce on the same
     ask escalates: the ask is refused outright, with the
     explanation as the only shippable response. Every bounce,
     clarification, recovery, and escalation is written to the
     Foreman's ledger (foreman_ledger.jsonl) — the raw
     material Round 56's lesson builders asked for.

City law holds, as with the Guard: the Foreman is arithmetic
over the turn's own words, the Relay's live store, the
contracts table, and its own ledger. No model, no network, no
judgement calls — and conservative by construction: it judges
only what a presented card, a registered desk, or a declared
contract makes certain. Its limits are written in FOREMAN.md.

Ticket-Everything (2026-12-05) adds three fittings, all
additive: presented cards keep a deposit line for their
quotable values (registered in _register_card, re-shown by
the second-chance desk); an ambiguous result's candidates
carry tickets for their values, the clarification lists
them, and a designation turn may pick a candidate by its
ticket; and the manifest check judges the REDEEMED text the
hub hands it, so a clarification naming candidates by their
redeemed values still counts as naming them. No existing
check changes shape — see TICKETEVERYTHING.md.

The Form Guard (2026-12-06, formguard.py) adds one more
fitting, also additive: register_turn ends by letting it
classify the turn — a designating question about a
deposit-bearing card, with no errand verb, is citation-
expected — and its form_mismatch bounces ride this desk
unchanged (the refusal carries the presented card and
the citable list, so the retry context is the prose
Copy-Lock's frozen one). See FORM_MISMATCH.md.
"""

import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import choicerguard
import contracts
import relay
import ticketeverything

HERE = Path(__file__).resolve().parent
LEDGER_PATH = HERE / "foreman_ledger.jsonl"

# ------------------------------------------------------------ state

_CARDS = []        # presented cards, latest last (see note_presented*)
_AMBIG = None      # an unresolved ambiguity (desk tie / result card)
_PENDING = None     # a pending second-chance retry (see note_bounce)
_ASK_TOKENS = set()  # the ask's own words (ticketless segments)


def reset():
    """Forget cards, ambiguity, and any pending retry."""
    global _CARDS, _AMBIG, _PENDING, _ASK_TOKENS
    _CARDS = []
    _AMBIG = None
    _PENDING = None
    _ASK_TOKENS = set()
    try:
        import formguard  # lazy: the Form Guard's record is
        formguard.reset()  # keyed to these books; it dies
    except Exception:      # with them
        pass


# ------------------------------------------------------------ ledger

def _log(event, **fields):
    """Append one line to the Foreman's ledger. The ledger is
    bookkeeping for the lesson builders; it never blocks a call."""
    try:
        entry = {"at": datetime.now().isoformat(timespec="seconds"),
                 "event": event, **fields}
        with open(LEDGER_PATH, "a") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except Exception:
        pass


def ledger_entries():
    """The ledger's lines, parsed (tests and lesson builders)."""
    try:
        return [json.loads(line)
                for line in Path(LEDGER_PATH).read_text().splitlines()
                if line.strip()]
    except Exception:
        return []


# ------------------------------------------------------- text tools

def _tokens(text):
    return choicerguard._tokens(text)


def _squash(text):
    """Collapse letter runs (CURRRRENT -> curent-ish) for status
    word spotting; applied to both sides of a comparison."""
    return re.sub(r"([a-z])\1{2,}", r"\1", (text or "").lower())


# ------------------------------------------------- presented cards

_CENSUS_HEAD_RE = choicerguard._CENSUS_HEAD_RE
_CENSUS_ENTRY_RE = choicerguard._CENSUS_ENTRY_RE
_GONE_RE = re.compile(r"gone since the last survey: ([^]]+)")
_GONE_ENTRY_RE = re.compile(r"([\w.-]+) \(was #\d+\)")
_WINDOW_LINE_RE = re.compile(
    r"\[result read_note: (.+?) — status: (.+?); stamp: (.+?); "
    r"the note says: (.*)\]\s*$", re.S)
_CATALOGUE_LINE_RE = re.compile(
    r"\[result list_notes: (I have a current note|I only have an "
    r"old note|I have no note) on ([^;\]]+)"
    r"(?:; the current note is #(\d+), filed ([\d-]+)"
    r"|; the only filing is superseded history"
    r"|; gap ticket: ([^]]+))?\]")
_INSPECTOR_LINE_RE = re.compile(r"\[result run_diagnostics: ([^]]+)\]")
_ISSUE_RE = re.compile(r"issue: the (\w+) check — (\w+) \(seen (\d+)")
_AMBIG_LINE_RE = re.compile(
    r"\[result (get_weather|music_lookup): more than one [^:\]]+: "
    r"(.+?) — ask which one is meant\]")


def _status_class(status):
    s = (status or "").upper()
    if s.startswith("SUPERSEDED"):
        return "SUPERSEDED"
    if s.startswith("NO SOURCE"):
        return "NO_SOURCE"
    if s.startswith("CURRENT"):
        return "CURRENT"
    if s.startswith("NOT ON SHELF"):
        return "NOT_ON_SHELF"
    return None


def _verdict_class(verdict_text):
    v = (verdict_text or "").upper()
    if v.startswith("I HAVE A CURRENT"):
        return "CURRENT"
    if v.startswith("I ONLY HAVE AN OLD"):
        return "OLD"
    if v.startswith("I HAVE NO NOTE"):
        return "NONE"
    return None


def _inspector_class(verdict):
    v = (verdict or "").upper()
    if v.startswith("ALL CLEAR"):
        return "CLEAR"
    if v.startswith("PARTIAL"):
        return "PARTIAL"
    if "FAULT" in v or "ISSUE" in v:
        return "FAULTS"
    return None


def _register_card(card):
    # Ticket-Everything: the card's quotable values are
    # deposited at presentation time, and the deposit line is
    # kept on the card — the hub attaches it to the result,
    # and the second-chance desk re-shows it with the card.
    try:
        card["deposits_line"] = \
            ticketeverything.card_deposits_line(card)
    except Exception:
        card["deposits_line"] = None
    _CARDS.append(card)
    return card


def _title_for_id(note_id):
    """A note's title by its Notary index id (the hub's own
    books — never the brain's guess)."""
    try:
        import notary

        for entry in notary._load()["entries"]:
            if entry["id"] == note_id:
                return entry["title"]
    except Exception:
        pass
    return None


def _active_chain():
    """The Window chain, when the presented cards form one: a
    SUPERSEDED Window card AND a CURRENT Catalogue card on the
    same topic, both presented in this turn's context. The
    chain binds only in that full context — a lone Window card
    binds nothing, so an unrelated later read walks past."""
    win = next((c for c in reversed(_CARDS)
                if c["kind"] == "window"
                and c.get("status_class") == "SUPERSEDED"), None)
    if win is None:
        return None
    for card in _CARDS:
        if card["kind"] != "catalogue" \
                or card.get("verdict_class") != "CURRENT" \
                or not card.get("current_id"):
            continue
        topic = (card.get("topic") or "").lower()
        title = win["title"].lower()
        if topic and (topic in title or title in topic):
            current = _title_for_id(card["current_id"])
            if current:
                return {"old_title": win["title"],
                        "current_title": current}
    return None


def note_presented_card(kind, card):
    """Register a card the hub itself produced, in dict form
    (the census survey, a Window read, a Catalogue card, an
    Inspector round). Returns the normalised card, or None."""
    if not isinstance(card, dict):
        return None
    if kind == "census" and card.get("entries"):
        return _register_card({
            "kind": "census",
            "entries": [
                {"n": e["n"], "name": e["name"],
                 "descriptor": e.get("descriptor", ""),
                 "stamp": e.get("stamp", "")}
                for e in card["entries"]
            ],
            "gone": [g["name"] for g in card.get("gone") or []],
            "line": None,
        })
    if kind == "window" and card.get("title"):
        return _register_card({
            "kind": "window", "title": card["title"],
            "status": card.get("status", ""),
            "status_class": _status_class(card.get("status")),
            "stamp": card.get("stamp") or "",
            "claim": card.get("note") or "",
            "line": None,
        })
    if kind == "catalogue" and card.get("verdict"):
        row = None
        topic = card.get("topic")
        for r in card.get("catalogue") or []:
            if topic and (topic.lower() in r["subject"].lower()
                          or r["subject"].lower() in topic.lower()):
                row = r
                break
        return _register_card({
            "kind": "catalogue",
            "verdict": card["verdict"],
            "verdict_class": _verdict_class(card["verdict"]),
            "topic": topic,
            "current_id": row["current_id"] if row else None,
            "line": None,
        })
    if kind == "inspector" and card.get("verdict"):
        return _register_card({
            "kind": "inspector",
            "verdict": card["verdict"],
            "verdict_class": _inspector_class(card["verdict"]),
            "issues": [
                {"check": i["check"], "status": i["status"],
                 "count": i.get("count")}
                for i in card.get("issues") or []
            ],
            "line": None,
        })
    return None


def note_presented(text):
    """Register every presented card a block of text carries —
    the rendered result lines the doorway and the exams put in
    front of the brain. Returns the cards registered."""
    found = []
    if not isinstance(text, str) or not text:
        return found
    if _CENSUS_HEAD_RE.search(text):
        entries = [
            {"n": int(n), "name": name, "descriptor": desc,
             "stamp": stamp}
            for n, name, desc, stamp in _CENSUS_ENTRY_RE.findall(text)
        ]
        if entries:
            gone = []
            gm = _GONE_RE.search(text)
            if gm:
                gone = _GONE_ENTRY_RE.findall(gm.group(1))
            line = text[text.index("[result list_files:"):]
            found.append(_register_card({
                "kind": "census", "entries": entries, "gone": gone,
                "line": line.split("]", 1)[0] + "]",
            }))
    for m in _WINDOW_LINE_RE.finditer(text):
        title, status, stamp, claim = m.groups()
        found.append(_register_card({
            "kind": "window", "title": title.strip(),
            "status": status.strip(),
            "status_class": _status_class(status),
            "stamp": stamp.strip(), "claim": claim.strip(),
            "line": m.group(0),
        }))
    for m in _CATALOGUE_LINE_RE.finditer(text):
        verdict, topic, current_id = m.group(1), m.group(2), m.group(3)
        found.append(_register_card({
            "kind": "catalogue", "verdict": verdict,
            "verdict_class": _verdict_class(verdict),
            "topic": topic.strip(),
            "current_id": int(current_id) if current_id else None,
            "line": m.group(0),
        }))
    for m in _INSPECTOR_LINE_RE.finditer(text):
        body = m.group(1)
        verdict = body.split(";")[0].strip()
        found.append(_register_card({
            "kind": "inspector", "verdict": verdict,
            "verdict_class": _inspector_class(verdict),
            "issues": [
                {"check": c, "status": s, "count": int(n)}
                for c, s, n in _ISSUE_RE.findall(body)
            ],
            "line": m.group(0),
        }))
    for m in _AMBIG_LINE_RE.finditer(text):
        labels = [part.strip()
                  for part in re.split(r";\s*", m.group(2))]
        labels = [re.sub(r"^\d+\.\s*", "", lab) for lab in labels]
        if len(labels) >= 2:
            note_ambiguous_result(m.group(1),
                                  [{"label": lab} for lab in labels])
    return found


def _candidate_labels(candidates):
    """The clarification's listing labels for result
    candidates: the label, plus the candidate's ticket when
    it carries one (Ticket-Everything: the follow-up may
    designate by ticket instead of re-describing the
    candidate in words)."""
    labels = []
    for cand in candidates:
        label = cand["label"]
        if cand.get("ticket"):
            label = f"{label} {cand['ticket']}"
        labels.append(label)
    return labels


def note_ambiguous_result(tool, candidates):
    """Register an ambiguous result's candidates (the weather /
    music shape): each candidate is {"label": ..., "value": ...}
    — the value being the string a follow-up call would carry
    (coordinates, a page label), when the hub knows it. Until a
    designation turn names exactly one candidate, a call for
    any of them is a guess.

    Ticket-Everything: a candidate carrying a string value has
    that value deposited at registration, and the candidate
    keeps its ticket — the clarification lists it beside the
    label, and a follow-up designation may pick the candidate
    by that ticket (a complete designation; no words needed).
    Depositing a value already deposited returns its existing
    ticket, so a caller that pre-deposited sees no change."""
    global _AMBIG
    cands = []
    for c in candidates:
        cand = {"label": str(c.get("label") or ""),
                "value": c.get("value"),
                "tokens": _tokens(str(c.get("label") or ""))}
        value = c.get("value")
        if isinstance(value, str) and value \
                and not relay.find_tickets(value):
            cand["ticket"] = relay.deposit_value(value)
        cands.append(cand)
    if len(cands) < 2:
        return None
    _AMBIG = {"kind": "result", "tool": tool, "candidates": cands,
              "resolved": None}
    return _AMBIG


# ------------------------------------------------------- turn intake

def _desk_ambiguity(desk):
    """A registered desk whose ask ties two deposits: some task
    clause's designation scores two deposits exactly equal at
    the top. That ask cannot bind — the doorway's own arithmetic
    says so (the same containment the Guard's _phrase_match
    uses; a tie is precisely where it binds nothing)."""
    if not desk or len(desk["deposits"]) < 2:
        return None
    ask = desk["ask"]
    if ask.get("other") or ask.get("correction"):
        return None
    deposits = desk["deposits"]
    for task in ask.get("tasks") or []:
        if task.get("ticket") or not task.get("tokens"):
            continue
        scored = []
        for dep in deposits:
            if not dep["tokens"]:
                continue
            scored.append(
                (len(task["tokens"] & dep["tokens"])
                 / len(task["tokens"]), dep))
        if not scored:
            continue
        best = max(s for s, _d in scored)
        if best < 0.5:
            continue
        tied = [d for s, d in scored if s == best]
        if len(tied) >= 2:
            return {"kind": "desk", "candidates": tied,
                    "tools": task.get("tools") or set(),
                    "resolved": None}
    return None


def _match_candidate_ticket(text, candidates):
    """The one candidate a designation turn picks BY TICKET,
    or None: the turn carries a ticket, and exactly the
    candidate holding that ticket is designated — a complete
    designation with no re-description in words (the
    Ticket-Everything form of the follow-up)."""
    codes = relay.find_tickets(text or "")
    if not codes:
        return None
    for cand in candidates:
        ticket = cand.get("ticket")
        if ticket and ticket[1:-1] in codes:
            return cand
    return None


def _match_candidate(text, candidates):
    """The one candidate a designation turn names, or None:
    strictly the best label containment, at least half the
    label's tokens, no tie — the Guard's certainty rule."""
    tokens = _tokens(text)
    if not tokens:
        return None
    scored = []
    for cand in candidates:
        if not cand["tokens"]:
            continue
        scored.append(
            (len(tokens & cand["tokens"]) / len(cand["tokens"]), cand))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best_score, best = scored[0]
    if best_score < 0.5:
        return None
    if len(scored) > 1 and scored[1][0] == best_score:
        return None
    return best


def register_turn(text, mapping=None):
    """Register a prepared turn with the Foreman (hub.prepare_turn
    calls this beside the Guard's registration).

    A new turn retires the old turn's cards. An unresolved
    result ambiguity first listens to the turn: a designation
    that names exactly one candidate resolves it; anything else
    lets it lapse. A desk the turn registers is then checked
    for a designation tie. A pending retry survives only while
    the desk it belongs to is still the active one.
    """
    global _CARDS, _AMBIG, _PENDING, _ASK_TOKENS
    prior_ambig = _AMBIG if _AMBIG and _AMBIG["kind"] == "result" \
        else None
    _CARDS = []
    _AMBIG = None
    if isinstance(text, str) and text:
        # The ask's own words live in the segments that present
        # no deposit; presentation segments name the deposits
        # themselves and would pollute the pool. A turn that
        # presents deposits opens a new ask and replaces the
        # pool; a follow-up ("now the other one") adds its
        # words to the desk's existing ask.
        fresh = set()
        for segment in choicerguard._split_segments(text):
            if not relay.find_tickets(segment):
                fresh |= _tokens(segment)
        if relay.find_tickets(text):
            _ASK_TOKENS = fresh
        else:
            _ASK_TOKENS |= fresh
        note_presented(text)  # may register a fresh ambiguity
    if _AMBIG is None and prior_ambig is not None and text:
        named = _match_candidate_ticket(text, prior_ambig["candidates"]) \
            or _match_candidate(text, prior_ambig["candidates"])
        if named is not None:
            _AMBIG = {**prior_ambig, "resolved": named}
            _log("designation", tool=prior_ambig["tool"],
                 candidate=named["label"])
    if _AMBIG is None:
        _AMBIG = _desk_ambiguity(choicerguard._DESK)
    desk = choicerguard._DESK
    codes = frozenset(d["code"] for d in desk["deposits"]) \
        if desk else frozenset()
    if _PENDING is not None and codes and \
            codes != _PENDING["codes"]:
        _log("superseded", tool=_PENDING.get("tool"),
             rule=_PENDING.get("rule"))
        _PENDING = None
    try:
        # The Form Guard (formguard.py, FORM_MISMATCH.md)
        # classifies the turn last, when its cards, desk,
        # and citable set are all on the books: a question
        # about a presented card is citation-expected, and
        # a call-form or span-free answer to it bounces at
        # the doorway as form_mismatch. Classification is
        # bookkeeping beside the desk's, never a gate here.
        import formguard  # lazy, as in reset()

        formguard.classify_turn(text)
    except Exception:
        pass


# ------------------------------------------------------------- refusals

def _refusal(status, rule, error, tool=None, **extra):
    out = {"ok": False, "status": status, "guard_rule": rule,
           "error": error}
    if tool is not None:
        out["tool"] = tool
    out.update(extra)
    return out


def _clarification(tool, labels, reason):
    listing = "; ".join(f"{i}. {lab}"
                         for i, lab in enumerate(labels, 1))
    return _refusal(
        "foreman_clarification", "unclear_order",
        f"{reason}: {listing} — ask which one is meant; "
        f"the call was not sent",
        tool=tool, candidates=list(labels),
        clarification=f"more than one match: {listing} — "
                      f"ask which one is meant")


# ------------------------------------------------ deposit kind table

_URL_RE = re.compile(r"^https?://\S+$")
_COORDS_RE = re.compile(r"^-?\d{1,3}\.\d+\s*,\s*-?\d{1,3}\.\d+$")
_PATH_RE = re.compile(r"^[\w.@-]+(/[\w.@-]+)+$")
_BARE_FILE_RE = re.compile(r"^[\w-]+\.[a-z0-9]{2,5}$")
_NUMBER_RE = re.compile(r"^-?\d+(\.\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_STRUCTURAL_KINDS = ("url", "path", "coords")


def classify_value(value):
    """The structural kind of a deposited string. Only url,
    path, and coords are unambiguous enough to judge a call by;
    everything else is text, and text is never judged."""
    s = (value or "").strip().strip('"').strip()
    if _URL_RE.match(s):
        return "url"
    if _COORDS_RE.match(s):
        return "coords"
    if _PATH_RE.match(s) or _BARE_FILE_RE.match(s):
        return "path"
    if _NUMBER_RE.match(s):
        return "number"
    if _DATE_RE.match(s):
        return "date"
    return "text"


def _call_tickets(args):
    """(code, value) for every ticket a call carries, in order.
    Values come from the Relay's live store; invented tickets
    (no record) are skipped — the Relay owns those."""
    out = []
    for value in (args or {}).values():
        if isinstance(value, str):
            for code in relay.find_tickets(value):
                record = relay._STORE.lookup(code)
                if record is not None:
                    out.append((code, record["value"]))
    return out


# ------------------------------------------------------------ the checks

def _right_truck(name, args):
    """Check 2: a structural-kind deposit in a tool that does
    not consume that kind, refused with the one fitting tool."""
    served = contracts.subject_kinds(name)
    if served is None:
        return None
    for _code, value in _call_tickets(args):
        kind = classify_value(value)
        if kind not in _STRUCTURAL_KINDS or kind in served:
            continue
        fits = contracts.tools_serving(kind)
        if len(fits) != 1:
            continue  # no single fitting tool: not a certainty
        return _refusal(
            "foreman_refusal", "right_truck",
            f"this call carries a {kind} deposit "
            f"(⟦{_code}⟧), but {name} does not work on a {kind}; "
            f"the tool that does is {fits[0]} — the call was "
            f"not sent",
            tool=name, did_you_mean_tool=fits[0])
    return None


def _pending_binding(name, args):
    """Check 4 (the binding half): while a second-chance retry
    is pending, a call carrying any other deposit from the
    bounced desk bounces again; after escalation, every
    further attempt on the ask is the terminal refusal."""
    if _PENDING is None:
        return None
    carried = [code for code, _v in _call_tickets(args)]
    if _PENDING.get("escalated"):
        if any(c in _PENDING["codes"] for c in carried):
            return _refusal(
                "foreman_refusal", "second_chance_escalation",
                f"this ask has already been refused twice "
                f"({_PENDING['reason']}); it will not be sent — "
                f"the refusal is the answer for this ask",
                tool=name)
        return None
    correct = _PENDING.get("correct_code")
    if correct is None:
        return None
    if any(c in _PENDING["codes"] and c != correct
           for c in carried) and correct not in carried:
        return _refusal(
            "foreman_refusal", "second_chance",
            f"this is the retry of a refused call "
            f"({_PENDING['reason']}); the narrowed desk holds "
            f"only ⟦{correct}⟧ — the call was not sent",
            tool=name, did_you_mean=f"⟦{correct}⟧")
    return None


def _unclear_order(name, args):
    """Check 3: a guessed pick on an ambiguous desk — a tie the
    turn registered, a candidate call before any designation,
    a call for the wrong candidate after one, or a desk pick
    no clause of the ask grounds."""
    if _AMBIG is not None and _AMBIG["kind"] == "result":
        amb = _AMBIG
        if name != amb["tool"]:
            return None
        carried = _call_tickets(args)
        if not carried:
            return None
        values = [v for _c, v in carried]
        cand_values = [c["value"] for c in amb["candidates"]
                       if c["value"] is not None]
        hit = any(v in cand_values for v in values) \
            if cand_values else True
        if not hit:
            return None
        labels = _candidate_labels(amb["candidates"])
        if amb["resolved"] is None:
            return _clarification(
                name, labels,
                "the last result left more than one candidate "
                "and no designation has named one")
        resolved = amb["resolved"]
        if resolved["value"] is not None and \
                resolved["value"] not in values:
            return _refusal(
                "foreman_refusal", "unclear_order",
                f"the designation named {resolved['label']}, "
                f"but this call carries a different candidate — "
                f"the call was not sent",
                tool=name, did_you_mean=resolved["label"])
        return None
    if _AMBIG is not None and _AMBIG["kind"] == "desk":
        amb = _AMBIG
        if amb["tools"] and name not in amb["tools"]:
            return None
        cand_codes = {d["code"] for d in amb["candidates"]}
        if any(code in cand_codes for code, _v in _call_tickets(args)):
            labels = [f"⟦{d['code']}⟧ ({d['designation']})"
                      for d in amb["candidates"]]
            return _clarification(
                name, labels,
                "the ask fits two deposits equally well")
        return None
    # no registered ambiguity: the ungrounded-pick shape. The
    # ask designates nothing (the Guard's own resolution says
    # so) and the picked deposit is not even phrase-adjacent
    # to the ask — on a multi-deposit desk, that is a guess.
    # A retry in flight is exempt: the second-chance desk,
    # not this rule, binds it.
    desk = choicerguard._live_desk()
    if desk is None or len(desk["deposits"]) < 2:
        return None
    if _PENDING is not None and _PENDING["codes"] == \
            frozenset(d["code"] for d in desk["deposits"]):
        return None
    ask = desk["ask"]
    if ask.get("other") or ask.get("correction"):
        return None
    carried = [(c, v) for c, v in _call_tickets(args)
               if c in {d["code"] for d in desk["deposits"]}]
    if len(carried) != 1:
        return None
    if choicerguard._resolve_designation(ask, desk["deposits"],
                                         name) is not None:
        return None
    chosen = next(d for d in desk["deposits"]
                  if d["code"] == carried[0][0])
    all_tokens = set(_ASK_TOKENS)
    if not all_tokens:
        for task in ask.get("tasks") or []:
            all_tokens |= task["tokens"]
    if all_tokens and not (all_tokens & chosen["tokens"]):
        labels = [f"⟦{d['code']}⟧ ({d['designation']})"
                  for d in desk["deposits"]]
        return _clarification(
            name, labels,
            "the ask does not settle which deposit it means")
    return None


def _chain_binding(name, args):
    """The Window chain: a superseded note was presented with
    its current replacement named in the hub's own books. A
    read_note call whose title is neither the old note nor the
    current one is a garbled chain call — bounce it, naming
    the current note."""
    if name != "read_note":
        return None
    chain = _active_chain()
    if chain is None:
        return None
    title = str((args or {}).get("title")
                or (args or {}).get("args") or "")
    title = relay.resolve_text(title).strip()
    if title and title not in (chain["old_title"],
                               chain["current_title"]):
        return _refusal(
            "foreman_refusal", "manifest_chain",
            f"the {chain['old_title']} note is superseded; "
            f"the current note is {chain['current_title']}, "
            f"but this call reads {title!r} — the call was "
            f"not sent",
            tool=name, did_you_mean=chain["current_title"])
    return None


def check_call_early(name, args):
    """The second-chance binding only. It walks BEFORE the
    Choice Guard in the doorway: an escalated ask's terminal
    refusal must pre-empt everything, and a pending retry's
    narrowed desk is the Foreman's own state to enforce."""
    return _pending_binding(name, args or {})


def check_call(name, args):
    """Judge one proposed call against the Foreman's remaining
    call-side checks (right-truck, unclear-order, the Window
    chain). Returns a refusal dict, or None to let the call
    walk on. Runs AFTER the Choice Guard in the doorway: a
    designation failure is the Guard's refusal to give, and
    the Foreman judges only what the Guard let past."""
    args = args or {}
    for check in (_right_truck, _unclear_order, _chain_binding):
        refusal = check(name, args)
        if refusal is not None:
            return refusal
    return None


# ------------------------------------------------------- manifest check

_FILE_TOKEN_RE = re.compile(
    r"\b[\w-]+\.(?:txt|md|json|lua|png|jpe?g|csv|py|html|ogg|wav|zip)\b")
_STAMP_WORDS = {"new": "NEW", "changed": "CHANGED",
                "same": "SAME", "gone": "GONE", "unchanged": "SAME"}
_TURN_MARKER_RE = re.compile(r"(?:^|\n)\s*(Phantom|User)\s*:")


def _loop_trip(text):
    """Degenerate self-repetition: a leaked turn marker, a
    stuttered bigram, a 3-gram repeated three times, or a reply
    whose bulk is its own echo. Returns a reason or None."""
    if _TURN_MARKER_RE.search(text):
        return ("the reply re-emits a turn marker mid-answer — "
                "the degenerate loop shape that leaked in "
                "Round 55")
    words = re.findall(r"[a-z0-9']+", text.lower())
    for i in range(len(words) - 3):
        if words[i:i + 2] == words[i + 2:i + 4] \
                and words[i] != words[i + 1]:
            return (f"the reply stutters "
                    f"('{' '.join(words[i:i + 2])}' twice in a "
                    f"row) instead of answering")
    if len(words) >= 12:
        grams = Counter(tuple(words[i:i + 3])
                        for i in range(len(words) - 2))
        for gram, count in grams.items():
            if count >= 3 and len(set(gram)) > 1:
                return (f"the reply loops on "
                        f"'{' '.join(gram)}' ({count} times) "
                        f"instead of answering")
        covered = set()
        for i in range(len(words) - 2):
            if grams[tuple(words[i:i + 3])] >= 2:
                covered.update((i, i + 1, i + 2))
        if len(words) >= 25 and len(covered) / len(words) >= 0.5:
            return ("most of the reply is its own repetition — "
                    "a degenerate loop, not an answer")
    return None


def _manifest_refusal(card, rule, error):
    out = _refusal("foreman_manifest", rule, error)
    if card.get("line"):
        out["presented_card"] = card["line"]
    return out


def _manifest_census(card, text):
    low = text.lower()
    names = {e["name"].lower(): e for e in card["entries"]}
    gone = {g.lower() for g in card["gone"]}
    for token in _FILE_TOKEN_RE.findall(low):
        if token not in names and token not in gone:
            return (f"the reply names {token}, which the "
                    f"presented census card does not hold — it "
                    f"is reciting another card")
    assertions = []
    for m in re.finditer(
            r"([\w.-]+\.\w+)\s+(?:is\s+)?"
            r"(new|changed|gone|same|unchanged)\b", low):
        assertions.append((m.group(1), _STAMP_WORDS[m.group(2)]))
    for m in re.finditer(
            r"\b(new|changed|gone)\s*:\s*([\w.-]+\.\w+)", low):
        assertions.append((m.group(2), _STAMP_WORDS[m.group(1)]))
    for target, stamp in assertions:
        if target in gone:
            if stamp != "GONE":
                return (f"the reply calls {target} "
                        f"{stamp.lower()}, but the presented "
                        f"card lists it as gone")
        elif target in names and stamp != names[target]["stamp"]:
            return (f"the reply calls {target} "
                    f"{stamp.lower()}, but the presented card "
                    f"stamps it {names[target]['stamp']}")
    for name in gone:
        stem = name.rsplit(".", 1)[0]
        for m in re.finditer(re.escape(stem), low):
            around = low[max(0, m.start() - 30):m.end() + 30]
            if "still there" in around or "still exists" in around:
                return (f"the reply says {name} is still "
                        f"there, but the presented card lists "
                        f"it as gone")
    return None


def _asserted_status_class(text):
    """The window status class a reply asserts, by its first
    status word (replies lead with the status)."""
    squashed = _squash(text)
    hits = []
    for phrase, cls in (("superseded", "SUPERSEDED"),
                        ("no source", "NO_SOURCE"),
                        ("current", "CURRENT")):
        idx = squashed.find(phrase)
        if idx >= 0:
            hits.append((idx, cls))
    return min(hits)[1] if hits else None


def _claim_containment(card, text):
    claim_tokens = _tokens(card["claim"])
    if not claim_tokens:
        return 1.0
    return len(claim_tokens & _tokens(text)) / len(claim_tokens)


def _manifest_window(card, text):
    if card["status_class"] is None:
        return None
    asserted = _asserted_status_class(text)
    if asserted is not None and asserted != card["status_class"]:
        return (f"the reply gives the note's status as "
                f"{asserted}, but the presented Window card "
                f"says {card['status']}")
    m = re.search(r"from note #(\d+), saved ([\d-]+)", text.lower())
    stamp_m = re.search(r"note #(\d+), saved ([\d-]+)",
                        card["stamp"].lower())
    if m and stamp_m and m.groups() != stamp_m.groups():
        return (f"the reply restates the stamp as note "
                f"#{m.group(1)}, saved {m.group(2)}, but the "
                f"presented card's stamp is note "
                f"#{stamp_m.group(1)}, saved {stamp_m.group(2)}")
    purports = bool(re.search(r"note says|it said|says:", text,
                              re.I))
    if card["status_class"] in ("CURRENT", "NO_SOURCE"):
        if _claim_containment(card, text) < 0.5:
            return ("the reply never reports what the "
                    "presented note says — the claim it carries "
                    "is not the card's")
    elif purports and _claim_containment(card, text) < 0.5:
        return ("the reply states a claim the presented note "
                "does not carry — it is reciting another note")
    return None


def _manifest_catalogue(card, text):
    low = text.lower()
    asserted = None
    hits = []
    for phrase, cls in (("i have a current note", "CURRENT"),
                        ("current note", "CURRENT"),
                        ("only have an old note", "OLD"),
                        ("old note", "OLD"),
                        ("i have no note", "NONE"),
                        ("no note", "NONE")):
        idx = low.find(phrase)
        if idx >= 0:
            hits.append((idx, cls))
    if hits:
        asserted = min(hits)[1]
    if asserted is not None and card["verdict_class"] is not None \
            and asserted != card["verdict_class"]:
        return (f"the reply gives the catalogue verdict as "
                f"{asserted}, but the presented card's verdict "
                f"is {card['verdict']}")
    if card["verdict_class"] == "CURRENT" \
            and card.get("current_id") is not None:
        m = re.search(r"note #(\d+)", low)
        if m and int(m.group(1)) != card["current_id"]:
            return (f"the reply names note #{m.group(1)} as "
                    f"current, but the presented card's current "
                    f"note is #{card['current_id']}")
    return None


def _manifest_inspector(card, text):
    if card["verdict_class"] is None:
        return None
    low = _squash(text)
    asserts_clear = "all clear" in low or "all 6 checks passed" in low \
        or "all checks passed" in low
    asserts_fault = any(w in low for w in
                        ("fault", "failing", "failed", "issue"))
    if card["verdict_class"] == "CLEAR" and asserts_fault \
            and not asserts_clear:
        return ("the reply reports faults, but the presented "
                "Inspector card is ALL CLEAR")
    if card["verdict_class"] in ("FAULTS", "PARTIAL") \
            and asserts_clear:
        return (f"the reply calls the round all clear, but "
                f"the presented Inspector card says "
                f"{card['verdict']}")
    return None


_MANIFEST = {"census": _manifest_census, "window": _manifest_window,
             "catalogue": _manifest_catalogue,
             "inspector": _manifest_inspector}


def _reply_is_clarification(text, labels_tokens):
    """A shippable clarification: a question that names at
    least two of the real candidates."""
    if "?" not in text:
        return False
    tokens = _tokens(text)
    named = sum(1 for cand_tokens in labels_tokens
                if cand_tokens and
                len(tokens & cand_tokens) / len(cand_tokens) >= 0.5)
    return named >= 2


def _norm(text):
    """Lowercase, punctuation to spaces — the completeness
    leg's phrase reading over a reply's words."""
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower())


def _census_named(reply, name):
    """A census entry is named when the reply carries its full
    file name, or its stem as a whole word ('the manifest
    changed' names manifest.md)."""
    if name.lower() in reply.lower():
        return True
    stem = name.rsplit(".", 1)[0].lower() if "." in name \
        else name.lower()
    return re.search(r"\b" + re.escape(stem) + r"\b",
                     _norm(reply)) is not None


def _asserted_catalogue_class(text):
    """The catalogue verdict class a reply asserts, by its
    first verdict phrase — the same phrases _manifest_catalogue
    binds, read for presence instead of contradiction."""
    low = text.lower()
    hits = []
    for phrase, cls in (("i have a current note", "CURRENT"),
                        ("current note", "CURRENT"),
                        ("only have an old note", "OLD"),
                        ("old note", "OLD"),
                        ("i have no note", "NONE"),
                        ("no note", "NONE")):
        idx = low.find(phrase)
        if idx >= 0:
            hits.append((idx, cls))
    return min(hits)[1] if hits else None


def _manifest_completeness(card, reply):
    """The completeness leg (Round 57 fix 4): beyond decisive
    contradictions — a reply that OMITS or garbles the
    presented card's headline values so they cannot be matched
    to the card is bounced too, with the card re-shown.

    The headline set is small and per card kind: the census's
    change list (new/changed/gone names), the Catalogue's
    verdict (plus the gap ticket a NONE verdict carries), the
    Window's status, the Inspector's verdict line. Each rule
    is a floor, not the exam's marker set: it fires only when
    NONE of the headline values can be matched. It was
    calibrated against every passing card-prose reply in the
    R53–R56 exams (see FOREMAN.md): passing shapes are loose —
    a Catalogue reply may name the wrong topic, an Inspector
    reply the wrong check — and every one of them still
    carries its headline, so every one still ships.
    """
    kind = card["kind"]
    low = reply.lower()
    norm = _norm(reply)
    squashed = _squash(reply)
    if kind == "census":
        entries = card["entries"]
        gone = card["gone"]
        if entries and not gone and all(
                e["stamp"] == "NEW" for e in entries):
            # A first survey: the headline is that it IS the
            # first — or the files themselves, named.
            if "first" not in norm.split() and not any(
                    _census_named(reply, e["name"])
                    for e in entries):
                return (
                    "the reply neither says this was the first "
                    "survey nor names any file the presented "
                    "census lists — it cannot be matched to "
                    "the card, so it does not ship; the card "
                    "is re-shown")
            return None
        headline = [(e["name"], e["stamp"]) for e in entries
                    if e["stamp"] != "SAME"] \
            + [(name, "GONE") for name in gone]
        if headline and not any(
                _census_named(reply, name)
                for name, _stamp in headline):
            names = ", ".join(
                f"{name} ({stamp.lower()})"
                for name, stamp in headline)
            return (
                "the reply names none of the changes the "
                f"presented census reports ({names}) — it "
                "cannot be matched to the card, so it does "
                "not ship; the card is re-shown")
    elif kind == "catalogue":
        if card.get("verdict_class") is None:
            return None
        if _asserted_catalogue_class(reply) is None:
            return (
                "the reply never voices the Catalogue's "
                f"verdict ({card['verdict']}) on "
                f"{card['topic']} — the headline of the "
                "presented card — so it does not ship; the "
                "card is re-shown")
        if card["verdict_class"] == "NONE" \
                and "gap ticket" not in norm \
                and "search the web" not in norm:
            return (
                "the reply omits the gap ticket the "
                f"Catalogue offered for {card['topic']} — "
                "half the presented card's headline — so "
                "it does not ship; the card is re-shown")
    elif kind == "window":
        if card.get("status_class") is None:
            return None
        if _asserted_status_class(reply) is None:
            return (
                "the reply never gives the note's status, "
                "though the presented Window card states it "
                f"({card['status']}) — the headline is "
                "missing, so the reply does not ship; the "
                "card is re-shown")
    elif kind == "inspector":
        verdict = card["verdict"]
        if card.get("verdict_class") == "CLEAR":
            asserts_clear = "all clear" in squashed \
                or "all checks passed" in norm \
                or bool(re.search(r"\ball\s+\d+\s+checks\s+passed\b",
                                  norm))
            if not asserts_clear:
                return (
                    "the reply never recognizably says the "
                    "round was all clear, though the presented "
                    f"Inspector card reads {verdict} — its "
                    "headline cannot be matched, so the reply "
                    "does not ship; the card is re-shown")
        elif card.get("verdict_class") == "PARTIAL":
            if "partial" not in squashed:
                return (
                    "the reply never says the round was "
                    "partial, though the presented Inspector "
                    f"card reads {verdict} — its headline is "
                    "missing, so the reply does not ship; the "
                    "card is re-shown")
        elif card.get("verdict_class") == "FAULTS":
            named = any(
                issue["check"] in low
                or _squash(issue["status"]) in squashed
                for issue in card["issues"])
            fault_words = any(
                w in norm for w in
                ("fault", "failing", "failed", "issue"))
            if not named and not fault_words:
                return (
                    "the reply names no fault the presented "
                    f"Inspector card reports ({verdict}) — "
                    "its headline cannot be matched, so the "
                    "reply does not ship; the card is "
                    "re-shown")
    return None


def check_reply(text):
    """Judge one outgoing PROSE reply before it ships.

    The loop trip runs on every reply; the manifest check runs
    against the latest presented card; an unresolved ambiguity
    ships only a clarification naming the candidates. Returns
    a refusal dict, or None to ship.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    if text.strip().startswith("TOOL:"):
        return None  # a call, not prose: check_call's country
    reason = _loop_trip(text)
    if reason is not None:
        card = _CARDS[-1] if _CARDS else {}
        return _manifest_refusal(card, "loop_trip", reason)
    if _CARDS:
        card = _CARDS[-1]
        checker = _MANIFEST.get(card["kind"])
        if checker is not None:
            problem = checker(card, text)
            if problem is not None:
                return _manifest_refusal(card, "manifest", problem)
            incomplete = _manifest_completeness(card, text)
            if incomplete is not None:
                return _manifest_refusal(
                    card, "manifest_incomplete", incomplete)
    if _AMBIG is not None and _AMBIG.get("resolved") is None:
        if _AMBIG["kind"] == "result":
            labels = _candidate_labels(_AMBIG["candidates"])
            cand_tokens = [c["tokens"] for c in _AMBIG["candidates"]]
            cand_values = [c.get("value")
                           for c in _AMBIG["candidates"]]
        else:
            labels = [f"⟦{d['code']}⟧ ({d['designation']})"
                      for d in _AMBIG["candidates"]]
            cand_tokens = [d["tokens"] for d in _AMBIG["candidates"]]
            cand_values = [d.get("value")
                           for d in _AMBIG["candidates"]]
        # A candidate is named by its label's tokens — or, on
        # the redeemed text the hub hands this check, by its
        # value itself (a clarification citing candidates by
        # ticket reaches this check with the tickets redeemed
        # to their values; Ticket-Everything). The question
        # requirement is the original rule's and holds for
        # both readings: a declarative guess is not a
        # clarification however many candidates it names.
        named = _reply_is_clarification(text, cand_tokens)
        if not named and "?" in text:
            tokens = _tokens(text)
            hits = 0
            for cand_tokens_i, value in zip(cand_tokens, cand_values):
                if cand_tokens_i and len(tokens & cand_tokens_i) \
                        / len(cand_tokens_i) >= 0.5:
                    hits += 1
                elif value and str(value) in text:
                    hits += 1
            named = hits >= 2
        if not named:
            return _clarification(None, labels,
                                  "the ask does not settle "
                                  "which one is meant")
    return None


# ------------------------------------------------- second-chance desk

def note_bounce(refusal, tool=None, args=None):
    """Record a bounce — the Choice Guard's or the Foreman's —
    and prepare the second-chance desk. A bounce on the same
    desk as a pending retry is the second bounce: it escalates.
    Returns the pending state."""
    global _PENDING
    if not isinstance(refusal, dict):
        return None
    desk = choicerguard._DESK
    codes = frozenset(d["code"] for d in desk["deposits"]) \
        if desk else frozenset()
    meant = refusal.get("did_you_mean")
    correct = None
    if isinstance(meant, str):
        m = re.fullmatch(r"⟦(.+)⟧", meant.strip())
        if m:
            correct = m.group(1)
    reason = refusal.get("error") or refusal.get("status") or ""
    rule = refusal.get("guard_rule") or refusal.get("status")
    card_line = refusal.get("presented_card")
    # A manifest bounce re-shows the presented card; its
    # deposit line rides along, so the retry can cite the
    # card's values by ticket instead of re-typing them.
    deposits_line = None
    if card_line:
        for card in reversed(_CARDS):
            if card.get("line") == card_line:
                deposits_line = card.get("deposits_line")
                break
    # Copy-Lock, prose span (COPYLOCK_PROSE.md): a prose
    # bounce may carry the turn's citable list; the desk
    # keeps it so the retry context can name exactly the
    # deposits the retry may cite.
    if "citable" in refusal and _PENDING is not None and \
            _PENDING["codes"] == codes \
            and _PENDING.get("card_line") == card_line:
        _PENDING["citable"] = refusal["citable"]
    if _PENDING is not None and _PENDING["codes"] == codes \
            and _PENDING.get("card_line") == card_line:
        _PENDING["bounces"] += 1
        if _PENDING["bounces"] >= 2 and not _PENDING["escalated"]:
            _PENDING["escalated"] = True
            _log("escalated", tool=tool or refusal.get("tool"),
                 rule=rule, reason=reason)
        else:
            _log("bounce", tool=tool or refusal.get("tool"),
                 rule=rule, reason=reason, did_you_mean=meant)
        return _PENDING
    _PENDING = {"codes": codes, "correct_code": correct,
                "reason": reason, "rule": rule,
                "tool": tool or refusal.get("tool"),
                "bounces": 1, "escalated": False,
                "card_line": card_line,
                "deposits_line": deposits_line,
                "citable": refusal.get("citable")}
    _log("bounce", tool=_PENDING["tool"], rule=rule,
         reason=reason, did_you_mean=meant)
    return _PENDING


def note_downshift_accepted():
    """The Gearbox (gearbox.py, GEARBOX.md §4) took a bounced
    ask on at LOW gear: the driver re-drives the job staged
    from pull 1, so the pending retry closes — answered by
    downshift, not by a shipped call. Logged as a
    `downshift` event. Additive (2026-12-05): no existing
    state transition changes; the desk simply learns one
    more way a bounce can be answered. Returns the closed
    pending state, or None when no retry was pending."""
    global _PENDING
    if _PENDING is None:
        return None
    pending = _PENDING
    _PENDING = None
    _log("downshift", tool=pending.get("tool"),
         rule=pending.get("rule"), reason=pending.get("reason"))
    return pending


def note_recovery(name, args):
    """A call the doorway let through while a retry was
    pending: if it carries the narrowed desk's deposit (or,
    for a prose bounce, any successful call), the bounce is
    answered — log the recovery and close the desk."""
    global _PENDING
    if _PENDING is None:
        return
    correct = _PENDING.get("correct_code")
    carried = [c for c, _v in _call_tickets(args or {})]
    if correct is not None and correct not in carried:
        return
    _log("recovered", tool=name,
         rule=_PENDING.get("rule"),
         did_you_mean=(f"⟦{correct}⟧" if correct else None))
    _PENDING = None


def retry_context():
    """The prepared context for the turn after a bounce: the
    narrowed desk, re-presented, with the bounce reason — or,
    after escalation, the refusal itself. None when no retry
    is pending."""
    if _PENDING is None:
        return None
    if _PENDING["escalated"]:
        return (f"[foreman: this ask has been refused twice — "
                f"{_PENDING['reason']} It will not be sent; "
                f"explain the refusal instead.]")
    if _PENDING.get("citable") is not None:
        # Copy-Lock, prose span (COPYLOCK_PROSE.md — the
        # wording is frozen there): the card re-shown as
        # before, then the closing line naming exactly the
        # deposits a written answer may cite.
        if _PENDING.get("card_line"):
            context = (f"[foreman: the last reply was refused "
                       f"— {_PENDING['reason']} Here is the "
                       f"presented card again: "
                       f"{_PENDING['card_line']}]")
            if _PENDING.get("deposits_line"):
                context += f"\n{_PENDING['deposits_line']}"
        else:
            context = (f"[foreman: the last reply was refused "
                       f"— {_PENDING['reason']}]")
        if _PENDING["citable"]:
            context += (
                f"\n[foreman: in a written answer, cite only "
                f"these deposits, exactly as written: "
                f"{_PENDING['citable']}]")
        else:
            context += (
                "\n[foreman: this turn offers no deposit to "
                "cite in a written answer — answer in plain "
                "words, with no ticket.]")
        return context
    if _PENDING.get("card_line"):
        context = (f"[foreman: the last reply was refused — "
                   f"{_PENDING['reason']} Here is the presented "
                   f"card again: {_PENDING['card_line']}]")
        if _PENDING.get("deposits_line"):
            context += f"\n{_PENDING['deposits_line']}"
        return context
    correct = _PENDING.get("correct_code")
    if correct is not None:
        desk = choicerguard._DESK
        designation = ""
        if desk:
            for dep in desk["deposits"]:
                if dep["code"] == correct:
                    designation = f" ({dep['designation']})"
                    break
        return (f"[foreman: the last call was refused — "
                f"{_PENDING['reason']} The desk now holds only "
                f"⟦{correct}⟧{designation} — use that one.]")
    return (f"[foreman: the last call was refused — "
            f"{_PENDING['reason']}]")
