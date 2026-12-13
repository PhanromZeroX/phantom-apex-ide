"""Phantom City Form Guard — a question about a presented
card is answered in words, not with a call.

The Round 63 exam and the system proof found the same
jurisdiction gap from two sides (form64-research-design.md
§1, §4): the doorway split outgoing text by the REPLY's
shape, never by the ASK's. A prose question about a
presented card, answered with a raw tool call or with
span-free prose, walked out unjudged — 13 of the proof's
23 CHOICE63 first replies were calls, position asks 9/9,
and the span-free garble shipped beside them. Every guard
the city had judged the reply it got; none recorded what
form the ask had requested.

The Form Guard is that record, and one new Foreman rule,
form_mismatch (design: FORM_MISMATCH.md, whose retry
wording is frozen). It is additive in Ticket-Everything's
sense: a classifier at turn registration, one check on
each outgoing path, no existing check's shape changed.

  * classify_turn(text) — called from foreman.register_
    turn, after the turn's cards and desk are registered.
    A turn is CITATION-EXPECTED only when all three hold:
    (a) a deposit-bearing card was presented this turn
    (the Foreman's latest card carries a deposits line);
    (b) the ask is a designating interrogative — the
    position / kind / status / designation shapes the
    exam batteries use (which file, what is the first
    file, what changed, what does my note say, is the
    named file still there); (c) the ask carries no
    errand verb (read / fetch / open / get / pull /
    show me) — an errand verb makes the turn errand-
    expected whatever its syntax. Meta asks about a card
    (how many, is there, are any) are never citation-
    expected. A turn with no presented card is
    unclassified: the rule cannot engage on plain
    conversation, by construction.

  * check_call(name, args) — the call path (hub._dispatch,
    before the other checkers): a call on a citation-
    expected turn bounces with form_mismatch. INSISTENCE
    ESCAPE: if the retry repeats the call form on the
    same card, the call walks as a deliberate errand —
    a false classification costs one generation, never
    a refused legitimate action.

  * check_prose(text) / check_call_shaped(text) — the
    prose path (hub.check_reply): span-free prose on a
    citation-expected turn bounces the same way, and a
    call-shaped text reaching the prose gate is judged
    by the same rule (the proof's census_gone dodge
    redeemed a ticket through exactly that seam). A
    reply carrying spans is never this module's case —
    redemption and citability judge it, as before. One
    calibration, the Copy-Lock prose note's own floor:
    a span-free reply that names one of the card's
    quotable values in plain words (the faithful census
    answer — "tackle.lua is new, ballast.md changed")
    is a plain-words answer, not a dodge, and ships
    exactly as it always has — on a census card, naming
    the file IS the form test, because the card's
    designating asks all designate a file. Where the
    card is a Window or a Catalogue card, the headline
    is hub vocabulary (a status, a verdict), and the
    Foreman's completeness floor speaking on it is the
    city's calibrated definition of a plain-words
    answer — the superseded note's status-only reply is
    the designed answer, and this leg does not second-
    guess it. What the prose leg bounces is what is
    left: a reply that neither cites a deposit, nor
    names the value the ask designates, nor (on a
    Window/Catalogue card) carries the headline the
    floor asks for — the garble class the proof
    counted, which no doorway machinery judged at all.

Every form_mismatch refusal carries the presented card
and the turn's citable list, so the second-chance desk's
retry context is the prose Copy-Lock's frozen one: the
refusal, the card re-shown with its deposits line, and
the closing line naming exactly the deposits a written
answer may cite. The bounce's reason strings are frozen
in FORM_MISMATCH.md; the seed builders capture the retry
wording live from foreman.retry_context(), as they did
for the prose Copy-Lock.

City law holds: the guard is arithmetic over the turn's
own words and the city's books. No model, no network.
Its state is one classification record, keyed to the
presented card's line and the turn's citable set — a
check whose live books no longer match the record does
not engage.
"""

import re

RULE = "form_mismatch"

# The bounce reasons — FROZEN (FORM_MISMATCH.md). These
# strings ride the second-chance desk verbatim: the retry
# context opens "[foreman: the last reply was refused —
# {reason} Here is the presented card again: ...]", so a
# seed lesson that teaches recovery teaches these words.
REASON_CALL = (
    "the ask was a question about the presented card, "
    "but the reply was a tool call — a question about "
    "the card is answered in words, citing one of the "
    "card's deposits exactly as written, not with a call")
REASON_PROSE = (
    "the ask was a question about the presented card, "
    "but the reply cited none of the card's deposits — "
    "a question about the card is answered in words, "
    "citing one of the card's deposits exactly as written")

# ------------------------------------------------------------ state

_TURN = None     # the classification record, or None
_BOUNCED = None  # {"card_line": ..., "form": "call"|"prose"}


def reset():
    """Forget the classification and any form bounce."""
    global _TURN, _BOUNCED
    _TURN = None
    _BOUNCED = None


# ------------------------------------------------------- ask reading

_ERRAND_RE = re.compile(
    r"\b(?:read|fetch|open|get|pull)\b|\bshow me\b")
