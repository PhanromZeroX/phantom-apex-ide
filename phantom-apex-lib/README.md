# phantom-apex — Kaream's Python library

Phantom Apex City displays right in your code output. Neon purple/cyan,
rounded central rectangle, side loading bars, alerts at the bottom,
`city ❯` prompt — left citizens, central main, right network & systems.
**Live data only**: real state file + tenant ledger, re-read per snapshot.
Unsourced values show `—`. No mock numbers.

## Install (local, no PyPI)

From the city folder (`level6/city/`):

```bash
python3 -m pip install ./phantom-apex-lib          # regular install
python3 -m pip install -e ./phantom-apex-lib       # editable (dev)
```

PowerShell (Kaream's terminal):

```powershell
python -m pip install .\phantom-apex-lib
```

## Use in code

```python
from phantom_apex import City

city = City()                    # finds city + permanent-home state
city.display("central")          # prints the neon display to output
city.display("left")             # citizens detailed
city.display("right")            # network & systems

print(city.status())             # counters/balances dict
snap = city.snapshot()           # full live snapshot dict
text = city.render("central", color=False)   # string, no ANSI
```

Explicit paths when needed:

```python
city = City(state_path="path/to/apex_state.json",
            city_dir="path/to/level6/city")
```

Or environment: `APEX_CITY_DIR` (the `level6/city` folder) and
`APEX_OS_STATE` (the state file). The tenant ledger is the sibling
`<state-stem>_tenant/` directory, same as the CLI.

## Console script

```bash
phantom-apex status        # central display + counters/balances
phantom-apex left
phantom-apex right --no-color
phantom-apex status --state path/to/apex_state.json
```

## Honest design notes

- **Wrapper, not a copy.** Rendering/state logic stays in the city
  modules (`apex_os`, `apex_display`, `apex_alerts`, `apex_ideas`,
  `apex_persist`) so library and CLI never diverge. The library
  locates that folder via `city_dir=`, `$APEX_CITY_DIR`, or an
  ancestor of the package / current directory containing
  `apex_os.py`. Installed far from any city checkout, set
  `APEX_CITY_DIR`.
- **Read-only.** `City` never saves state. Missing state file =
  honest genesis boot. Corrupt state file raises `StateRefused`
  and is left byte-identical. Tickets/writes stay with
  `apex_cli.py`.
- Stdlib only, Python ≥ 3.10. Not published to PyPI.
