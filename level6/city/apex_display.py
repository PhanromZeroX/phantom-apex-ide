"""Phantom Apex OS display — Kaream's three chosen screens, terminal text.

Design (2026-12-13, designed with Kaream): neon purple + cyan Phantom
style, rounded rectangle borders, glowing text loading bars beside
stats, alerts at the bottom of central (not a newspaper ticker), and
the `city ❯` command line. LEFT = citizens detailed, CENTRAL =
intelligence + central systems, RIGHT = network & systems with
detailed Kernel and AIOS cards.

LIVE DATA RULE (Kaream, hard): every number rendered here comes from
the snapshot dict handed in — real city files re-read per snapshot
plus runtime counters that start at real zero. Nothing from the
design mocks (94%, 1,204, ...) is hard-coded. A value with no real
source renders as `—`, honestly.

Pure rendering: no state, no file access. Works in any IDE terminal
that prints ANSI; set color=False for plain text.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

PURPLE = "\033[38;5;141m"
CYAN = "\033[38;5;51m"
DIM = "\033[38;5;103m"
BOLD = "\033[1m"
RESET = "\033[0m"
WIDTH = 74


def _c(text, code, color):
    return f"{code}{text}{RESET}" if color else text


def bar(ratio, width=10):
    """Glowing side loading bar: █████████░ — ratio None = honest empty."""
    if ratio is None:
        return "░" * width
    ratio = max(0.0, min(1.0, ratio))
    filled = round(ratio * width)
    return "█" * filled + "░" * (width - filled)


def _ratio(num, den):
    if num is None or not den:
        return None
    return num / den


def _fmt(v):
    return "—" if v is None else f"{v:,}" if isinstance(v, int) else str(v)


def _box(title, lines, color, accent=PURPLE):
    inner = WIDTH - 4
    head = f" {title} "
    top = "╭─" + head + "─" * max(0, inner - len(head)) + "─╮"
    bottom = "╰" + "─" * (WIDTH - 2) + "╯"
    out = [_c(top, accent + BOLD, color)]
    for line in lines:
        plain = line
        # ANSI codes inflate len(); only truncate plain lines
        if "\033" not in plain and len(plain) > inner:
            plain = plain[:inner - 1] + "…" 
        pad = inner - len(plain)
        out.append(_c("│ ", accent, color) + plain + " " * max(0, pad)
                   + _c(" │", accent, color))
    out.append(_c(bottom, accent + BOLD, color))
    return "\n".join(out)


def _stat(label, ratio, value, color, accent=CYAN):
    b = _c(bar(ratio), accent, color)
    return f"{label:<26}{b}  {value}"


def _prompt(cmd, color):
    return (_c("city ❯ ", CYAN + BOLD, color) + cmd
            + _c("▌", CYAN, color))


def _header(snap, title, color):
    gen = snap.get("generation", "—")
    left = _c(f"⌬ {title}", CYAN + BOLD, color)
    clock = datetime.now(ZoneInfo("America/Chicago")) \
        .strftime("%I:%M:%S %p CT")
    online = (snap.get("daemon") or {}).get("online")
    badge = "● ONLINE" if online else "○ OFFLINE"
    right_text = (f"{badge} · LIVE · GEN {gen} · OS "
                  f"{snap.get('os_version', '—')} · {clock}")
    right = _c(right_text, PURPLE, color)
    plain_len = len(f"⌬ {title}") + len(right_text)
    return left + " " * max(2, WIDTH - plain_len) + right


# ------------------------------------------------------------------- CENTRAL
def render_central(snap, color=True):
    k, a, f = snap["kernel"], snap["aios"], snap["fabric"]
    fn, net, city = snap["functions"], snap["network"], snap["city"]
    citizens = city.get("citizens") or []
    lines = [
        _c("INTELLIGENCE", CYAN + BOLD, color),
        _stat("Citizens registered", _ratio(len(citizens), 7) if citizens
              else None, _fmt(len(citizens) if citizens else None), color),
        _stat("Tools registered", _ratio(city.get("tools_registered"), 25),
              _fmt(city.get("tools_registered")), color, PURPLE),
        _stat("Jobs on city board", _ratio(city.get("jobs"), 10),
              _fmt(city.get("jobs")), color),
        _stat("Ledger rows (live files)", _ratio(city.get("ledger_rows"),
              2000), _fmt(city.get("ledger_rows")), color, PURPLE),
        _stat("Sparks ledger entries", _ratio(city.get("sparks_entries"),
              20), _fmt(city.get("sparks_entries")), color),
        "",
        _c("CENTRAL SYSTEMS", PURPLE + BOLD, color),
        _stat("Gates checked", _ratio(k["gates_checked"], 50),
              _fmt(k["gates_checked"]), color, PURPLE),
        _stat("Keys issued / refused",
              _ratio(k["keys_issued"], k["keys_issued"] + k["keys_refused"])
              if (k["keys_issued"] + k["keys_refused"]) else None,
              f"{k['keys_issued']} / {k['keys_refused']} 🛡", color),
        _stat("Scheduler routed", _ratio(a["routed"], a["routed"]
              + a["queued"]) if (a["routed"] + a["queued"]) else None,
              f"{a['routed']} routed · {a['queued']} waiting", color,
              PURPLE),
        _stat("Context windows", _ratio(a["contexts_active"],
              a["context_slots"]),
              f"{a['contexts_active']} / {a['context_slots']} · "
              f"{a['context_overflow_refused']} overflow refused", color),
        _stat("Components installed", _ratio(len(f["components"]), 12),
              f"{len(f['components'])} · {f['denied']} denied · "
              f"{f['fuel_stops']} fuel stops", color, PURPLE),
        _stat("Custom functions", _ratio(len(fn["registered"]), 10),
              f"{len(fn['registered'])} installed · {fn['runs']} runs",
              color),
        "",
        _c("IDEA INSTALLS", CYAN + BOLD, color),
        _stat("Ghost City", None,
              (snap.get("ideas") or {}).get("ghost", "—"), color),
        _stat("Compression lesson", None,
              (snap.get("ideas") or {}).get(
                  "compression_picked_lesson") or "—", color, PURPLE),
        _stat("Workspace spotlight", None,
              (snap.get("ideas") or {}).get(
                  "workspace_spotlight") or "—", color),
        _stat("Delta Engine", _ratio(
            (snap.get("ideas") or {}).get("delta_rows"), 50),
            f"{(snap.get('ideas') or {}).get('delta_rows', '—')} rows"
            f" · verified "
            f"{'✓' if (snap.get('ideas') or {}).get('delta_verified') else '—'}",
            color, PURPLE),
        "",
        _c("NETWORK", CYAN + BOLD, color),
        _stat("Network door calls",
              _ratio(net["calls"], net["calls"] + net["refused"])
              if (net["calls"] + net["refused"]) else None,
              f"{net['calls']} in · {net['refused']} refused 🔑", color),
        _stat("Direct reach refused", _ratio(a["direct_reach_refused"], 10),
              f"{a['direct_reach_refused']} 🛡 (syscall only)", color,
              PURPLE),
    ]
    pills = "  ".join(
        _c(f"[{name} ●]", CYAN if i % 2 == 0 else PURPLE, color)
        for i, name in enumerate(
            ["Kernel", "Factory", "AIOS", "Fabric", "Updates",
             "Functions"]))
    # Active alerts only: resolved notices (e.g. a rollback the
    # city has since re-updated past) age out of this box but stay
    # in snap["alerts"] history (apex_alerts). Old snapshots
    # without the classification fall back to the raw list.
    alerts = snap.get("alerts_active", snap.get("alerts")) or []
    resolved = snap.get("alerts_resolved") or []
    if alerts:
        alert_lines = [f"⚠ {t}" for t in alerts[-4:]]
    elif resolved:
        alert_lines = [f"✓ no active alerts — all gates holding "
                       f"({len(resolved)} resolved in history)"]
    else:
        alert_lines = ["✓ no alerts — all gates holding"]
    return "\n".join([
        _header(snap, "PHANTOM APEX OS", color),
        _box("CENTRAL", lines, color, CYAN),
        "  " + pills,
        "  " + "  ".join(
            _c(f"[{name} ●]", PURPLE if i % 2 == 0 else CYAN, color)
            for i, name in enumerate(
                ["Ghost", "Compress", "Workspace",
                 "Counterfactual", "Delta"])),
        _box("ALERTS", alert_lines, color, PURPLE),
        _prompt("status", color),
    ])


# ---------------------------------------------------------------------- LEFT
def render_left(snap, color=True):
    city = snap["city"]
    citizens = city.get("citizens") or []
    balances = city.get("sparks_balances") or {}
    runtime_balances = snap["kernel"]["balances"]
    blocks = [_header(snap, "CITIZENS", color)]
    if not citizens:
        blocks.append(_box("CITIZENS", ["— registry.json not readable"],
                           color))
    for c in citizens:
        sparks = balances.get(c["id"], 0) + runtime_balances.get(c["id"], 0)
        role = ("mayor · faces outward" if c.get("owner_channel")
                else "senior" if c.get("senior") else "citizen")
        lines = [
            _stat("Sparks (ledger)", _ratio(sparks, 40), f"{sparks} ✧",
                  color),
            f"Role        {role}",
            f"Home        {c.get('home_district', '—')}",
            f"Districts   {len(c.get('districts', []))} open · "
            f"{', '.join(c.get('districts', []))}",
            "Status      ● registered · hub doorway worker",
            "Job         — (no live current-job source wired)",
            _stat("Exam", None, "— (no live exam source yet)",
                  color, PURPLE),
        ]
        blocks.append(_box(c.get("name", c["id"]).upper(), lines, color,
                           PURPLE if c.get("senior") else CYAN))
    blocks.append(_prompt("left", color))
    return "\n".join(blocks)


# --------------------------------------------------------------------- RIGHT
def render_right(snap, color=True):
    k, a, f = snap["kernel"], snap["aios"], snap["fabric"]
    fn, net = snap["functions"], snap["network"]
    net_lines = [
        _stat("Network door", _ratio(net["calls"],
              net["calls"] + net["refused"])
              if (net["calls"] + net["refused"]) else None,
              f"{net['calls']} in · {net['refused']} refused 🔑", color),
        _stat("Syscalls", _ratio(a["syscalls"], 50), _fmt(a["syscalls"]),
              color, PURPLE),
        _stat("Direct reach refused", _ratio(a["direct_reach_refused"], 10),
              f"{a['direct_reach_refused']} 🛡", color),
        _stat("Tool calls / denied",
              _ratio(a["tool_calls"], a["tool_calls"] + a["tool_denied"])
              if (a["tool_calls"] + a["tool_denied"]) else None,
              f"{a['tool_calls']} / {a['tool_denied']} 🛡", color, PURPLE),
        _stat("Custom functions", _ratio(len(fn["registered"]), 10),
              f"{len(fn['registered'])} installed · {fn['runs']} runs",
              color),
        "Last outside call      — (counters not timestamped)",
    ]
    kernel_lines = [
        _stat("Gates checked", _ratio(k["gates_checked"], 50),
              _fmt(k["gates_checked"]), color, PURPLE),
        _stat("Keys issued / refused",
              _ratio(k["keys_issued"], k["keys_issued"] + k["keys_refused"])
              if (k["keys_issued"] + k["keys_refused"]) else None,
              f"{k['keys_issued']} / {k['keys_refused']} 🛡", color),
        _stat("Sparks minted / cap", _ratio(k["sparks_minted"],
              k["sparks_cap"]), f"{k['sparks_minted']} / {k['sparks_cap']} ✧",
              color, PURPLE),
        _stat("Escrow stuck", _ratio(k["escrow_stuck"], 10),
              _fmt(k["escrow_stuck"]), color),
        f"Supervisors watching   {len(k['services'])} · "
        f"restarts {k['restarts']}",
        f"Laws registered        {len(k['laws'])}"
        + (f" ({', '.join(k['laws'])})" if k["laws"] else ""),
        "Never mutates · rollback armed ✓",
    ]
    exact_ratio = _ratio(a["storage_exact"], a["storage_reads"])
    aios_lines = [
        _stat("Scheduler routed", _ratio(a["routed"],
              a["routed"] + a["queued"])
              if (a["routed"] + a["queued"]) else None,
              f"{a['routed']} routed · {a['queued']} waiting", color),
        _stat("Context windows", _ratio(a["contexts_active"],
              a["context_slots"]),
              f"{a['contexts_active']} / {a['context_slots']} · "
              f"{a['context_overflow_refused']} overflow", color, PURPLE),
        _stat("Memory paging", _ratio(a["pages_resident"],
              a["page_capacity"]),
              f"{a['pages_resident']} / {a['page_capacity']} resident · "
              f"{a['page_ins']} in / {a['page_outs']} out", color),
        _stat("Storage exact reads", exact_ratio,
              f"{a['storage_exact']} / {a['storage_reads']} exact · "
              f"{a['storage_writes']} writes", color, PURPLE),
        _stat("Tool calls / denied",
              _ratio(a["tool_calls"], a["tool_calls"] + a["tool_denied"])
              if (a["tool_calls"] + a["tool_denied"]) else None,
              f"{a['tool_calls']} / {a['tool_denied']} 🛡", color),
        "Access control         capability keys only",
        "Syscalls               via kernel · no direct reach",
    ]
    compact = [
        f"FABRIC ●     {len(f['components'])} components · {f['runs']} runs"
        f" · {f['denied']} denied · {f['fuel_stops']} fuel stops",
        f"FACTORY ●    link registered · exams — (not wired to OS yet)",
        f"UPDATES ●    generation {snap['generation']} live · "
        f"{snap['generations']} generation(s) kept",
        f"FUNCTIONS ●  {len(fn['registered'])} installed · {fn['runs']} "
        f"runs · {fn['denied']} denied",
        f"GHOST ●      {(snap.get('ideas') or {}).get('ghost', '—')}",
        f"WORKSPACE ●  spotlight "
        f"{(snap.get('ideas') or {}).get('workspace_spotlight') or '—'}",
        f"DELTA ●      {(snap.get('ideas') or {}).get('delta_rows', '—')}"
        f" rows · verified "
        f"{'✓' if (snap.get('ideas') or {}).get('delta_verified') else '—'}",
    ]
    return "\n".join([
        _header(snap, "NETWORK & SYSTEMS", color),
        _box("NETWORK STATUS", net_lines, color, CYAN),
        _box("KERNEL ● SPINE", kernel_lines, color, PURPLE),
        _box("AIOS ● AGENT OS", aios_lines, color, CYAN),
        _box("SYSTEMS", compact, color, PURPLE),
        _prompt("right", color),
    ])
