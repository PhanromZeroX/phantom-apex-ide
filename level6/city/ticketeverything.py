"""Phantom City Ticket-Everything — no value rides in raw words.

The Round 59 exam named the city's last raw road. Whatever a
Relay ticket carried arrived byte-exact (deposit controls,
slips, two-ticket desks); whatever a value had to travel in
the brain's own words — a fresh URL in an ask, a code quoted
in prose, a card's claim, a clarification's candidates — was
not recited any more (Rule 1's switching data killed that)
but FABRICATED: plausible strings manufactured from fragments,
in well-formed calls no guard could see (COPY59: 0/33 exact,
16 shipped wrong; prose-bounce recovery 0/5; clarification
designations 0/3 for the fourth straight round).

Kaream's ruling (2026-12-05): finish the loading rule. The
transmission does not change — the gate order, the Relay, the
Copy-Lock, the Choice Guard, the Foreman all stay exactly as
they are. What changes is only which cargo rides loose. Three
additive pieces, all in this module and its two call sites:

  1. DEPOSIT-BY-DEFAULT (hub.prepare_turn): the turn-prep
     passes the hub already ran (the Relay's dangerous set,
     quoted spans, emails, paths, quoted numerals) are joined
     by the two classes that still leaked — bare mixed codes
     (ZW2F59VG) and bare filenames (roster.md) — so an incoming
     ask's string-like values are deposited before the brain
     sees the turn, whatever shape they arrived in. Bracketed
     [result ...] lines are the hub's own voice, not user
     cargo: the new passes never reach inside them.

  2. PRESENTATION DEPOSITS (hub.call_tool + foreman's card
     registry): when the hub presents a card whose values the
     reply must quote — a census card's file names, a Window
     card's claim and stamp, a Catalogue card's topic, an
     ambiguous result's candidate values — those values are
     deposited at presentation time and the deposit line
     ("the file flour.json rides as ⟦…⟧; …") is attached to
     the result, so the brain can cite values by ticket
     instead of re-typing them.

  3. PROSE REDEMPTION (hub.check_reply): an outgoing prose
     reply carrying ticket spans is redeemed at the doorway —
     every span swapped for its byte-exact deposit — and the
     Foreman's manifest check then judges the REDEEMED text
     against the presented card. A span the Relay does not
     hold cannot redeem: it bounces as an unredeemed ticket
     instead of shipping. A fabricated value has no ticket,
     so fabrication has no road through prose any more; the
     delivered text is the redeemed text.

What this does NOT do (the honest edges, also in
TICKETEVERYTHING.md): the brain must still CHOOSE the right
ticket — that is the Choice Guard's country, and a wrong real
ticket redeems to a wrong real value the manifest check then
judges like any other wrong claim. Tool selection is
untouched. And a value nobody presented (a substring the ask
invents, a slice of a string) has no deposit to ride — the
deposit set is exactly the values the turn and the cards
actually carried.
"""

import re

import relay

# ------------------------------------------------- turn deposits

# A bare mixed code: 6–19 characters, letters and digits, at
# least one UPPERCASE letter and one digit (ZW2F59VG, 9A9N54RQ).
# The Relay's dangerous set already takes 20+ mixed tokens and
# 5+ digit runs; quoted codes are taken by hub's quoted pass.
# Lowercase-bearing tokens are prose words and identifiers —
# they are never deposited here.
_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?=[A-Z0-9]{6,19}(?![A-Za-z0-9_-]))"
    r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{6,19}"
    r"(?![A-Za-z0-9_-])")

# A bare filename: a word with a file extension, not part of a
# path (hub's path pass takes those) and not an email domain.
_FILENAME_RE = re.compile(
    r"(?<![\w@./-])[\w-]+\."
    r"(?:txt|md|json|lua|png|jpe?g|csv|py|html|ogg|wav|zip)\b")

# The hub's own presentation lines: bracketed result blocks.
# Their contents are hub-rendered text the Foreman parses back;
# depositing inside them would corrupt the card.
_RESULT_LINE_RE = re.compile(r"\[result [^\n]*")


def _protected_ranges(text):
    return [(m.start(), m.end())
            for m in _RESULT_LINE_RE.finditer(text)]


