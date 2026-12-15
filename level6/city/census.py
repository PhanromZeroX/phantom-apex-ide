"""Phantom City census — one honest snapshot of the city's vitals.

build_snapshot() gathers what can be known cheaply and locally:
the official brain's expectations (from diagnostics' constants —
no checkpoint is loaded here; the live integrity check is the
diagnostics suite's job), the registered tool count, this month's
metered call counts from the treasury ledger, and the mistake
ledger's open count.

Honesty rule, same as everywhere in the city: what cannot be known
is null with a note saying why, never an invented number. The Data
Gate keeps no running counters — its verdicts are per-call — so
gate_counts is null until something actually counts them.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ledger  # noqa: E402  the mistake ledger (city/ledger.py)
import treasury  # noqa: E402  the treasury ledger (city/treasury.py)


def _brain():
    """The official brain's expectations, cheaply — no torch, no load."""
    try:
        import diagnostics
    except Exception as exc:
        return None, f"diagnostics module unavailable: {exc}"
    checkpoint = diagnostics.RUN53 / "checkpoint_weights_only.pt"
    brain = {
        "round": diagnostics.EXPECTED_ROUND,
        "checkpoint_dir": str(diagnostics.RUN53),
        "checkpoint_file_present": checkpoint.exists(),
        "expected_step": diagnostics.EXPECTED_STEP,
        "expected_loss": diagnostics.EXPECTED_LOSS,
        "checkpoint_md5": diagnostics.EXPECTED_CHECKPOINT_MD5,
        "vocab_md5": diagnostics.VOCAB_MD5,
        "note": "expectations only — run the diagnostics suite for the "
                "live checkpoint integrity check",
    }
    return brain, None


def build_snapshot():
    registry = json.loads((HERE / "registry.json").read_text())
    brain, brain_note = _brain()
    month = datetime.now().strftime("%Y-%m")
    snapshot = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "brain": brain,
        "tools_registered": len(registry["tools"]),
        "metered_calls": {"month": month, **treasury.counts(month)},
        "gate_counts": None,
        "gate_counts_note": "the Data Gate keeps no running counters; "
                            "verdicts are per-call, so there is nothing "
                            "honest to report here yet",
        "ledger_open": len(ledger.list_entries(open_only=True)),
    }
    if brain is None:
        snapshot["brain_note"] = brain_note
    return snapshot


def live_snapshot():
    """A fresh snapshot, read from the city's files at call time.

    build_snapshot() already re-reads the registry, the treasury
    ledger, and the mistake ledger on every call — live_snapshot()
    is the hub-facing name for that guarantee, marked as live so a
    caller can tell it apart from a stored or cached copy.
    """
    snapshot = build_snapshot()
    snapshot["live"] = True
    snapshot["snapshot_kind"] = "live"
    return snapshot


if __name__ == "__main__":
    print(json.dumps(build_snapshot(), indent=1))
