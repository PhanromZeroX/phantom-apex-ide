"""Phantom City Copy-Lock — the brain cannot emit a ticket that is not real.

The Round 52 exam proved the failure precisely: Phantom does not
COPY strings from his prompt, he recites string KINDS from memory.
Shown a fresh word ticket ⟦good-better⟧ he answered ⟦self-one⟧ —
right shape, wrong string, every time (word-ticket integrity
2/24, carrying 0/22, while memorised strings stayed perfect).
More teaching volume was ruled out as the cure. The Copy-Lock
moves the burden off the brain entirely: it constrains DECODING,
so a substituted ticket is not unlikely — it is impossible.

How it works
------------
The lock is built over the Relay's ACTIVE deposits (the full
⟦...⟧ strings, word tickets and legacy codes alike) as a trie
over BYTES. Generation walks a two-mode automaton alongside the
model:

  OUTSIDE a span the mask is the identity — every token passes —
  except a token that would itself OPEN a ticket span: such a
  token is allowed only if the span it opens can still complete
  as a real deposit. (That one strengthening is what makes the
  guarantee hold by construction; without it a token could open
  a span the lock would then have to let fail.)

  INSIDE a span (the opening ⟦ has been emitted) the only allowed
  tokens are those whose bytes keep the partial span on at least
  one deposit's path through the trie. The span can therefore
  only ever close as a complete, real deposit: the closing ⟧ is
  reachable solely as the last bytes of a deposited ticket.
  Special tokens (pad/unk/eos) are masked inside a span, so a
  reply cannot end mid-ticket either.

The automaton consumes token BYTES (the tokenizer's token_bytes),
one byte at a time, so it is indifferent to how the tokenizer
segments a ticket — whole words, single letters, three byte
tokens per bracket, or a merged token straddling the bracket all
walk the same trie. Allowed-token sets are computed per automaton
state and cached; the outside-span state is computed once.

The guarantee, stated exactly: in any text generated under the
lock, every complete ⟦...⟧ span is byte-equal to one of the
deposits the lock was built from. The lock is a snapshot — build
a fresh one when the deposit set changes. What the lock does NOT
do: it cannot help a string that was never deposited (that is
what the Gate's auto-deposit, hub.prepare_turn, is for), and it
does not stop the brain from choosing the WRONG real deposit
when several are live — it only makes invented ones impossible.

generate_locked() mirrors the exam harness's generation exactly
(model.generate with temperature/top_k, the mask applied to the
logits BEFORE the top-k filter, like an HF logits processor), so
locking a prompt whose reply never opens a span reproduces the
unlocked reply token for token.
"""

import sys
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import relay  # noqa: E402  the Pigeonhole Relay (city/relay.py)

OPEN = "⟦".encode("utf-8")    # b'\xe2\x9f\xa6' — three byte tokens
CLOSE = "⟧".encode("utf-8")   # b'\xe2\x9f\xa7'


