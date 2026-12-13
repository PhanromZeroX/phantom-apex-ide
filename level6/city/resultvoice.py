"""Phantom City result-voice — a tool result, spoken in one voice.

Installment 3 (2026-12-04). When a workshop's answer needs a
follow-up question — above all "which one did you mean?" — the raw
result dict is the wrong thing to hand a small brain: the question
it should ask is buried in fields. The result-voice renders such a
result as ONE bracketed RESULT TURN, a single exact string shape
per case, which the hub attaches to the call's result as
"result_turn" and which the brain sees before it replies. Round
52's seed teaches these strings verbatim; the canonical forms are
written down in RESULT_VOICE_FORMAT.md and must never drift from
this module.

Three cases render a turn; everything else renders None and flows
exactly as it always has:

  get_weather, ambiguous    the candidate places, numbered; the
                            candidate that is the owner's home
                            place is marked "(your home)"
  music_lookup, ambiguous   the candidate matches, numbered, with
                            their disambiguation strings
  wiki_lookup, found with   the matching pages, numbered; the
  also_found candidates     first page is the one being shown

The home place lives in registry.json ("city" -> "home_place") —
this module reads it from there and nowhere else, so the city has
exactly one source for where home is.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY_PATH = HERE / "registry.json"


def home_place():
    """The owner's home place, from the registry's city section."""
    registry = json.loads(REGISTRY_PATH.read_text())
    return dict((registry.get("city") or {}).get("home_place") or {})


def _is_home(candidate):
    """True when a weather candidate IS the home place.

    Name must match (case-insensitive). Region must also match
    when both sides name one; when the candidate names no region,
    the country must match instead — "Moss Point" alone is not
    enough to call a place home.
    """
    home = home_place()
    if not home:
        return False
    if str(candidate.get("name") or "").strip().lower() != \
            str(home.get("name") or "").strip().lower():
        return False
    region = candidate.get("region")
    if region:
        return str(region).strip().lower() == \
            str(home.get("region") or "").strip().lower()
    country = candidate.get("country")
    if country:
        return str(country).strip().lower() == \
            str(home.get("country") or "").strip().lower()
    return False


def _numbered(labels):
    return "; ".join(f"{i}. {label}" for i, label in enumerate(labels, 1))


def _weather_label(candidate):
    label = str(candidate.get("name") or "")
    area = candidate.get("region") or candidate.get("country")
    if area:
        label += f", {area}"
    if _is_home(candidate):
        label += " (your home)"
    return label


def _render_weather(result):
    if not result.get("ambiguous") or not result.get("candidates"):
        return None
    place = result.get("place") or ""
    labels = [_weather_label(c) for c in result["candidates"]]
    return (f"[result get_weather: more than one place named {place}: "
            f"{_numbered(labels)} — ask which one is meant]")


def _render_music(result):
    if not result.get("ambiguous") or not result.get("candidates"):
        return None
    kind = result.get("kind") or "match"
    query = result.get("query") or ""
    labels = []
    for candidate in result["candidates"]:
        label = str(candidate.get("name") or "")
        if candidate.get("disambiguation"):
            label += f" ({candidate['disambiguation']})"
        labels.append(label)
    return (f"[result music_lookup: more than one {kind} named {query}: "
            f"{_numbered(labels)} — ask which one is meant]")


def _render_wiki(result):
    if not result.get("found") or not result.get("also_found"):
        return None
    titles = [result.get("title")] + list(result["also_found"])
    labels = [str(t) for t in titles if t]
    if len(labels) < 2:
        return None
    return (f"[result wiki_lookup: more than one page matches: "
            f"{_numbered(labels)} — the first page is the one shown]")


_RENDERERS = {
    "get_weather": _render_weather,
    "music_lookup": _render_music,
    "wiki_lookup": _render_wiki,
}


def render(tool, result):
    """The canonical result turn for one tool result, or None.

    `result` is the tool's payload (the hub result's "result"
    value). Non-dict payloads, failures, and every case outside
    the three above render None — the voice speaks only when a
    result genuinely leaves a question open.
    """
    if not isinstance(result, dict):
        return None
    renderer = _RENDERERS.get(tool)
    return renderer(result) if renderer is not None else None


def turn_for(tool, dispatch_result):
    """The result turn for a whole hub dispatch result, or None.

    Only a successful call (ok) with a payload can carry a turn.
    """
    if not isinstance(dispatch_result, dict) or not dispatch_result.get("ok"):
        return None
    return render(tool, dispatch_result.get("result"))


if __name__ == "__main__":
    demo = {
        "found": False, "ambiguous": True, "place": "Moss Point",
        "candidates": [
            {"name": "Moss Point", "region": "Mississippi",
             "country": "United States"},
            {"name": "Moss Point", "region": "South Carolina",
             "country": "United States"},
            {"name": "Moss Point", "region": "Florida",
             "country": "United States"},
        ],
    }
    print(render("get_weather", demo))