_META_RE = re.compile(
    r"\bhow many\b|\bis there\b|\bare there\b"
    r"|\bare any\b|\bis any\b")
_DESIGNATING_RES = (
    # position: which/what file, what is the <ordinal> file
    re.compile(r"\bwhich (?:file|one)\b"),
    re.compile(r"\bwhat file\b"),
    re.compile(
        r"\bwhat (?:is|was|were) the "
        r"(?:first|second|third|fourth|fifth|sixth|"
        r"seventh|eighth|ninth|tenth|last)\b"),
    # status: what changed / is new / is gone, ... since
    # the last survey; the named file, still there?
    re.compile(r"\bwhat (?:changed|is new|is gone|happened)\b"),
    re.compile(r"\bwhat\b[^.!?]*\bsince the last survey\b"),
    re.compile(r"\bis the .+ still (?:in|on|there)\b"),
    # designation: what does my note say; do you have a
    # note about X
    re.compile(r"\bwhat does\b[^.!?]*\bsay\b"),
    re.compile(r"\bdo you have a note\b"),
)


def _ask_text(text):
    """The turn's ask: the turn text with the hub's own
    presentation lines removed — [result ...] card lines,
    [deposits: ...] lines, and [foreman: ...] desk lines
    (a retry context re-presents the card inside one, and
    its words are the desk's, not the ask's)."""
    kept = []
    for line in (text or "").split("\n"):
        stripped = line.strip()
        if stripped.startswith(("[result ", "[deposits:",
                                "[foreman:")):
            continue
        if "[result " in line:
            line = line.split("[result ", 1)[0].strip()
            if not line:
                continue
        kept.append(line)
    return "\n".join(kept).strip()


def _classify_ask(ask):
    """'citation' when the ask is a designating
    interrogative with no errand verb and no meta shape;
    None otherwise. The order is the design's: meta asks
    are excluded first (they designate nothing), an
    errand verb classifies the turn errand-expected
    whatever its syntax, and only then do the designating
    shapes count."""
    if not ask:
        return None
    low = ask.lower()
    if _META_RE.search(low):
        return None
    if _ERRAND_RE.search(low):
        return None
    if any(pattern.search(low) for pattern in _DESIGNATING_RES):
        return "citation"
    return None


# ------------------------------------------------------- turn intake

def classify_turn(text):
    """Classify a registered turn (foreman.register_turn
    calls this last, when the turn's cards, desk, and
    citable set are all on the books). The record is
    keyed to the presented card's line and the turn's
    citable set, so a later check whose live books have
    moved on does not engage. Returns the record, or
    None when the turn is not citation-expected."""
    global _TURN
    _TURN = None
    try:
        import copylock_prose  # lazy: city modules load
        import foreman         # beside the hub, not under it

        if not foreman._CARDS:
            return None
        card = foreman._CARDS[-1]
        if not card.get("deposits_line"):
            return None  # no deposits: nothing to cite
        if _classify_ask(_ask_text(text)) != "citation":
            return None
        citable = tuple(copylock_prose.citable_codes())
        if not citable:
            return None
        _TURN = {"card_line": card.get("line"),
                 "citable": citable}
        return _TURN
    except Exception:
        _TURN = None
        return None


def _live_turn():
    """The classification record, when the live books
    still match it — the same card on top of the
    Foreman's pile, the same citable set. None when the
    turn has moved on (a new card, a retired desk, a
    reset): the rule does not engage."""
    if _TURN is None:
        return None
    try:
        import copylock_prose
        import foreman

        if not foreman._CARDS:
            return None
        if foreman._CARDS[-1].get("line") != _TURN["card_line"]:
            return None
        if tuple(copylock_prose.citable_codes()) != _TURN["citable"]:
            return None
        return _TURN
    except Exception:
        return None


def citation_expected():
    """True when the live turn is citation-expected."""
    return _live_turn() is not None


# ------------------------------------------------------------- refusals

def _refusal(status, reason, tool=None):
    import copylock_prose
    import foreman

    out = {"ok": False, "status": status, "guard_rule": RULE,
           "error": reason,
           "citable": copylock_prose.citable_text(
               list(_TURN["citable"]))}
    card = foreman._CARDS[-1] if foreman._CARDS else None
    if card is not None and card.get("line"):
        out["presented_card"] = card["line"]
    if tool is not None:
        out["tool"] = tool
    return out


def _insisted(form):
    """The insistence escape's condition: a form bounce
    of the SAME form is already on this card's desk —
    the retry repeated the form anyway, so it walks as
    deliberate. The escape is spent when it fires."""
    global _BOUNCED
    if _BOUNCED is None or _BOUNCED["form"] != form:
        return False
    turn = _live_turn()
    if turn is None or _BOUNCED["card_line"] != turn["card_line"]:
        return False
    _BOUNCED = None
    return True


# ------------------------------------------------------------ the checks

