"""Apex OS alert aging — active box vs preserved history (2026-12-13).

Alerts are plain strings in a bounded deque (kernel.alerts),
persisted as-is in apex_state.json. That history is NEVER
rewritten or deleted here. What was missing: the alerts box
showed every recent alert as if its condition still held — e.g.
"rollback to generation 2" still displayed after re-updating to
generation 3.

This module classifies each alert against CURRENT state:

  * "rollback to generation N ..." carries its generation in the
    text. It is ACTIVE only while the OS is actually at
    generation N. Re-updating past N (or rolling back further)
    resolves it: it leaves the active box and stays in history
    with the reason recorded.
  * "update refused: <pkg> missing dependencies [...]" resolves
    once those dependencies (or the package itself) are installed.
  * Every other alert (key/gate refusals, crashes, fuel stops,
    incompatible-OS refusals) is an event notice with no
    condition that can be re-checked from state, so it stays
    active until the bounded deque ages it out naturally. No
    expiry is invented for them, and no timestamp is fabricated
    for legacy string alerts that never carried one.

Pure functions, no state, no file access. Backward compatible:
existing apex_state.json loads unchanged (alerts stay strings);
classification happens at snapshot/display time.
"""

import ast
import re

_ROLLBACK = re.compile(r"^rollback to generation (\d+)\b")
_MISSING_DEPS = re.compile(
    r"^update refused: (\S+) missing dependencies (\[.*\])$")


def parse_alert(text):
    """Generation/dependency context an alert carries, if any."""
    m = _ROLLBACK.match(text)
    if m:
        return {"kind": "rollback", "generation": int(m.group(1))}
    m = _MISSING_DEPS.match(text)
    if m:
        try:
            deps = ast.literal_eval(m.group(2))
        except (ValueError, SyntaxError):
            deps = []
        return {"kind": "missing_dependencies", "package": m.group(1),
                "dependencies": list(deps)}
    return {"kind": "event"}


def classify_alerts(alerts, current_generation, components=()):
    """Split alert history into (active, resolved) against now.

    Returns {"active": [text, ...],
             "resolved": [{"text":..., "reason":...}, ...]}.
    Input order is preserved in both lists; nothing is dropped.
    """
    installed = set(components or ())
    active, resolved = [], []
    for text in alerts or []:
        info = parse_alert(text)
        if info["kind"] == "rollback":
            n = info["generation"]
            if current_generation == n:
                active.append(text)
            elif current_generation is not None \
                    and current_generation > n:
                resolved.append({
                    "text": text,
                    "reason": f"re-updated to generation "
                              f"{current_generation}, past the "
                              f"rollback to {n}; kept in history"})
            else:
                resolved.append({
                    "text": text,
                    "reason": f"superseded: now at generation "
                              f"{current_generation}, not {n}; "
                              f"kept in history"})
        elif info["kind"] == "missing_dependencies":
            deps = info["dependencies"]
            if info["package"] in installed or (
                    deps and all(d in installed for d in deps)):
                resolved.append({
                    "text": text,
                    "reason": "dependencies now installed; "
                              "kept in history"})
            else:
                active.append(text)
        else:
            active.append(text)
    return {"active": active, "resolved": resolved}


def active_alerts(alerts, current_generation, components=()):
    return classify_alerts(alerts, current_generation,
                           components)["active"]


def resolved_alerts(alerts, current_generation, components=()):
    return classify_alerts(alerts, current_generation,
                           components)["resolved"]
