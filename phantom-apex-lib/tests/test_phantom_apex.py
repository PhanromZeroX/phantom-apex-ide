"""phantom_apex library tests — run: python3 tests/test_phantom_apex.py
Works installed or from source (src/ added to path if needed)."""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent
CITY = LIB.parent
sys.path.insert(0, str(LIB / "src"))

from phantom_apex import City, CityNotFound, StateRefused  # noqa: E402

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok  {name}")
    else:
        failed += 1
        print(f"FAIL  {name}")


# genesis temp state: honest zeros, displays render
with tempfile.TemporaryDirectory() as td:
    state = Path(td) / "apex_state.json"
    city = City(state_path=state, city_dir=CITY, color=False)
    check("genesis boot not restored", city.restored is False)
    check("genesis generation is int", isinstance(city.generation, int))
    for screen in ("central", "left", "right"):
        text = city.render(screen)
        check(f"{screen} has bars", "█" in text or "░" in text)
        check(f"{screen} has city prompt", "city ❯" in text)
        check(f"{screen} plain has no ANSI", "\033" not in text)
    central = city.render("central")
    check("central has ALERTS box", "ALERTS" in central)
    check("central has LIVE badge", "● LIVE" in central)
    st = city.status()
    check("status counters present",
          st["gates_checked"] == 0 and st["routed"] == 0)
    check("genesis state file not created (read-only)",
          not state.exists())
    snap = city.snapshot()
    check("snapshot has kernel/aios/city",
          all(k in snap for k in ("kernel", "aios", "city")))

    # color on really emits ANSI
    colored = City(state_path=state, city_dir=CITY, color=True)
    check("color render has ANSI", "\033[" in colored.render("central"))

    # unknown screen refused
    try:
        city.render("bogus")
        check("unknown screen refused", False)
    except ValueError:
        check("unknown screen refused", True)

    # corrupt state refused, file untouched
    state.write_text('{"format": "nope"}')
    before = state.read_bytes()
    try:
        City(state_path=state, city_dir=CITY)
        check("corrupt state refused", False)
    except StateRefused:
        check("corrupt state refused", True)
    check("corrupt file byte-identical", state.read_bytes() == before)

# bad city dir refused
try:
    City(city_dir="/nonexistent-apex-city")
    check("bad city_dir refused", False)
except CityNotFound:
    check("bad city_dir refused", True)

# permanent home: live counters match state file, read-only
home_state = CITY / "apex_state.json"
if home_state.exists():
    before = home_state.read_bytes()
    city = City(city_dir=CITY, color=False)
    st = city.status()
    payload = json.loads(before)["payload"]
    check("home restored", city.restored is True)
    check("home generation matches state file",
          st["generation"] == payload["updater"]["current"])
    check("home gates match state file",
          st["gates_checked"] ==
          payload["kernel"]["gates_checked"])
    check("home balances are ints",
          all(isinstance(v, int) for v in st["balances"].values()))
    check("home total conserved positive",
          sum(st["balances"].values()) + st["escrow_open"] > 0)
    text = city.render("central")
    check("home central shows live gates",
          str(st["gates_checked"]) in text)
    check("home state byte-identical after reads",
          home_state.read_bytes() == before)
else:
    print("  --  no permanent-home state; home checks skipped")

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
