"""Phantom City workshops — the four Wave 1 API tools, wired live,
plus translate_text (tool #14, added 2026-12-04): the keyless MyMemory
translator, which names no runtime variable and runs without a key.

Installment 2 (2026-12-04) adds the four keyless starters, same
pattern — no key, no runtime variable, the city pre-chews each
answer before Phantom ever sees it:

  get_weather    Open-Meteo geocoding + forecast: place -> today's
                 and tomorrow's summary in words (WMO codes are
                 translated here, never by the brain), with the
                 forecast stamp attached.
  define_word    Free Dictionary: a word -> a numbered sense slip;
                 a word the dictionary does not hold earns the exact
                 verdict "That is not in the dictionary I use".
  wiki_lookup    Wikipedia: search -> extract carrying its revision
                 stamp (title, revision id, revision time).
  music_lookup   MusicBrainz: MBID-anchored candidate cards at the
                 API's own etiquette (max 1 request/second, kept
                 here in code); close matches come back as a
                 disambiguation question, never a guess.

Each function performs the real HTTP call for one registered API tool,
in the shape its connector doc describes:

  tavily_search    POST https://api.tavily.com/search            (Bearer key)
  neon_query       POST https://<endpoint host>/sql              (Neon SQL over
                   HTTP; the credential is the project connection string,
                   sent in the Neon-Connection-String header — see the note
                   in neon_query below)
  upstash_scratch  GET  https://ample-wasp-175167.upstash.io/get|set/<...>
                   (Bearer token; the host is an address, not a secret)
  firecrawl_fetch  POST https://api.firecrawl.dev/v2/scrape      (Bearer key)

City law 4: keys live in the vault. This module never stores a key, logs
one, or prints one — each call reads its runtime variable (named in
registry.json) fresh from the environment at call time. When the variable
is absent, run() returns the honest registered_not_wired result instead
of raising, exactly as the hub promised before the wiring existed.

Every function returns a plain dict: {"ok": True, "result": ...} on
success, {"ok": False, "error": ...} on failure. run() adds the tool
name and is the hub's single entry point.
"""

import json
import os
import time
import urllib.error
from datetime import datetime, timezone
import urllib.parse
import urllib.request

TAVILY_BASE = "https://api.tavily.com"
UPSTASH_BASE = "https://ample-wasp-175167.upstash.io"  # phantom-scratchpad REST host
FIRECRAWL_BASE = "https://api.firecrawl.dev"
MYMEMORY_BASE = "https://api.mymemory.translated.net"
GEOCODE_BASE = "https://geocoding-api.open-meteo.com"
FORECAST_BASE = "https://api.open-meteo.com"
DICTIONARY_BASE = "https://api.dictionaryapi.dev"
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
MUSICBRAINZ_BASE = "https://musicbrainz.org"
COVERART_BASE = "https://coverartarchive.org"

# MusicBrainz and Wikimedia both ask API clients to identify
# themselves; this is the city's one calling card for keyless calls.
USER_AGENT = "PhantomCity/1.0 (https://phanromzerox.github.io/)"

TIMEOUTS = {  # seconds; every call is bounded
    "tavily_search": 30,
    "neon_query": 30,
    "upstash_scratch": 15,
    "firecrawl_fetch": 60,
    "translate_text": 15,
    "get_weather": 15,
    "define_word": 15,
    "wiki_lookup": 20,
    "music_lookup": 20,
}

