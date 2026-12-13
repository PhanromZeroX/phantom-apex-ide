"""Phantom City Copy-Lock, extended to prose — a written
answer may only cite this turn's deposits.

The call path has had the lock since Round 52: inside a
⟦…⟧ span, decoding may only walk a real deposit's path,
so a call can never carry an invented ticket. Prose had
no such constraint, and the Round 60 exam priced the
gap: redemption bounced every invented citation (nothing
fabricated shipped), but the retry context never named
the citable set as the only choice, so the brain invented
a fresh span on every retry — 10 cited spans, all
invented, redemption 0, recovery 0/6.

Kaream's ruling (2026-12-05): "use both solutions" — this
structural fix and the R61 teaching round. The binding
condition is Ticket-Everything's: purely additive. The
transmission does not change. What this module adds is
the citable set and the dedicated bounce (design note:
COPYLOCK_PROSE.md, whose retry wording is frozen):

  * citable_codes() — the deposits live for this turn:
    the presented cards' deposit-line tickets, the turn
    desk's deposits, an open ambiguity's candidates.
  * check_citable(text) — the doorway check hub.check_
    reply runs on a prose reply whose spans all redeemed:
    a span naming a real deposit that is NOT citable
    this turn bounces with guard_rule
    "prose_ticket_not_citable" and carries the citable
    list, so the second-chance retry names exactly the
    deposits the retry may cite — nothing else to copy
    wrong.

A span the Relay does not hold at all is not this
module's case: it still bounces as unredeemed_ticket in
hub.check_reply, which enriches that refusal with the
same citable list (and the presented card) so its retry
context is the dedicated one too. A reply with no spans
never reaches this module — the span-free fast path is
byte-identical to what it was.
"""

import relay

RULE = "prose_ticket_not_citable"


def citable_codes():
    """The bare codes a prose reply may cite this turn, in
    presentation order: the presented cards' deposits,
    the turn desk's deposits, an open ambiguity's
    candidates. Read from the city's own books — the
    Foreman's cards, the Choice Guard's desk — never
    from the reply being judged."""
    import choicerguard  # lazy: the city modules load
    import foreman      # beside the hub, not under it

    codes = []

    def add(code):
        if code and code not in codes:
            codes.append(code)

    for card in foreman._CARDS:
        line = card.get("deposits_line")
        if line:
            for code in relay.find_tickets(line):
                add(code)
    desk = choicerguard._DESK
    if desk:
        for dep in desk.get("deposits") or []:
            add(dep.get("code"))
    amb = foreman._AMBIG
    if amb:
        for cand in amb.get("candidates") or []:
            ticket = cand.get("ticket")
            if ticket:
                for code in relay.find_tickets(ticket):
                    add(code)
            else:
                add(cand.get("code"))
    return codes


def citable_text(codes=None):
    """The citable set rendered for a refusal or a retry
    context: the bare tickets, comma-joined — no labels,
    no values, nothing else to copy wrong. An empty set
    renders as the empty string (the retry context's
    no-ticket closing covers that case)."""
    if codes is None:
        codes = citable_codes()
    return ", ".join(f"⟦{code}⟧" for code in codes)


def check_citable(text):
    """Judge a prose reply whose ticket spans all redeemed.

    Returns None when every span names a citable deposit
    (or there are no spans), else the dedicated refusal:
    status foreman_manifest, guard_rule
    prose_ticket_not_citable, the presented card named
    when one is on the table, and the citable list under
    "citable" for the second-chance desk."""
    import foreman  # lazy, as above

    spans = relay.find_tickets(text) if isinstance(text, str) \
        else []
    if not spans:
        return None
    citable = citable_codes()
    bad = [code for code in spans if code not in citable]
    if not bad:
        return None
    refusal = {
        "ok": False,
        "status": "foreman_manifest",
        "guard_rule": RULE,
        "error": (
            "the reply cites ticket(s) "
            + ", ".join(f"⟦{code}⟧" for code in bad)
            + " that this turn does not offer for citation "
            "— in a written answer a ticket may only name "
            "a deposit of this turn (the presented card's "
            "deposits or the desk's), so the reply does "
            "not ship"
        ),
        "citable": citable_text(citable),
    }
    if foreman._CARDS:
        line = foreman._CARDS[-1].get("line")
        if line:
            refusal["presented_card"] = line
    return refusal


if __name__ == "__main__":
    print("Copy-Lock (prose): citable_codes / citable_text / "
          "check_citable — see COPYLOCK_PROSE.md.")
