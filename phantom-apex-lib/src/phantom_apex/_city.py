"""City — read-only handle on Phantom Apex City for code output."""

import os
import sys
from pathlib import Path

__version__ = "1.0.0"

SCREENS = ("central", "left", "right")


class CityNotFound(RuntimeError):
    """No city directory (apex_os.py) could be located."""


class StateRefused(RuntimeError):
    """State file exists but failed validation; nothing overwritten."""


def _looks_like_city(path):
    path = Path(path)
    return (path / "apex_os.py").is_file() and \
        (path / "apex_display.py").is_file()


def _find_city_dir(explicit=None):
    if explicit:
        if _looks_like_city(explicit):
            return Path(explicit).resolve()
        raise CityNotFound(
            f"city_dir={explicit!r} has no apex_os.py/apex_display.py")
    env = os.environ.get("APEX_CITY_DIR")
    if env:
        if _looks_like_city(env):
            return Path(env).resolve()
        raise CityNotFound(
            f"APEX_CITY_DIR={env!r} has no apex_os.py/apex_display.py")
    # Editable/repo layout: package lives under <city>/phantom-apex-lib/
    for base in (Path(__file__).resolve(), Path.cwd().resolve()):
        for parent in [base, *base.parents]:
            if _looks_like_city(parent):
                return parent
    raise CityNotFound(
        "could not find the Apex city directory; pass "
        "City(city_dir=...) or set APEX_CITY_DIR to level6/city")


def _import_city_modules(city_dir):
    """Import the real city modules (wrapper, never a copy)."""
    city_dir = str(city_dir)
    if city_dir not in sys.path:
        sys.path.insert(0, city_dir)
    import apex_display
    import apex_os
    import apex_persist
    return apex_os, apex_display, apex_persist


class City:
    """Read-only Phantom Apex City handle.

    City()                      find city + default state
    City(state_path=...)        explicit apex_state.json
    City(city_dir=...)          explicit level6/city folder
    City(color=False)           plain text, no ANSI

    State path resolution: argument, else $APEX_OS_STATE, else
    <city_dir>/apex_state.json. Tenant ledger is the sibling
    <state-stem>_tenant/ directory, same as the CLI. A missing
    state file is an honest genesis boot; a corrupt one raises
    StateRefused and is left byte-identical. Nothing is saved.
    """

    def __init__(self, state_path=None, city_dir=None, color=True):
        self.city_dir = _find_city_dir(city_dir)
        self._apex_os, self._display, self._persist = \
            _import_city_modules(self.city_dir)
        if state_path:
            self.state_path = Path(state_path)
        elif os.environ.get("APEX_OS_STATE"):
            self.state_path = Path(os.environ["APEX_OS_STATE"])
        else:
            self.state_path = self.city_dir / "apex_state.json"
        self.tenant_dir = (self.state_path.parent
                           / (self.state_path.stem + "_tenant"))
        self.color = color
        live_dir = str(self.tenant_dir) if self.tenant_dir.exists() \
            else str(self.city_dir)
        self._osys = self._apex_os.ApexOS(city_dir=live_dir)
        result = self._persist.load_state(self._osys, self.state_path)
        if not result.get("ok"):
            raise StateRefused(
                f"state refused ({result.get('reason')}): "
                f"{self.state_path} left untouched")
        self.restored = not result.get("first_boot", False)
        self.generation = self._osys.updater.current

    # ------------------------------------------------------------ data
    def snapshot(self):
        """Live snapshot dict, re-read from real files per call."""
        return self._osys.snapshot()

    def status(self):
        """Compact counters/balances dict from live state."""
        snap = self.snapshot()
        k, a = snap["kernel"], snap["aios"]
        ref = self._persist.state_dict(self._osys)["sparks_reference"]
        return {
            "generation": snap["generation"],
            "os_version": snap["os_version"],
            "restored": self.restored,
            "state_path": str(self.state_path),
            "gates_checked": k["gates_checked"],
            "keys_issued": k["keys_issued"],
            "keys_refused": k["keys_refused"],
            "routed": a["routed"],
            "syscalls": a["syscalls"],
            "tool_calls": a["tool_calls"],
            "components": len(snap["fabric"]["components"]),
            "balances": dict(ref["balances"]),
            "escrow_open": sum(ref["escrow_open"].values()),
            "sparks_entries": ref["entries"],
            "network_calls": snap["network"]["calls"],
            "network_refused": snap["network"]["refused"],
            "alerts_active": list(snap.get("alerts_active") or []),
        }

    # --------------------------------------------------------- displays
    def render(self, which="central", color=None):
        """Display as a string. which: central|left|right|status."""
        if which == "status":
            which = "central"
        if which not in SCREENS:
            raise ValueError(
                f"unknown screen {which!r}; use one of {SCREENS}")
        render = {"central": self._display.render_central,
                  "left": self._display.render_left,
                  "right": self._display.render_right}[which]
        return render(self.snapshot(),
                      color=self.color if color is None else color)

    def render_central(self, color=None):
        return self.render("central", color=color)

    def render_left(self, color=None):
        return self.render("left", color=color)

    def render_right(self, color=None):
        return self.render("right", color=color)

    def display(self, which="central", color=None):
        """Print the display to stdout (code output); return text."""
        text = self.render(which, color=color)
        print(text)
        return text

    def __repr__(self):
        return (f"City(gen={self.generation}, "
                f"state={self.state_path}, restored={self.restored})")