_MARKDOWN_CAP = 20000  # keep a fetched page small enough to hand to a brain


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Authenticated requests never follow redirects (connector rule)."""

    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def _request(method, url, key=None, body=None, headers=None, timeout=30):
    """One bounded HTTP call. Returns (status, payload dict).

    The key, when given, rides as an Authorization bearer header and is
    never written anywhere else. Tests patch this single function to
    stay off the network.
    """
    data = None
    hdrs = dict(headers or {})
    if key is not None:
        hdrs["Authorization"] = f"Bearer {key}"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", "replace")
            try:
                return response.status, json.loads(raw)
            except ValueError:
                return response.status, {"raw": raw}
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            detail = ""
        try:
            return exc.code, json.loads(detail)
        except ValueError:
            return exc.code, {"error_body": detail}


def _http_error(tool, status, payload):
    detail = payload.get("error") or payload.get("message") or payload.get("error_body") or ""
    return {"ok": False, "error": f"{tool} http {status}" + (f": {detail}" if detail else "")}


# ------------------------------------------------------------------- tools

def tavily_search(args, key):
    """Search the web (Tavily). Registry allowance: search only."""
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("tavily_search needs args.query")
    depth = str(args.get("search_depth") or "basic")
    if depth not in ("basic", "advanced"):
        raise ValueError("search_depth must be 'basic' or 'advanced'")
    try:
        max_results = int(args.get("max_results") or 5)
    except (TypeError, ValueError):
        raise ValueError("max_results must be a number")
    body = {
        "query": query,
        "search_depth": depth,
        "max_results": max_results,
        "include_answer": bool(args.get("answer")),
    }
    status, payload = _request(
        "POST", f"{TAVILY_BASE}/search", key=key, body=body,
        timeout=TIMEOUTS["tavily_search"],
    )
    if status >= 400:
        return _http_error("tavily_search", status, payload)
    results = [
        {
            "title": r.get("title"),
            "url": r.get("url"),
            "score": r.get("score"),
            "content": r.get("content"),
        }
        for r in payload.get("results", [])
    ]
    return {"ok": True, "result": {"answer": payload.get("answer"), "results": results}}


def neon_query(args, key):
    """Run SQL against Phantom's long-term database (Neon phantom-memory).

    Neon runs SQL over HTTP at the project's endpoint host: POST /sql
    with the project connection string in the Neon-Connection-String
    header (the serverless-driver protocol). So the value that must
    arrive in PHANTOM_NEON_CONN at runtime is the phantom-memory
    CONNECTION STRING — the org-scoped management API key registered in
    Wave 1 (PHANTOM_NEON_KEY, kept for project management) cannot run
    SQL (it manages projects; it is not the database password, per the
    Neon connector doc), so this workshop never reads it. If the
    injected value is not a connection string, this returns an honest
    credential-form error instead of guessing an endpoint.
    """
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("neon_query needs args.query")
    params = args.get("params") or []
    if not isinstance(params, list):
        raise ValueError("params must be a list")
    parsed = urllib.parse.urlparse(key)
    if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
        return {
            "ok": False,
            "error": "credential_form: PHANTOM_NEON_CONN must carry the "
            "phantom-memory connection string for SQL; a management "
            "API key cannot run queries",
        }
    status, payload = _request(
        "POST",
        f"https://{parsed.hostname}/sql",
        body={"query": query, "params": params},
        headers={"Neon-Connection-String": key},
        timeout=TIMEOUTS["neon_query"],
    )
    if status >= 400:
        return _http_error("neon_query", status, payload)
    rows = payload.get("rows", [])
    return {"ok": True, "result": {"rows": rows, "row_count": payload.get("rowCount", len(rows))}}


def upstash_scratch(args, key):
    """Read/write the short-term scratchpad (Upstash Redis REST).

    args: {"op": "get"|"set", "key": <name>, "value": <text, set only>}.
    Commands ride in the URL path, per the connector doc; key and value
    are URL-encoded so spaces and punctuation survive.
    """
    op = str(args.get("op") or "").strip().lower()
    name = str(args.get("key") or "").strip()
    if op not in ("get", "set"):
        raise ValueError("upstash_scratch needs args.op of 'get' or 'set'")
    if not name:
        raise ValueError("upstash_scratch needs args.key")
    enc_key = urllib.parse.quote(name, safe="")
    if op == "get":
        url = f"{UPSTASH_BASE}/get/{enc_key}"
        status, payload = _request("GET", url, key=key, timeout=TIMEOUTS["upstash_scratch"])
        if status >= 400:
            return _http_error("upstash_scratch", status, payload)
        return {"ok": True, "result": {"key": name, "value": payload.get("result")}}
    if "value" not in args:
        raise ValueError("upstash_scratch set needs args.value")
    value = str(args["value"])
    url = f"{UPSTASH_BASE}/set/{enc_key}/{urllib.parse.quote(value, safe='')}"
    status, payload = _request("GET", url, key=key, timeout=TIMEOUTS["upstash_scratch"])
    if status >= 400:
        return _http_error("upstash_scratch", status, payload)
    return {
        "ok": True,
        "result": {"key": name, "value": value, "stored": payload.get("result") == "OK"},
    }


def firecrawl_fetch(args, key):
    """Fetch one web page as clean Markdown (Firecrawl).

    Registry allowance: fetch only — no search, no crawl here.
    """
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("firecrawl_fetch needs args.url (http/https)")
    status, payload = _request(
        "POST",
        f"{FIRECRAWL_BASE}/v2/scrape",
        key=key,
        body={"url": url, "formats": ["markdown"]},
        timeout=TIMEOUTS["firecrawl_fetch"],
    )
    if status >= 400:
        return _http_error("firecrawl_fetch", status, payload)
    data = payload.get("data") or {}
    markdown = data.get("markdown") or ""
    result = {
        "url": url,
        "title": (data.get("metadata") or {}).get("title"),
        "markdown": markdown[:_MARKDOWN_CAP],
        "truncated": len(markdown) > _MARKDOWN_CAP,
    }
    return {"ok": True, "result": result}


def translate_text(args, key=None):
    """Translate text (MyMemory public endpoint, no key, no account).

    The one keyless workshop: `key` is accepted and ignored so the
    RUNNERS call signature stays uniform. MyMemory's anonymous quota
    is 5000 chars/day per egress IP; when it is gone the endpoint
    answers responseStatus 429 (often inside an HTTP 200 body), and
    this returns that as an honest error — never a fake translation.
    """
    text = str(args.get("text") or "").strip()
    if not text:
        raise ValueError("translate_text needs args.text")
    if len(text.encode("utf-8")) > 500:
        raise ValueError("translate_text takes at most 500 bytes per call")
    source = str(args.get("source") or "auto").strip()
    target = str(args.get("target") or "en").strip()
    url = (f"{MYMEMORY_BASE}/get?q={urllib.parse.quote(text)}"
           f"&langpair={urllib.parse.quote(source)}%7C{urllib.parse.quote(target)}")
    status, payload = _request("GET", url, timeout=TIMEOUTS["translate_text"])
    if status >= 400:
        return _http_error("translate_text", status, payload)
    data = payload.get("responseData") or {}
    translated = data.get("translatedText")
    if str(payload.get("responseStatus")) == "429" or not translated:
        return {"ok": False, "error": "translate_text: MyMemory daily quota exhausted, try again tomorrow"}
    return {"ok": True, "result": {
        "translated_text": translated,
        "source": source, "target": target,
        "match": payload.get("responseStatus"),
    }}


# ------------------------------------------------- keyless starters
# Installment 2: four keyless workshops. Like translate_text, each
# accepts key=None and ignores it, so run()'s signature stays
# uniform. "No such thing" answers (unknown place, word, topic)
# come back ok with found: False — the lookup ran honestly; only
# transport failures are errors.

_WMO_WORDS = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "rime fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "violent rain showers",
    85: "light snow showers", 86: "snow showers",
    95: "thunderstorm", 96: "thunderstorm with light hail",
    99: "thunderstorm with heavy hail",
}


def _wmo(code):
    """WMO weather code -> words. The brain copies words, never codes."""
    return _WMO_WORDS.get(code, f"weather code {code}")


def _f(celsius):
    return round(celsius * 9.0 / 5.0 + 32.0, 1)


def get_weather(args, key=None):
    """Weather for a place (Open-Meteo, keyless) — the Observatory.

    args: {"place": name} or {"lat": .., "lon": ..} (coordinates
    ride Pigeonhole tickets and arrive resolved). The package is
    pre-chewed: current conditions in words, today's and tomorrow's
    summaries, and the forecast stamp — a forecast is never handed
    over dressed as a fact.
    """
    days_ahead = args.get("days_ahead")
    if days_ahead is not None:
        try:
            ahead = int(days_ahead)
        except (TypeError, ValueError):
            raise ValueError("days_ahead must be a number")
        if ahead > 16:
            return {"ok": True, "result": {
                "found": False,
                "verdict": "Open-Meteo forecasts go up to 16 days ahead",
            }}
    place = str(args.get("place") or "").strip()
    lat, lon = args.get("lat"), args.get("lon")
    matched = None
    if lat is None or lon is None:
        if not place:
            raise ValueError("get_weather needs args.place or args.lat + args.lon")
        url = (f"{GEOCODE_BASE}/v1/search?name={urllib.parse.quote(place)}"
               "&count=3&language=en&format=json")
        status, payload = _request("GET", url, timeout=TIMEOUTS["get_weather"])
        if status >= 400:
            return _http_error("get_weather", status, payload)
        results = payload.get("results") or []
        if not results:
            return {"ok": True, "result": {"found": False, "place": place}}
        distinct = {(r.get("name"), r.get("admin1"), r.get("country")) for r in results}
        if len(results) > 1 and len(distinct) > 1:
            return {"ok": True, "result": {
                "found": False,
                "ambiguous": True,
                "place": place,
                "candidates": [
                    {
                        "name": r.get("name"),
                        "region": r.get("admin1"),
                        "country": r.get("country"),
                        "lat": r.get("latitude"),
                        "lon": r.get("longitude"),
                    }
                    for r in results
                ],
                "note": "more than one place matches; ask which one is meant",
            }}
        matched = results[0]
        lat, lon = matched.get("latitude"), matched.get("longitude")
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("get_weather coordinates must be numbers")
    url = (
        f"{FORECAST_BASE}/v1/forecast?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,weather_code,wind_speed_10m"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,"
        "precipitation_probability_max&forecast_days=3&timezone=auto"
    )
    status, payload = _request("GET", url, timeout=TIMEOUTS["get_weather"])
    if status >= 400:
        return _http_error("get_weather", status, payload)
    daily = payload.get("daily") or {}
    dates = daily.get("time") or []

    def day(i):
        if i >= len(dates):
            return None
        return {
            "date": dates[i],
            "conditions": _wmo((daily.get("weather_code") or [None])[i]),
            "high_c": (daily.get("temperature_2m_max") or [None])[i],
            "low_c": (daily.get("temperature_2m_min") or [None])[i],
            "high_f": _f((daily.get("temperature_2m_max") or [0])[i]),
            "low_f": _f((daily.get("temperature_2m_min") or [0])[i]),
            "precip_chance_pct": (daily.get("precipitation_probability_max") or [None])[i],
        }

    current = payload.get("current") or {}
    name = (matched or {}).get("name") or place or f"{lat}, {lon}"
    stamp_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    result = {
        "found": True,
        "place": name,
        "region": (matched or {}).get("admin1"),
        "country": (matched or {}).get("country"),
        "lat": lat,
        "lon": lon,
        "stamp": f"Forecast made {stamp_time}, for {name}"
                 + (f", {dates[0]}" if dates else ""),
        "current": {
            "conditions": _wmo(current.get("weather_code")),
            "temp_c": current.get("temperature_2m"),
            "temp_f": _f(current["temperature_2m"]) if current.get("temperature_2m") is not None else None,
            "wind_kmh": current.get("wind_speed_10m"),
        },
        "today": day(0),
        "tomorrow": day(1),
    }
    return {"ok": True, "result": result}


def define_word(args, key=None):
    """A word's meanings (Free Dictionary, keyless) — the Lexicon Counter.

    Returns a numbered sense slip; Phantom answers by sense number.
    A word the dictionary does not hold earns the exact trained
    verdict — never an invented definition.
    """
    word = str(args.get("word") or "").strip()
    if not word:
        raise ValueError("define_word needs args.word")
    url = f"{DICTIONARY_BASE}/api/v2/entries/en/{urllib.parse.quote(word, safe='')}"
    status, payload = _request("GET", url, headers={"User-Agent": USER_AGENT},
                               timeout=TIMEOUTS["define_word"])
    if status == 404 or (isinstance(payload, dict) and payload.get("title") == "No Definitions Found"):
        return {"ok": True, "result": {
            "found": False,
            "word": word,
            "verdict": "That is not in the dictionary I use",
        }}
    if status >= 400:
        return _http_error("define_word", status, payload)
    entries = payload if isinstance(payload, list) else []
    if not entries:
        return {"ok": True, "result": {
            "found": False,
            "word": word,
            "verdict": "That is not in the dictionary I use",
        }}
    senses = []
    phonetic = None
    sources = []
    for entry in entries:
        phonetic = phonetic or entry.get("phonetic")
        for phon in entry.get("phonetics") or []:
            phonetic = phonetic or phon.get("text")
        for src in entry.get("sourceUrls") or []:
            if src not in sources:
                sources.append(src)
        for meaning in entry.get("meanings") or []:
            for definition in meaning.get("definitions") or []:
                if len(senses) >= 8:
                    break
                senses.append({
                    "n": len(senses) + 1,
                    "part_of_speech": meaning.get("partOfSpeech"),
                    "definition": definition.get("definition"),
                    "example": definition.get("example"),
                })
    return {"ok": True, "result": {
        "found": True,
        "word": entries[0].get("word") or word,
        "phonetic": phonetic,
        "senses": senses,
        "source": sources[0] if sources else None,
    }}


def wiki_lookup(args, key=None):
    """A topic's Wikipedia extract (keyless) — the Encyclopaedia.

    Search resolves the title; the extract rides back with its
    revision stamp (title, revision id, revision time), so a fact
    from the shelf always names the edition it came from.
    """
    query = str(args.get("query") or args.get("title") or "").strip()
    if not query:
        raise ValueError("wiki_lookup needs args.query")
    headers = {"User-Agent": USER_AGENT}
    search_url = (
        f"{WIKIPEDIA_API}?action=query&list=search"
        f"&srsearch={urllib.parse.quote(query)}&srlimit=3&format=json"
    )
    status, payload = _request("GET", search_url, headers=headers, timeout=TIMEOUTS["wiki_lookup"])
    if status >= 400:
        return _http_error("wiki_lookup", status, payload)
    hits = ((payload.get("query") or {}).get("search")) or []
    if not hits:
        return {"ok": True, "result": {"found": False, "query": query}}
    title = hits[0].get("title")
    page_url = (
        f"{WIKIPEDIA_API}?action=query&prop=extracts|revisions"
        f"&titles={urllib.parse.quote(title)}&explaintext=1"
        "&rvprop=ids|timestamp&rvlimit=1&format=json&formatversion=2"
    )
    status, payload = _request("GET", page_url, headers=headers, timeout=TIMEOUTS["wiki_lookup"])
    if status >= 400:
        return _http_error("wiki_lookup", status, payload)
    pages = ((payload.get("query") or {}).get("pages")) or []
    page = pages[0] if pages else {}
    extract = page.get("extract") or ""
    revision = (page.get("revisions") or [{}])[0]
    revid = revision.get("revid")
    revised_at = revision.get("timestamp")
    canonical = page.get("title") or title
    return {"ok": True, "result": {
        "found": True,
        "title": canonical,
        "extract": extract[:2000],
        "truncated": len(extract) > 2000,
        "revision": revid,
        "revised_at": revised_at,
        "stamp": f"Wikipedia: {canonical}, revision {revid}, {revised_at}",
        "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(canonical.replace(" ", "_")),
        "also_found": [h.get("title") for h in hits[1:]],
    }}


_MB_ENTITIES = {
    "artist": "artist",
    "release": "release",
    "release-group": "release-group",
    "release_group": "release-group",
    "recording": "recording",
}
_MB_LAST_CALL = [0.0]
_sleep = time.sleep  # indirection: tests patch this, never the clock


def _mb_wait():
    """MusicBrainz etiquette, kept in code: max 1 request/second."""
    wait = 1.0 - (time.monotonic() - _MB_LAST_CALL[0])
    if wait > 0:
        _sleep(wait)
    _MB_LAST_CALL[0] = time.monotonic()


def music_lookup(args, key=None):
    """Music facts (MusicBrainz, keyless) — the Discography Registry.

    args: {"query": text, "kind": artist|release|release-group|
    recording (default artist)}. Candidates come back MBID-anchored
    with their disambiguation strings; when the top two share a
    name or score close, the result carries the disambiguation
    question instead of a pick. For a release, cover-art existence is checked against
    the Cover Art Archive and reported as art: yes/no — existence
    only, never a description of art nobody has seen.
    """
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("music_lookup needs args.query")
    kind = str(args.get("kind") or "artist").strip().lower()
    entity = _MB_ENTITIES.get(kind)
    if entity is None:
        raise ValueError("music_lookup kind must be artist, release, release-group or recording")
    headers = {"User-Agent": USER_AGENT}
    _mb_wait()
    url = (
        f"{MUSICBRAINZ_BASE}/ws/2/{entity}/"
        f"?query={urllib.parse.quote(query)}&fmt=json"
    )
    status, payload = _request("GET", url, headers=headers, timeout=TIMEOUTS["music_lookup"])
    if status >= 400:
        return _http_error("music_lookup", status, payload)
    rows = payload.get(entity + "s") or []
    candidates = []
    for row in rows[:3]:
        candidates.append({
            "mbid": row.get("id"),
            "name": row.get("name") or row.get("title"),
            "disambiguation": row.get("disambiguation"),
            "score": row.get("score"),
            "type": row.get("type"),
            "country": row.get("country"),
        })
    result = {
        "found": bool(candidates),
        "kind": entity,
        "query": query,
        "candidates": candidates,
        "ambiguous": False,
    }
    if len(candidates) >= 2:
        top, second = candidates[0], candidates[1]
        top_name = (top["name"] or "").strip().lower()
        second_name = (second["name"] or "").strip().lower()
        same_name = bool(top_name) and top_name == second_name
        close_scores = top["score"] is not None and second["score"] is not None \
            and top["score"] - second["score"] <= 5
        if same_name or close_scores:
            result["ambiguous"] = True
            label = lambda c: c["name"] + (f" ({c['disambiguation']})" if c["disambiguation"] else "")  # noqa: E731
            result["question"] = f"Did you mean {label(top)} or {label(second)}?"
    if entity == "release" and candidates and candidates[0]["mbid"]:
        art_status, _ = _request(
            "GET", f"{COVERART_BASE}/release/{candidates[0]['mbid']}",
            headers=headers, timeout=TIMEOUTS["music_lookup"],
        )
        result["art"] = "yes" if art_status == 200 else "no"
    return {"ok": True, "result": result}


RUNNERS = {
    "tavily_search": tavily_search,
    "neon_query": neon_query,
    "upstash_scratch": upstash_scratch,
    "firecrawl_fetch": firecrawl_fetch,
    "translate_text": translate_text,
    "get_weather": get_weather,
    "define_word": define_word,
    "wiki_lookup": wiki_lookup,
    "music_lookup": music_lookup,
}


def run(name, args, entry):
    """The hub's entry point for API tools.

    Reads the tool's key from the runtime variable named in the registry
    entry (its conn_var when the entry names one, else its key_var), at
    call time. No key present -> the honest not-wired result, never an
    exception.
    """
    # neon_query's live SQL credential rides in its own variable
    # (conn_var in the registry); every other keyed tool uses key_var.
    # A tool whose entry names NEITHER is keyless (translate_text):
    # key stays None and the workshop runs anyway.
    key_var = entry.get("conn_var") or entry.get("key_var")
    key = os.environ.get(key_var) if key_var else None
    if key_var and not key:
        return {
            "ok": False,
            "status": "registered_not_wired",
            "tool": name,
            "note": f"Registered in the city registry; {key_var} is not "
            "present in this runtime, so the workshop cannot run yet.",
        }
    try:
        out = RUNNERS[name](args or {}, key)
    except Exception as exc:  # bad args or a refused request: honest failure
        return {"ok": False, "tool": name, "error": f"{type(exc).__name__}: {exc}"}
    return {"tool": name, **out}