class CopyLock:
    """A decode-time copy constraint over a fixed set of tickets.

    tickets: the full ⟦...⟧ strings of the deposits to protect
    (bare codes are NOT accepted — the span text is what the model
    emits, brackets included). Build one from the live Relay with
    CopyLock.from_relay(tokenizer).
    """

    def __init__(self, tokenizer, tickets):
        self.tok = tokenizer
        self.tickets = sorted(set(tickets))
        for ticket in self.tickets:
            if relay.TICKET_RE.fullmatch(ticket or "") is None:
                raise ValueError(f"not a ticket: {ticket!r}")
        # The byte trie: _nodes[i] maps a byte to the next node;
        # _terminal holds the nodes at which a deposit ends.
        self._nodes = [{}]
        self._terminal = set()
        for ticket in self.tickets:
            node = 0
            for byte in ticket.encode("utf-8"):
                nxt = self._nodes[node].get(byte)
                if nxt is None:
                    nxt = len(self._nodes)
                    self._nodes[node][byte] = nxt
                    self._nodes.append({})
                node = nxt
            self._terminal.add(node)
        # The node every span enters on: the trie node the opening
        # bracket's bytes lead to from the root (shared by all
        # deposits — they all open with ⟦). With no deposits there
        # is no such node, and _advance_out forbids the bracket's
        # final byte instead: no span can ever open.
        self._open_node = None
        if self.tickets:
            self._open_node = 0
            for byte in OPEN:
                self._open_node = self._nodes[self._open_node][byte]
        self._allowed_cache = {}

    @classmethod
    def from_relay(cls, tokenizer):
        """A lock over the Relay's currently active deposits."""
        return cls(tokenizer, relay.active_tickets())

    # ------------------------------------------------- the automaton
    # A state is (node, pend): node >= 0 means INSIDE a span, at
    # that trie node; node == -1 means OUTSIDE, with pend holding
    # the trailing bytes (0-2) that form a proper prefix of the
    # opening bracket — a span may be half-opened at a token edge.

    def initial_state(self):
        return (-1, b"")

    def _advance_out(self, pend, byte):
        cand = pend + bytes((byte,))
        if cand == OPEN:
            if self._open_node is None:
                return None
            return (self._open_node, b"")
        if OPEN.startswith(cand):
            return (-1, cand)
        for length in (2, 1):
            suffix = cand[-length:]
            if len(suffix) == length and OPEN.startswith(suffix):
                return (-1, suffix)
        return (-1, b"")

    def _advance(self, state, byte):
        node, pend = state
        if node < 0:
            return self._advance_out(pend, byte)
        nxt = self._nodes[node].get(byte)
        if nxt is None:
            return None
        if nxt in self._terminal:
            # A deposit ends exactly here; the rest of the token
            # (if any) is outside-span text. A ticket body can
            # never contain the closing bracket, so a terminal
            # node has no continuations to lose.
            return (-1, b"")
        return (nxt, b"")

    def advance_token(self, state, token_id):
        """The state after emitting token_id, or None if the lock
        forbids that token from state."""
        token_bytes = self.tok.token_bytes[token_id]
        if token_bytes is None:  # a special: pad / unk / eos
            return state if state[0] < 0 else None
        for byte in token_bytes:
            state = self._advance(state, byte)
            if state is None:
                return None
        return state

    # -------------------------------------------------------- the mask

    def allowed_ids(self, state):
        """The frozenset of token ids the lock allows from state."""
        cached = self._allowed_cache.get(state)
        if cached is not None:
            return cached
        allowed = frozenset(
            token_id for token_id in range(len(self.tok.token_bytes))
            if self.advance_token(state, token_id) is not None
        )
        self._allowed_cache[state] = allowed
        return allowed

    def apply_mask(self, logits, state):
        """logits with every forbidden token set to -inf.

        A logits processor: apply to the next-token logits BEFORE
        any temperature/top-k filtering, exactly where HF-style
        processors sit. Outside a span (and not opening one) the
        mask is the identity for all ordinary tokens.
        """
        allowed = self.allowed_ids(state)
        if len(allowed) == len(self.tok.token_bytes):
            return logits
        mask = torch.full_like(logits, float("-inf"))
        index = torch.tensor(
            sorted(allowed), dtype=torch.long, device=logits.device)
        mask[..., index] = 0.0
        return logits + mask

    # ---------------------------------------------------- generation

    def generate_locked(self, model, idx, max_new_tokens,
                        temperature=0.01, top_k=1, eos_id=None):
        """model.generate with the lock on the logits.

        Mirrors PurplePhantomMoE.generate step for step — same
        window, same temperature division, same top-k filter,
        same multinomial draw — with apply_mask inserted before
        the top-k filter. Greedy settings (top_k=1) therefore
        reproduce the unlocked reply exactly on any prompt whose
        reply never opens a ticket span.
        """
        model.eval()
        state = self.initial_state()
        for _ in range(max_new_tokens):
            window = idx[:, -model.cfg.max_len:]
            logits, _ = model(window)
            next_logits = logits[:, -1, :] / max(temperature, 1e-5)
            next_logits = self.apply_mask(next_logits, state)
            if top_k is not None and top_k > 0:
                values, _ = torch.topk(
                    next_logits, min(top_k, next_logits.size(-1)))
                next_logits[next_logits < values[:, [-1]]] = float("-inf")
            probs = torch.softmax(next_logits, dim=-1)
            next_id = torch.multinomial(probs, num_samples=1)
            idx = torch.cat([idx, next_id], dim=1)
            token_id = int(next_id.item())
            state = self.advance_token(state, token_id)
            assert state is not None, "the lock let a forbidden token through"
            if eos_id is not None and token_id == eos_id:
                break
        return idx


if __name__ == "__main__":
    print("Copy-Lock: build with CopyLock.from_relay(tokenizer) "
          "or CopyLock(tokenizer, [tickets]).")