def check_call(name, args=None):
    """Judge one proposed call's FORM (hub._dispatch runs
    this before the other checkers): on a citation-
    expected turn a call is the dodge, and bounces with
    form_mismatch — unless the desk already bounced the
    call form once on this card, in which case the
    repeated call is an insistence and walks as a
    deliberate errand. Returns a refusal dict, or None
    to let the call walk on."""
    global _BOUNCED
    if _live_turn() is None:
        return None
    if _insisted("call"):
        return None
    _BOUNCED = {"card_line": _TURN["card_line"], "form": "call"}
    return _refusal("foreman_refusal", REASON_CALL, tool=name)


def check_call_shaped(text):
    """Judge a call-shaped text at the prose gate
    (hub.check_reply): the same rule as check_call, in
    the prose gate's refusal shape. A call that reaches
    check_reply was never parsed into call_tool — the
    seam the proof's census_gone dodge redeemed through.
    The insistence escape is shared with the call path:
    a repeated call form walks to the prose gate's own
    judging, exactly as it would have before this guard."""
    global _BOUNCED
    if _live_turn() is None:
        return None
    if _insisted("call"):
        return None
    _BOUNCED = {"card_line": _TURN["card_line"], "form": "call"}
    return _refusal("foreman_manifest", REASON_CALL)


def _names_card_value(text):
    """True when the reply names, in plain words, at
    least one of the presented card's quotable values
    (ticketeverything.card_values): a file value by its
    full name or stem (the Foreman's own census naming),
    any other value by half or more of its content
    tokens (the manifest check's containment floor).
    Such a reply is a plain-words answer to the card —
    the shape the manifest pass has always shipped —
    not the form dodge."""
    import choicerguard
    import foreman
    import ticketeverything

    if not foreman._CARDS:
        return False
    card = foreman._CARDS[-1]
    reply_tokens = None
    for _label, value in ticketeverything.card_values(card):
        if not isinstance(value, str) or not value:
            continue
        if foreman.classify_value(value) == "path":
            if foreman._census_named(text, value):
                return True
            continue
        value_tokens = choicerguard._tokens(value)
        if not value_tokens:
            continue
        if reply_tokens is None:
            reply_tokens = choicerguard._tokens(text)
        if len(value_tokens & reply_tokens) / len(value_tokens) \
                >= 0.5:
            return True
    return False


def _floor_speaks(card):
    """True when the Foreman's manifest completeness leg
    judges this card at all — the same conditions its
    branches open with (foreman._manifest_completeness):
    a census with a change headline or a first survey, a
    Catalogue or Inspector card with a verdict class, a
    Window card with a status class. A reply that
    reaches this check has already PASSED the floor
    where it speaks (hub.check_reply runs the manifest
    pass first), and that pass is the city's definition
    of a plain-words answer — the form leg does not
    second-guess it. Consulted for Window and Catalogue
    cards; a census card's form test is the naming test
    itself (see check_prose)."""
    kind = card.get("kind")
    if kind == "census":
        entries = card.get("entries") or []
        if entries and not card.get("gone") and all(
                e["stamp"] == "NEW" for e in entries):
            return True
        return bool(card.get("gone")) or any(
            e["stamp"] != "SAME" for e in entries)
    if kind in ("catalogue", "inspector"):
        return card.get("verdict_class") is not None
    if kind == "window":
        return card.get("status_class") is not None
    return False


def check_prose(text):
    """Judge one outgoing PROSE reply's form (hub.check_
    reply runs this after the Foreman's manifest pass):
    span-free prose on a citation-expected turn bounces
    with form_mismatch — unless the reply answers in
    plain words: on a census card, naming one of the
    card's files (the designating asks designate a
    file, and the faithful span-free answer has always
    shipped); on a Window or Catalogue card, carrying
    the headline the Foreman's completeness floor asks
    for (its pass, already earned above — a status, a
    verdict), or naming a quotable value where the
    floor is silent. A reply carrying spans is never
    this check's case — redemption and citability judge
    it first, and a cited answer has taken the form the
    ask requested. Returns a refusal dict, or None."""
    global _BOUNCED
    if not isinstance(text, str) or not text.strip():
        return None
    if text.strip().startswith("TOOL:"):
        return None  # call-shaped: check_call_shaped's case
    if _live_turn() is None:
        return None
    import foreman
    import relay

    if relay.find_tickets(text):
        return None
    card = foreman._CARDS[-1] if foreman._CARDS else None
    if card is not None and card.get("kind") == "census":
        # The naming test subsumes the floor here: a
        # reply the completeness leg passed on a change
        # headline named a headline file, hence a card
        # value — and the first-survey branch's other
        # pass (the word "first" alone) is no answer to
        # a file-designating ask at all.
        if _names_card_value(text):
            return None
    elif card is not None and _floor_speaks(card):
        return None
    elif _names_card_value(text):
        return None
    _BOUNCED = {"card_line": _TURN["card_line"], "form": "prose"}
    return _refusal("foreman_manifest", REASON_PROSE)


if __name__ == "__main__":
    print("Form Guard: classify_turn / check_call / "
          "check_call_shaped / check_prose — see "
          "FORM_MISMATCH.md.")
