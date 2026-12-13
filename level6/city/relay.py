"""Phantom City Pigeonhole Relay — dangerous strings ride in tickets.

The load-bearing lesson of the Round 49 exam: Phantom's brain copies
short things perfectly and garbles long ones — URLs grow extra
slashes, SQL collapses, digit strings drift. The Relay removes that
whole failure class structurally. A dangerous string (a URL, a
number of 5+ digits, a SQL fragment, a long ID-like token) is
deposited in the Relay's store and replaced, in whatever text
Phantom has to carry, by a short ticket: ⟦XXXX⟧ — four characters
from an unambiguous alphabet (no 0/O/1/I/l, so a ticket can never be
misread or mistyped into a different ticket). The hub swaps tickets
back to the byte-exact originals at dispatch time; Phantom only ever
has to carry the ticket.

    deposit_text("fetch https://example.com/a/very/long/path")
        -> ("fetch ⟦K7QX⟧", {"K7QX": "https://example.com/a/..."})
    resolve_text("fetch ⟦K7QX⟧") -> the original text, byte-exact

Tickets live 24 hours (TTL_SECONDS); an expired ticket resolves as
unknown. unknown_tickets() lists ticket-shaped tokens the store does
not hold, so the hub can refuse a call carrying an invented ticket
instead of guessing at it.

The store backend is a small class (FileTicketStore) behind a plain
function API, so an Upstash-backed store can replace the file store
later without touching callers. The FILE store is the shipped
default — this module makes no network calls and no live Redis
connection exists today; nothing here pretends otherwise.

Two side desks share the module:
  * a result cache (relay_cache.json): cache_put/cache_get keyed by
    sha256 of tool + canonical JSON args, each entry with its own
    TTL — repeat calls to a workshop can be answered from the desk
    instead of spending a metered call.
  * scratch slips: slip_put/slip_get pin a label to a ticket for the
    length of a working session ("the long URL" -> its ticket).

Installment 3 (2026-12-04) adds WORD TICKETS: ⟦word-word⟧. The
Round 51 exam diagnostics located the code-ticket failure exactly:
each code letter is one clean token, but the brain re-emits UNSEEN
letter sequences out of order — it recites memorized codes, it does
not copy new ones. Common English words are the opposite case:
whole single tokens the brain reproduces reliably. So new deposits
mint word tickets by default (deposit_value's form="word"); the
4-character codes remain fully supported — old deposits resolve,
expire, and refuse exactly as before, and form="code" still mints
them. WORD_LIST below is derived from the v2 tokenizer's own vocab
(the derivation is written down in RESULT_VOICE_FORMAT.md and every
word is re-verified against the live tokenizer by test_relay_words).
"""

import hashlib
import json
import random
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE_PATH = HERE / "relay_store.json"
CACHE_PATH = HERE / "relay_cache.json"

TTL_SECONDS = 24 * 60 * 60  # a ticket lives one day

# Unambiguous alphabet: no 0/O (look alike), no 1/I/l (look alike).
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# A ticket is EITHER a 4-character code (⟦K7QX⟧) OR a word pair
# (⟦river-stone⟧). One regex recognises both shapes; the store —
# never the shape — decides whether a ticket is real.
CODE_TICKET_RE = re.compile(r"⟦([A-HJKMNP-Z2-9]{4})⟧")
WORD_TICKET_RE = re.compile(r"⟦([a-z]+-[a-z]+)⟧")
TICKET_RE = re.compile(r"⟦([A-HJKMNP-Z2-9]{4}|[a-z]+-[a-z]+)⟧")


def is_word_ticket(code):
    """True when a bare ticket body (no brackets) is a word pair."""
    return isinstance(code, str) and WORD_TICKET_RE.fullmatch(f"⟦{code}⟧") is not None


