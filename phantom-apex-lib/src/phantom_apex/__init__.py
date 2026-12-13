"""phantom_apex — Phantom Apex City displays in your code output.

Kaream's own installable library (2026-12-13). Import it, point it
at the city, and the three chosen displays (left / central / right)
print right in your program's output:

    from phantom_apex import City

    city = City()                  # finds the city + state
    city.display("central")        # neon display -> stdout
    print(city.status())           # counters/balances dict
    text = city.render("left", color=False)   # string, no ANSI

DESIGN, HONESTLY: this is a thin wrapper, not a copy. The real
machinery stays in the city modules (apex_os / apex_display /
apex_alerts / apex_ideas / apex_persist) so library and CLI can
never diverge. The library locates that city directory via, in
order: City(city_dir=...), $APEX_CITY_DIR, an ancestor of this
package or of the current directory containing apex_os.py.
Installed somewhere with no city checkout nearby? Set
APEX_CITY_DIR to the level6/city folder.

LIVE DATA RULE (Kaream, hard): every number comes from the real
state file + tenant ledger, re-read per snapshot. Unsourced
values render as —. No mock numbers, ever.

READ-ONLY: City never saves state. Booting a corrupt state file
raises instead of overwriting evidence. Writing/tickets stay with
the city CLI (apex_cli.py).
"""

from ._city import City, CityNotFound, StateRefused, __version__

__all__ = ["City", "CityNotFound", "StateRefused", "__version__"]
