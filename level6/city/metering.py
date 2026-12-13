"""Phantom City Dynamo, Phase 0 — power metering and logging.

The Dynamo (the city's power grid, Flagship 3) starts as a meter,
not a switch: before the city can ration power it has to SEE it.
This module is that meter. It keeps two books in the city dir:

  * power_log.jsonl — an append-only event log; every line is
    {"at": <iso>, "kind": <kind>, ...}. The hub logs a "tool_call"
    line for every call it dispatches (see hub.call_tool); the
    training side logs "generation_check" (did a GPU source answer?)
    and "job" (a run's steps and seconds) through the helpers here.
  * source_ratings.json — per-source steps/second samples from
    real jobs (the last 20 kept), with the rating defined as the
    MEDIAN sample: a source is worth what its cores provably
    deliver, measured on real work, never assumed from its name.

Phase 0 only observes. Ratings and forecasts inform later Dynamo
phases; nothing in this module grants, denies, or throttles
anything, and a metering failure must never break the work it is
watching (the hub wraps its calls in try/except for that reason).
"""

import json
import statistics
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG_PATH = HERE / "power_log.jsonl"
RATINGS_PATH = HERE / "source_ratings.json"
MAX_SAMPLES = 20  # per source; the rating is the median of these


def _now():
    return datetime.now().isoformat(timespec="seconds")


def log_event(kind, **fields):
    """Append one event line to the power log; returns the line."""
    line = {"at": _now(), "kind": kind}
    line.update(fields)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, default=str) + "\n")
    return line


def record_generation_check(source, outcome):
    """Record one probe of a power source (e.g. granted / refused)."""
    return log_event("generation_check", source=source, outcome=outcome)


def _load_ratings():
    if not RATINGS_PATH.exists():
        return {"about": "Dynamo source ratings: steps/second samples "
                         "from real jobs, last 20 per source; a "
                         "source's rating is the median sample.",
                "samples": {}}
    data = json.loads(RATINGS_PATH.read_text())
    data.setdefault("samples", {})
    return data


def _save_ratings(data):
    RATINGS_PATH.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def record_job(source, steps, seconds, tool=""):
    """Record one finished job and fold its speed into the ratings.

    The job is always logged; a steps/second sample is only added
    when the timing is usable (seconds > 0), because a rating built
    on a broken clock would be worse than no rating.
    """
    rate = (steps / seconds) if seconds and seconds > 0 else None
    line = log_event("job", source=source, steps=steps, seconds=seconds,
                     tool=tool, steps_per_sec=rate)
    if rate is not None:
        data = _load_ratings()
        samples = data["samples"].setdefault(source, [])
        samples.append(rate)
        data["samples"][source] = samples[-MAX_SAMPLES:]
        _save_ratings(data)
    return line


def rating(source):
    """One source's rating: the median steps/second sample, or None."""
    samples = _load_ratings()["samples"].get(source) or []
    if not samples:
        return None
    return statistics.median(samples)


def ratings():
    """Every source's rating, for sources with at least one sample."""
    out = {}
    for source, samples in _load_ratings()["samples"].items():
        if samples:
            out[source] = statistics.median(samples)
    return out


def summary():
    """The meter's books at a glance: event counts and all ratings."""
    by_kind = {}
    total = 0
    if LOG_PATH.exists():
        for raw in LOG_PATH.read_text().splitlines():
            if not raw.strip():
                continue
            total += 1
            try:
                kind = json.loads(raw).get("kind", "?")
            except ValueError:
                kind = "?"
            by_kind[kind] = by_kind.get(kind, 0) + 1
    return {"events": total, "by_kind": by_kind, "ratings": ratings()}


if __name__ == "__main__":
    print(record_generation_check("colab-main", "granted"))
    print(record_job("colab-main", 14000, 790.9, tool="train_level5_v2"))
    print(summary())