# The word-ticket word list: 392 common English words, each one a
# SINGLE token of the v2 tokenizer — standalone and in both slots of
# the ticket frame ⟦word-word⟧ — and no two within Damerau distance
# 1 of each other (no plurals, no one-letter neighbours, no swapped-
# letter pairs like form/from). Derivation: RESULT_VOICE_FORMAT.md.
WORD_LIST = (
    "act", "action", "after", "afternoon", "again", "all",
    "allowed", "alpha", "and", "animation", "answer", "anxious",
    "anything", "app", "are", "ask", "back", "backlog",
    "backup", "bar", "bash", "beaten", "beats", "bed",
    "been", "beginner", "belong", "better", "between", "big",
    "board", "boolean", "bored", "boredom", "both", "box",
    "boyfriend", "break", "breath", "brief", "build", "buy",
    "calculator", "calendar", "camera", "can", "cancel", "channel",
    "character", "chart", "check", "chromatic", "clock", "color",
    "com", "coming", "command", "complete", "computer", "condition",
    "confetti", "config", "contain", "count", "countdown", "covers",
    "cross", "crossover", "current", "dangerous", "data", "dawn",
    "day", "dec", "demo", "design", "diary", "did",
    "diff", "direction", "directly", "disc", "display", "doing",
    "door", "doublenotetrail", "download", "draft", "drain", "draw",
    "drill", "drop", "drum", "each", "easing", "echo",
    "effect", "email", "emojis", "endpoint", "energy", "engine",
    "enter", "entertain", "error", "evening", "event", "every",
    "everything", "exact", "exactly", "exist", "explain", "fail",
    "feel", "fetch", "file", "final", "finish", "finished",
    "first", "flash", "flip", "folder", "follow", "for",
    "fri", "friend", "from", "full", "function", "funny",
    "get", "ghost", "give", "glad", "goal", "good",
    "grab", "graffiti", "great", "greeting", "grow", "guess",
    "guitar", "half", "happen", "happy", "hard", "harder",
    "have", "health", "hear", "heavy", "hello", "help",
    "here", "high", "hilarious", "himself", "hit", "hold",
    "home", "honest", "hour", "how", "icon", "idea",
    "incoming", "index", "intro", "item", "itself", "job",
    "joke", "journal", "json", "kaream", "keep", "keeping",
    "key", "keyboard", "kind", "know", "label", "later",
    "laugh", "laughing", "law", "learn", "learning", "lesson",
    "level", "like", "list", "listen", "local", "log",
    "look", "loud", "love", "lua", "lunch", "mat",
    "match", "mean", "merch", "miss", "mod", "model",
    "moment", "morning", "most", "music", "name", "need",
    "nervous", "never", "new", "nine", "noon", "not",
    "notes", "nothing", "number", "off", "often", "ogg",
    "okay", "one", "only", "open", "opponent", "order",
    "original", "other", "out", "outro", "over", "own",
    "pair", "part", "pass", "path", "pattern", "per",
    "perform", "person", "phantom", "pick", "pitch", "place",
    "plain", "player", "plays", "please", "poem", "program",
    "push", "python", "question", "quick", "ram", "rate",
    "reaction", "read", "record", "recur", "remember", "reminder",
    "remix", "reply", "repo", "report", "request", "response",
    "rest", "result", "return", "reveal", "review", "right",
    "river", "roll", "rough", "rule", "run", "running",
    "sandbox", "says", "score", "screen", "scripts", "section",
    "self", "send", "server", "seven", "shader", "sheet",
    "short", "should", "side", "sign", "singing", "six",
    "small", "something", "song", "spell", "spin", "stage",
    "stand", "start", "stay", "step", "sto", "story",
    "strum", "style", "sum", "system", "table", "tag",
    "take", "talk", "tell", "ten", "terminal", "text",
    "than", "the", "their", "things", "think", "this",
    "thousand", "three", "through", "time", "today", "todo",
    "together", "token", "tomorrow", "tonight", "tool", "top",
    "touch", "track", "trail", "travel", "trigger", "truth",
    "try", "turn", "tween", "two", "under", "until",
    "upload", "use", "usually", "verse", "video", "view",
    "wait", "warm", "waveform", "weather", "web", "website",
    "week", "what", "when", "whether", "which", "who",
    "whole", "will", "win", "window", "with", "words",
    "work", "would", "written", "wrong", "you", "yourself",
    "zero", "zoom",
)

# What counts as dangerous — a string the brain should never copy.
_URL_RE = r"https?://\S+"
_SQL_RE = (r"\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|DROP\s+TABLE|"
           r"CREATE\s+TABLE)\b[^\n;]*")
