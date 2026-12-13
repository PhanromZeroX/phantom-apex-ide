"""phantom-apex console script — read-only displays anywhere.

    phantom-apex status|central|left|right [--state PATH]
                 [--city-dir PATH] [--no-color]

Same live data as the library and the city CLI. Never saves.
"""

import argparse
import sys

from ._city import City, CityNotFound, StateRefused


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="phantom-apex",
        description="Phantom Apex City displays (read-only, live data)")
    parser.add_argument("screen", nargs="?", default="status",
                        choices=["status", "central", "left", "right"])
    parser.add_argument("--state", default=None,
                        help="apex_state.json path "
                             "(default $APEX_OS_STATE or city home)")
    parser.add_argument("--city-dir", default=None,
                        help="level6/city folder "
                             "(default $APEX_CITY_DIR or auto-find)")
    parser.add_argument("--no-color", action="store_true",
                        help="plain text, no ANSI")
    args = parser.parse_args(argv)
    try:
        city = City(state_path=args.state, city_dir=args.city_dir,
                    color=not args.no_color)
    except (CityNotFound, StateRefused) as exc:
        print(f"phantom-apex: {exc}", file=sys.stderr)
        return 3
    how = (f"state restored from {city.state_path}" if city.restored
           else f"genesis first boot (no state file at "
                f"{city.state_path})")
    print(f"⌬ PHANTOM-APEX · GEN {city.generation} · {how}")
    city.display(args.screen)
    st = city.status()
    bal = st["balances"]
    outside = (f"outside-caller={bal['outside-caller']} "
               if "outside-caller" in bal else "")
    print(f"counters: gates={st['gates_checked']} "
          f"keys={st['keys_issued']}/{st['keys_refused']} "
          f"routed={st['routed']} syscalls={st['syscalls']} "
          f"tool_calls={st['tool_calls']} gen={st['generation']}")
    print(f"balances (tenant ledger): "
          f"phantom={bal.get('phantom', 0)} "
          f"checker={bal.get('checker', 0)} {outside}"
          f"escrow_open={st['escrow_open']} "
          f"sparks_entries={st['sparks_entries']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