def _deposit_pass(text, pattern, mapping, protected):
    """Deposit every match of pattern outside the protected
    ranges (and outside existing ticket spans), right to
    left; records mapping like hub's own passes."""
    spans = []
    for match in pattern.finditer(text):
        start, end = match.start(), match.end()
        value = match.group(0)
        if not value or "⟦" in value:
            continue
        if any(start < p_end and end > p_start
               for p_start, p_end in protected):
            continue
        spans.append((start, end, value))
    for start, end, value in reversed(spans):
        ticket = relay.deposit_value(value)
        mapping[ticket[1:-1]] = value
        text = text[:start] + ticket + text[end:]
    return text


def deposit_turn_values(text, mapping):
    """The Ticket-Everything turn passes (hub.prepare_turn
    calls this after its own): bare mixed codes and bare
    filenames in a raw user turn are deposited, so the turn
    the brain sees carries tickets for them too. Text with
    neither comes back unchanged."""
    if not isinstance(text, str) or not text:
        return text
    protected = _protected_ranges(text)
    text = _deposit_pass(text, _CODE_RE, mapping, protected)
    protected = _protected_ranges(text)
    text = _deposit_pass(text, _FILENAME_RE, mapping, protected)
    return text


# -------------------------------------------- presentation deposits

def card_values(card):
    """The (label, value) pairs a presented card asks a reply
    to quote, by card kind — the Foreman's normalised card
    shape (foreman.note_presented*). Census: every entry name
    and gone name (the names prose must get byte-right).
    Window: the note's claim, then its stamp. Catalogue: the
    topic (the noun a verdict reply must name — the R59
    catalogue failure was exactly that noun, garbled). The
    Inspector's verdict words are hub vocabulary, not cargo:
    no deposits."""
    if not isinstance(card, dict):
        return []
    kind = card.get("kind")
    out = []
    if kind == "census":
        for entry in card.get("entries") or []:
            name = entry.get("name")
            if name:
                out.append((f"the file {name}", name))
        for name in card.get("gone") or []:
            out.append((f"the file {name}", name))
    elif kind == "window":
        claim = (card.get("claim") or "").strip()
        if claim:
            out.append(("the note's words", claim))
        stamp = (card.get("stamp") or "").strip()
        if stamp:
            out.append(("the note's stamp", stamp))
    elif kind == "catalogue":
        topic = (card.get("topic") or "").strip()
        if topic:
            out.append((f"the topic {topic}", topic))
    return out


def _deposit_line(pairs):
    """Render (label, value) pairs as the deposit line the
    driver appends to the brain's prompt — the exam's slip
    form, generalised. Returns (line, [(value, ticket)])."""
    parts = []
    deposited = []
    for label, value in pairs:
        ticket = relay.deposit_value(value)
        deposited.append((value, ticket))
        parts.append(f"{label} rides as {ticket}")
    if not parts:
        return None, []
    return "[deposits: " + "; ".join(parts) + "]", deposited


def card_deposits_line(card):
    """Deposit a presented card's quotable values and render
    the line. Returns the line, or None when the card carries
    nothing a reply must quote."""
    line, _pairs = _deposit_line(card_values(card))
    return line


def candidate_deposits_line(candidates):
    """The deposit line for an ambiguous result's candidates,
    or None when no candidate carries a ticket."""
    parts = [
        f"the value for {cand.get('label') or ''} rides as "
        f"{cand['ticket']}"
        for cand in candidates or []
        if cand.get("ticket")
        and isinstance(cand.get("value"), str) and cand["value"]
    ]
    if not parts:
        return None
    return "[deposits: " + "; ".join(parts) + "]"


# ------------------------------------------------ prose redemption

def redeem_reply(text):
    """Redeem an outgoing prose reply's ticket spans.

    Returns (outcome, payload):
      ("plain", text)     — no ticket spans; the reply is
                            judged exactly as it always was.
      ("redeemed", text)  — every span was a live deposit;
                            payload is the byte-exact text the
                            user receives, and the text the
                            manifest check must judge.
      ("unknown", codes)  — spans the Relay does not hold:
                            an invented ticket in prose, which
                            can never redeem and must not ship.
    """
    if not isinstance(text, str) or not relay.find_tickets(text):
        return "plain", text
    unknown = relay.unknown_tickets(text)
    if unknown:
        return "unknown", unknown
    return "redeemed", relay.resolve_text(text)


if __name__ == "__main__":
    print("Ticket-Everything: deposit_turn_values / "
          "card_deposits_line / redeem_reply — see "
          "TICKETEVERYTHING.md.")