_BIG_NUMBER_RE = r"\d{5,}(?:\.\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?"
_ID_TOKEN_RE = r"(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{20,}"
DANGEROUS_RE = re.compile(
    f"(?P<url>{_URL_RE})|(?P<sql>{_SQL_RE})|"
    f"(?P<num>{_BIG_NUMBER_RE})|(?P<ident>{_ID_TOKEN_RE})"
)
_URL_TRAILING = ".,;:!?)]}'\""


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def find_tickets(text):
    """Every ticket-shaped token in a text, in order of appearance."""
    if not isinstance(text, str):
        return []
    return TICKET_RE.findall(text)


# ------------------------------------------------------------ the store

class FileTicketStore:
    """JSON-file ticket store (relay_store.json in the city dir).

    Shape: {"about": ..., "tickets": {code: {"value", "created_at",
    "expires_at"}}, "slips": {label: code}}. Expired tickets are
    treated as absent everywhere and pruned on the next save.
    """

    def __init__(self, path=None):
        # path=None means "the module's STORE_PATH, read at call
        # time" — so tests can repoint the module constant, exactly
        # like the treasury's LEDGER_PATH.
        self._path = path

    @property
    def path(self):
        return Path(self._path) if self._path is not None else STORE_PATH

    def _load(self):
        if not self.path.exists():
            return {"about": "Pigeonhole Relay store: ticket -> the "
                             "dangerous string it carries, plus "
                             "scratch slips.", "tickets": {}, "slips": {}}
        data = json.loads(self.path.read_text())
        data.setdefault("tickets", {})
        data.setdefault("slips", {})
        return data

    def _save(self, data):
        data["tickets"] = {
            code: rec for code, rec in data["tickets"].items()
            if not self._expired(rec)
        }
        self.path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")

    @staticmethod
    def _expired(record):
        try:
            return datetime.fromisoformat(record["expires_at"]) <= _now()
        except (KeyError, ValueError):
            return True

    def lookup(self, code):
        """The live record for a ticket code, or None."""
        record = self._load()["tickets"].get(code)
        if record is None or self._expired(record):
            return None
        return record

    def find_by_value(self, value):
        """The live ticket code already carrying this value, or None."""
        for code, record in self._load()["tickets"].items():
            if record.get("value") == value and not self._expired(record):
                return code
        return None

    def mint(self, value, form="word"):
        """Store a value under a fresh ticket; returns its body.

        form="word" (the Installment 3 default) draws two DISTINCT
        words from WORD_LIST; a pair already holding a live deposit
        is re-drawn, never shared. form="code" draws a 4-character
        code from ALPHABET, as the Relay always has. Either way the
        store key is the bare ticket body ("river-stone" / "K7QX")
        and a value already deposited returns its existing ticket,
        whatever form that ticket took.
        """
        existing = self.find_by_value(value)
        if existing is not None:
            return existing
        data = self._load()
        while True:
            if form == "word":
                first = random.choice(WORD_LIST)
                second = random.choice(WORD_LIST)
                if first == second:
                    continue
                code = f"{first}-{second}"
            elif form == "code":
                code = "".join(random.choice(ALPHABET) for _ in range(4))
            else:
                raise ValueError(f"unknown ticket form: {form!r}")
            if code not in data["tickets"]:
                break
        created = _now()
        data["tickets"][code] = {
            "value": value,
            "created_at": _iso(created),
            "expires_at": _iso(created + timedelta(seconds=TTL_SECONDS)),
        }
        self._save(data)
        return code

    def get_slip(self, label):
        return self._load()["slips"].get(label)

    def put_slip(self, label, code):
        data = self._load()
        data["slips"][label] = code
        self._save(data)


_STORE = FileTicketStore()


# ------------------------------------------------------------- the desk

def deposit_value(value, form="word"):
    """Deposit one string; returns its ticket (⟦word-word⟧ form by
    default, ⟦XXXX⟧ with form="code").

    Depositing the same live value twice returns the same ticket —
    one string, one pigeonhole, whatever form it was minted in.
    """
    code = _STORE.mint(str(value), form=form)
    return f"⟦{code}⟧"


