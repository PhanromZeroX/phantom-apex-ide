"""Phantom City Copy-Lock at generation time, for prose —
the pen itself is constrained to this turn's citable
deposits.

The call path has been constrained since Round 52
(copylock.py): inside a ⟦…⟧ span, decoding may only walk
a real deposit's path through the byte trie, so a call can
never carry an invented ticket. Prose had no such
constraint at generation time. The prose Copy-Lock
(copylock_prose.py) judges a finished reply and bounces a
bad citation — but it judges AFTER the words exist, and
the Round 61 exam priced that gap exactly: shown a card
with several deposits, the brain cited the shape perfectly
and mutated the names by one word (⟦together-wrong⟧
answered as ⟦together-clock⟧); citable citations 1/8,
fabricated citations 11, and the citable-list retry —
purpose-built to hand him the exact names — was obeyed
0 times out of 6. A bounce can refuse an invented name;
it cannot make the pen write a real one.

Kaream's order (2026-12-06): "Find a solution and start
training." This module is the structural half of that
solution — the standing question carried since the R60
report, answered: constrain GENERATION itself. It is
purely additive, under Ticket-Everything's binding
condition: the transmission does not change. The doorway,
the redemption, the citable check, the retry — all exactly
as they were. What is added is a lock on the pen for the
turns whose replies walk the prose doorway.

How it works
------------
The gate is the call lock's own machine — the byte trie
and two-mode automaton of copylock.CopyLock — built over
a SMALLER set: not every deposit the Relay holds, but
exactly the deposits this turn offers for citation, the
same set copylock_prose.citable_codes() computes (the
presented cards' deposits, the turn desk's deposits, an
open ambiguity's candidates). During a prose generation:

  * OUTSIDE a span the mask is the identity — every token
    passes — except a token that would itself OPEN a span:
    such a token is allowed only if the span it opens can
    still complete as a citable deposit.
  * INSIDE a span the only allowed tokens are those whose
    bytes keep the partial span on a citable deposit's
    path. The span can therefore only ever close as one
    of this turn's citable deposits — a mutation is not
    unlikely, it is unreachable: at the fork where
    ⟦together-wrong⟧ and the invented ⟦together-clock⟧
    diverge, the byte that leaves the citable path is
    masked to -inf before the draw.
  * When the citable set is EMPTY, no span can open at
    all: the opening bracket's final byte is forbidden,
    so a prose reply on a deposit-less turn is generated
    span-free by construction.
  * Special tokens are masked inside a span, so a reply
    cannot end mid-ticket either.

The guarantee, stated exactly: in any prose text
generated under this gate, every complete ⟦...⟧ span is
byte-equal to one of the turn's citable deposits. The
fabricated-citation class — invented names, one-word
mutations, real-but-foreign deposits — is deleted at the
pen, not bounced at the door. What the gate does NOT do,
stated as plainly: it cannot make the brain choose the
RIGHT citable deposit. A citable-but-wrong citation still
reaches the doorway, where redemption, the manifest
check, and the Choice Guard judge it exactly as today —
a wrong choice bounces; it never ships as an invention.
And outside spans the gate is no constraint at all: a
prose generation that never attempts a span is
token-for-token the unlocked generation (the mask is the
identity on every token such a reply can pick).

Where it hooks in
-----------------
The hub classifies a turn by its doorway: a reply judged
by hub.check_reply walks the PROSE doorway; a call walks
call_tool. Generation itself lives with the caller (the
exam harness's plain ask() for prose turns, its
desk_generate() for call turns), so the gate is engaged
by the same decision that routes the reply to
check_reply: prose generation calls generate_prose()
below — the drop-in counterpart of the call path's
CopyLock.from_relay + generate_locked — and call
generation keeps the Relay-wide lock it already has.
Tool-call generation is untouched and out of scope: the
call lock already owns it, and this gate never engages
on a call turn.

Frozen brain-facing behaviour: none. This gate never
speaks to the brain — no prompt text, no retry wording,
no new lesson shape. It constrains the pen, not the
lesson. (Design note: COPYLOCK_GENERATION.md.)
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import copylock_prose  # noqa: E402  the citable set (city/copylock_prose.py)
from copylock import CopyLock  # noqa: E402  the byte-trie lock (city/copylock.py)


class ProseCopyLock(CopyLock):
    """A decode-time copy constraint over THIS TURN's
    citable deposits — and no others.

    codes: the bare citable codes, as
    copylock_prose.citable_codes() returns them. When
    codes is None the set is read live from the city's
    books at construction time — build the lock at the
    moment of generation, after the turn's card, desk,
    and any open ambiguity are registered, exactly as
    the prose citable check reads them at the doorway.
    The lock is a snapshot: a fresh one per turn.
    """

    def __init__(self, tokenizer, codes=None):
        if codes is None:
            codes = copylock_prose.citable_codes()
        self.codes = list(codes)
        super().__init__(tokenizer,
                         [f"⟦{code}⟧" for code in self.codes])

    @classmethod
    def from_turn(cls, tokenizer):
        """A gate over the live citable set of the turn
        now being generated."""
        return cls(tokenizer)


def prose_lock(tokenizer):
    """The prose gate for the turn now being generated:
    a ProseCopyLock over the turn's citable deposits."""
    return ProseCopyLock.from_turn(tokenizer)


def generate_prose(model, tokenizer, idx, max_new_tokens,
                   temperature=0.01, top_k=1, eos_id=None):
    """Generate a PROSE reply under the gate.

    The prose counterpart of the call path's
    desk discipline (CopyLock.from_relay +
    generate_locked): the lock is built from the turn's
    citable set at generation time, and the locked
    generation mirrors the model's own greedy generate
    step for step, so a reply that never attempts a span
    reproduces the unlocked reply token for token.
    Returns (idx, lock) — the lock is returned so the
    caller can record the exact citable set the pen was
    constrained to.
    """
    lock = prose_lock(tokenizer)
    out = lock.generate_locked(model, idx, max_new_tokens,
                               temperature=temperature,
                               top_k=top_k, eos_id=eos_id)
    return out, lock


if __name__ == "__main__":
    print("Copy-Lock (generation, prose): ProseCopyLock / "
          "prose_lock / generate_prose — see "
          "COPYLOCK_GENERATION.md.")
