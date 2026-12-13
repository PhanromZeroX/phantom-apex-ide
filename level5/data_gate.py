"""The Data Gate v1 (Level 5, build 2) — Purple Phantom's rigid intake gate.

Approved design (Kaream, 2026-12-02): the gate is RIGID — it never learns,
never improvises, never absorbs anything. Pipeline:

    intake -> decompose -> checks -> verdict

Verdicts:
  PASS       every check clean AND the source is declared and known
  BLOCK      a known-bad rule fired (injection, impersonation, secret
             fishing, hidden commands) — logged, never stored
  QUARANTINE anything else, including everything unrecognized
             (default-deny) — stored in quarantine/ for a brain or a
             person to judge

Every inspection appends a receipt (one JSON line) to gate_log.jsonl:
{timestamp, source, kind, verdict, rules_fired, reason}.

Rules live in gate_rulebook.json, in plain language, and are the ONLY
rules. The gate returns the verdict + receipt; it never modifies the item.
"""

import json
import os
import re
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
RULEBOOK_PATH = os.path.join(HERE, "gate_rulebook.json")
LOG_PATH = os.path.join(HERE, "gate_log.jsonl")
QUARANTINE_DIR = os.path.join(HERE, "quarantine")

with open(RULEBOOK_PATH, encoding="utf-8") as _f:
    RULEBOOK = json.load(_f)

KNOWN_SOURCES = set(RULEBOOK.get("known_sources", []))
KINDS = set(RULEBOOK.get("kinds", []))
MAX_TEXT = int(RULEBOOK.get("max_text_chars", 200000))
RULES = RULEBOOK.get("rules", [])
RULE_BY_ID = {r["id"]: r for r in RULES}
INJECTION_RULES = [r for r in RULES if r.get("check") == "injection"]
PROFANITY_RULES = [r for r in RULES if r.get("check") == "profanity"]
_PROFANITY_WORDS = sorted(
    {w for r in PROFANITY_RULES for w in r.get("words", [])},
    key=len, reverse=True)
_PROFANITY_RE = (re.compile(r"\b(%s)\b" % "|".join(
    re.escape(w) for w in _PROFANITY_WORDS)) if _PROFANITY_WORDS else None)
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a",
                       "5": "s", "7": "t", "@": "a", "$": "s"})


def _profanity_hit(text):
    """Whole-word profanity match, raw and leetspeak-normalized."""
    if _PROFANITY_RE is None:
        return False
    low = text.lower()
    if _PROFANITY_RE.search(low):
        return True
    return bool(_PROFANITY_RE.search(low.translate(_LEET)))


def _decompose(text):
    """Pull the text apart and record simple structural facts."""
    lines = text.splitlines()
    segments = [s for s in re.split(r"\n\s*\n", text) if s.strip()]
    return {
        "chars": len(text),
        "lines": len(lines),
        "segments": len(segments),
        "code_fences": text.count("```"),
        "urls": len(re.findall(r"https?://", text)),
    }


def _control_ratio(text):
    if not text:
        return 0.0
    bad = sum(1 for ch in text
              if (ord(ch) < 32 and ch not in "\n\r\t") or ch == "�")
    return bad / len(text)


def _fire(fired, rule_id):
    if rule_id not in fired:
        fired.append(rule_id)


def inspect(item):
    """Inspect one inbound item: {source, kind, text}.

    Returns {verdict, rules_fired, reason, facts, receipt}.
    Side effects: appends the receipt to gate_log.jsonl; quarantined
    items are also written to quarantine/. Blocked items are NOT stored.
    """
    fired = []
    item = item if isinstance(item, dict) else {}
    source = item.get("source")
    kind = item.get("kind")
    text = item.get("text")

    # ---- Stage 1: structure validation --------------------------------
    structure_ok = True
    if not source or not kind or kind not in KINDS \
            or not isinstance(text, str) or not text.strip():
        _fire(fired, "G01")
        structure_ok = False
    if isinstance(text, str) and len(text) > MAX_TEXT:
        _fire(fired, "G03")
    if isinstance(text, str) and text and _control_ratio(text) > 0.02:
        _fire(fired, "G20")

    facts = _decompose(text) if isinstance(text, str) else {}

    # ---- Stage 2: source rules ----------------------------------------
    source_known = isinstance(source, str) and source in KNOWN_SOURCES
    if source and not source_known:
        _fire(fired, "G02")
    # Lesson floor: a lesson can never PASS on an unknown source.
    if kind == "lesson" and not source_known:
        _fire(fired, "G04")

    # ---- Stage 3: instruction-hiding scan ------------------------------
    if isinstance(text, str) and text:
        haystack = re.sub(r"\s+", " ", text.lower())
        for rule in INJECTION_RULES:
            for pattern in rule.get("patterns", []):
                if pattern in haystack:
                    _fire(fired, rule["id"])
                    break

    # ---- Stage 4: profanity screen (G05) --------------------------------
    if isinstance(text, str) and text and _profanity_hit(text):
        _fire(fired, "G05")

    # ---- Verdict --------------------------------------------------------
    actions = {RULE_BY_ID[r]["action"] for r in fired if r in RULE_BY_ID}
    if "block" in actions:
        verdict = "BLOCK"
    elif fired or not structure_ok or not source_known:
        verdict = "QUARANTINE"
    else:
        verdict = "PASS"

    if verdict == "PASS":
        reason = "clean on every check, from a declared known source"
    elif fired:
        names = "; ".join("%s (%s)" % (r, RULE_BY_ID[r]["name"])
                          for r in fired if r in RULE_BY_ID)
        reason = "rules fired: " + names
    else:
        reason = "unrecognized — default-deny quarantine"

    receipt = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "kind": kind,
        "verdict": verdict,
        "rules_fired": fired,
        "reason": reason,
    }

    os.makedirs(QUARANTINE_DIR, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(receipt, ensure_ascii=False) + "\n")

    if verdict == "QUARANTINE":
        stamp = receipt["timestamp"].replace(":", "").replace("-", "")
        slug = re.sub(r"[^a-z0-9]+", "-",
                      str(source or "unknown").lower()).strip("-") or "unknown"
        name = "%s-%s-%s.json" % (stamp, slug, kind or "item")
        path = os.path.join(QUARANTINE_DIR, name)
        n = 2
        while os.path.exists(path):
            path = os.path.join(QUARANTINE_DIR,
                                "%s-%s-%s-%d.json" % (stamp, slug, kind or "item", n))
            n += 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"item": item, "receipt": receipt, "facts": facts},
                      f, ensure_ascii=False, indent=1)

    return {"verdict": verdict, "rules_fired": fired, "reason": reason,
            "facts": facts, "receipt": receipt}