def deposit_text(text):
    """Replace every dangerous string in a text with a ticket.

    Returns (ticketed_text, {ticket_code: original}). The mapping
    uses the bare 4-character codes as keys.
    """
    if not isinstance(text, str):
        return text, {}
    spans = []
    for match in DANGEROUS_RE.finditer(text):
        value = match.group(0)
        start, end = match.start(), match.end()
        if match.lastgroup == "url":
            trimmed = value.rstrip(_URL_TRAILING)
            end -= len(value) - len(trimmed)
            value = trimmed
        if value:
            spans.append((start, end, value))
    mapping = {}
    out = text
    for start, end, value in reversed(spans):
        ticket = deposit_value(value)
        code = ticket[1:-1]
        mapping[code] = value
        out = out[:start] + ticket + out[end:]
    return out, mapping


def resolve_text(text):
    """Swap every known ticket in a text back to its byte-exact value.

    Unknown (or expired) tickets are left exactly as they are — the
    Relay never guesses.
    """
    if not isinstance(text, str):
        return text

    def swap(match):
        record = _STORE.lookup(match.group(1))
        return record["value"] if record is not None else match.group(0)

    return TICKET_RE.sub(swap, text)


def unknown_tickets(text):
    """Ticket-shaped tokens in a text that the store does not hold.

    Bare ticket bodies (4-character codes or word pairs),
    deduplicated, in order of appearance.
    The hub refuses calls carrying any of these: an invented ticket
    is a string nobody deposited, and resolving it would be a guess.
    """
    unknown = []
    for code in find_tickets(text):
        if code not in unknown and _STORE.lookup(code) is None:
            unknown.append(code)
    return unknown


def active_tickets():
    """The full ⟦...⟧ strings of every live deposit, sorted.

    The enumeration the Copy-Lock (copylock.py) builds its trie
    from, and the one the hub's unknown-ticket refusal consults
    when it names the deposit a call could have meant. Expired
    deposits are absent, exactly as lookup() treats them.
    """
    data = _STORE._load()
    return sorted(
        f"⟦{code}⟧" for code, record in data["tickets"].items()
        if not FileTicketStore._expired(record)
    )


# --------------------------------------------------------- scratch slips

def slip_put(label, ticket):
    """Pin a label to a ticket for the working session.

    Accepts the ticket in ⟦XXXX⟧ form or as a bare code.
    """
    code = ticket[1:-1] if TICKET_RE.fullmatch(ticket or "") else ticket
    _STORE.put_slip(label, code)
    return {"ok": True, "label": label, "ticket": f"⟦{code}⟧"}


def slip_get(label):
    """The ticket pinned to a label (⟦XXXX⟧ form), or None."""
    code = _STORE.get_slip(label)
    return f"⟦{code}⟧" if code is not None else None


# ---------------------------------------------------------- result cache

def _cache_key(tool, args_dict):
    canonical = json.dumps(args_dict or {}, sort_keys=True, default=str)
    return hashlib.sha256(f"{tool}\n{canonical}".encode()).hexdigest()


def _load_cache():
    if not CACHE_PATH.exists():
        return {"about": "Pigeonhole Relay result cache: sha256(tool + "
                         "canonical args) -> result, each with its "
                         "own TTL.", "entries": {}}
    data = json.loads(CACHE_PATH.read_text())
    data.setdefault("entries", {})
    return data


def _save_cache(data):
    CACHE_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def cache_put(tool, args_dict, result, ttl_seconds):
    """Cache one tool result under its (tool, args) key for ttl_seconds."""
    data = _load_cache()
    data["entries"][_cache_key(tool, args_dict)] = {
        "tool": tool,
        "args": args_dict or {},
        "result": result,
        "stored_at": time.time(),
        "ttl": ttl_seconds,
    }
    _save_cache(data)
    return {"ok": True, "tool": tool, "ttl": ttl_seconds}


def cache_get(tool, args_dict):
    """(result, age_seconds) for a live cache entry, or None.

    An entry past its TTL is a miss (and is dropped on the next
    cache write) — a stale answer is worse than an honest miss.
    """
    entry = _load_cache()["entries"].get(_cache_key(tool, args_dict))
    if entry is None:
        return None
    age = time.time() - float(entry["stored_at"])
    if age > float(entry["ttl"]):
        return None
    return entry["result"], age


if __name__ == "__main__":
    ticketed, mapping = deposit_text(
        "fetch https://example.com/some/long/path and compute 123456 + 7")
    print(ticketed)
    print(mapping)
    print(resolve_text(ticketed))
    print("unknown:", unknown_tickets("pay ⟦QQQQ⟧ now"))
