"""Phantom City tool contracts — the Glove Fitting, checking layer.

contracts.json holds one written contract per registered tool: input
shape, output shape, cost class, whether args are required, and the
known failure modes. This module checks a proposed call against its
contract before the call is trusted:

    validate_call("calculate", "12 * 8")
        -> {"ok": True, "tool": "calculate", "violations": []}
    validate_call("calculate", "")
        -> {"ok": False, ..., "violations": ["calculate requires args ..."]}
    validate_call("nuke_everything", "now")
        -> {"ok": False, ..., "violations": ["unknown tool ..."]}

This is a paper check only — it never runs the tool, never touches
the network, and never replaces the hub: the hub still does the
registry check, the real Data Gate inspection, and the dispatch.
What the contract adds is shape discipline in the canonical call
form Phantom is taught: TOOL: <name> ARGS: <args string>.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTRACTS = json.loads((HERE / "contracts.json").read_text())
TOOLS = {t["name"]: t for t in CONTRACTS["tools"]}


def get_contract(name):
    """The contract entry for a tool, or None if it has none."""
    return TOOLS.get(name)


def registry_gaps():
    """Registered tools that have no contract (and the reverse).

    Honest bookkeeping for the Census: an empty list means the
    contracts file and registry.json cover exactly the same tools.
    """
    registry = json.loads((HERE / "registry.json").read_text())
    registered = {t["name"] for t in registry["tools"]}
    contracted = set(TOOLS)
    return {
        "registered_without_contract": sorted(registered - contracted),
        "contracted_without_registry": sorted(contracted - registered),
    }


def subject_kinds(tool_name):
    """The deposit kinds a tool consumes as its subject, or None.

    Declared per contract as "subject_kinds" (the Foreman's
    Right-Truck table, FOREMAN.md): a tool that takes a deposited
    value and works ON it — fetch works on a URL, read_text_file
    on a path, get_weather on coordinates or a place name.
    Sinks (remember_note, upstash_scratch) declare none: they
    STORE values rather than consume a subject, and a tool with
    no declaration is never judged by kind.
    """
    contract = TOOLS.get(tool_name)
    if contract is None:
        return None
    kinds = contract.get("subject_kinds")
    return list(kinds) if kinds else None


def tools_serving(kind):
    """Every tool whose contract declares it consumes `kind`."""
    return sorted(
        name for name in TOOLS
        if kind in (TOOLS[name].get("subject_kinds") or [])
    )


def slot_kinds(tool_name):
    """The declared kind of each named slot a tool takes, or
    None when the contract declares none.

    Declared per contract as "slot_kinds" (the Choice Guard's
    slot-kind binding, CHOICEGUARD.md rule 4): a multi-slot
    tool whose slots carry different KINDS of value —
    remember_note's title slot takes a title, its text slot a
    body — declares them in slot order (the order the canonical
    'A | B' args string fills them). Dict order is the declared
    order. A tool with no declaration is never slot-judged.
    """
    contract = TOOLS.get(tool_name)
    if contract is None:
        return None
    kinds = contract.get("slot_kinds")
    return dict(kinds) if kinds else None


def validate_call(tool_name, args_string):
    """Check one proposed call, in canonical ARGS-string form.

    Returns {"ok", "tool", "violations"}: ok is True only when the
    tool has a contract and the args satisfy it (non-empty when the
    contract requires args). A tool with no contract does not exist,
    by city law — the same default-deny as the hub's registry check.
    """
    args = "" if args_string is None else str(args_string)
    contract = TOOLS.get(tool_name)
    if contract is None:
        return {
            "ok": False,
            "tool": tool_name,
            "violations": [
                f"unknown tool '{tool_name}': no contract in contracts.json "
                "(unregistered tools do not exist)"
            ],
        }
    violations = []
    if contract.get("requires_args") and not args.strip():
        violations.append(
            f"{tool_name} requires args ({contract['input_shape']}); "
            "got an empty args string"
        )
    return {"ok": not violations, "tool": tool_name, "violations": violations}


if __name__ == "__main__":
    print(validate_call("calculate", "12 * 8"))
    print(validate_call("calculate", ""))
    print(validate_call("list_notes", ""))
    print(validate_call("nuke_everything", "now"))
    print(registry_gaps())
