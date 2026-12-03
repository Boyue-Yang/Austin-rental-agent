"""Tools the agent's LLM can call. Model-independent: plain functions plus JSON Schemas (TOOLS).

    from src.agent.tools import TOOLS, call_tool
    call_tool("resolve_property", {"name": "castillian"})

Every tool reads the database read-only and returns a small JSON-serializable dict (the LLM pays for every token of
a tool result). Business rules live here, not in the prompt: senior communities and closed properties are never
returned by search, per-bed student prices are flagged, unknown values are reported as unknown, and every filter
default the tool applied is listed under "assumptions" so the answer can state it.

Designed for a small model (gpt-5-nano):
- properties are referred to by short IDs (P001-P710, property_summary.property_id); every tool also accepts a
  Google place_id or an unambiguous property name;
- review topics are shown with readable labels, percentages are preformatted strings;
- compare_properties builds the side-by-side table in code, so the model only has to relay it.

Tools: resolve_property, search_properties, get_property, research_property, compare_properties,
get_review_evidence, search_reviews, get_nearby, run_sql.
"""
import json
import math
import re
import sqlite3
from difflib import SequenceMatcher

from src import config

TOPIC_LABELS = {"maintenance_repairs": "Maintenance & repairs", "unit_facilities": "In-unit appliances & internet",
                "elevators_access": "Elevators & building access", "pests_mold": "Pests & mold", "noise": "Noise",
                "cleanliness": "Cleanliness", "safety_security": "Safety & security (incl. packages)",
                "parking": "Parking", "staff_management": "Staff & management", "leasing_process": "Leasing process",
                "fees_deposit": "Fees & deposit", "amenities": "Amenities", "unit_building": "Unit & building",
                "location": "Location"}
TOPICS = list(TOPIC_LABELS)
BEDROOMS = ["studio", "1b", "2b", "3b", "4b_plus"]
BED_LABELS = {"studio": "Studio", "1b": "1 bed", "2b": "2 beds", "3b": "3 beds", "4b_plus": "4+ beds"}
AMENITIES = {"in_unit_washer_dryer": "has_in_unit_wd", "gym": "has_gym", "pool": "has_pool", "furnished": "furnished",
             "pets_allowed": "pets_allowed", "individual_leases": "individual_leases",
             "roommate_matching": "roommate_matching", "shuttle_to_campus": "shuttle_to_campus"}
MODES = ["walk", "bike", "transit"]
DESTINATIONS = list(config.CAMPUS_POINTS) + ["nearest"]
CATEGORIES = list(config.NEARBY_CATEGORIES)
SQL_TABLES = {"property_summary", "commute_times", "nearby_pois", "property_topic_summary"}
GENERIC_WORDS = {"the", "at", "on", "of", "apartments", "apartment", "apts", "apt", "homes", "residences", "living",
                 "austin", "tx", "lofts", "flats", "and"}
WORD = re.compile(r"[a-z0-9]+")
SHORT_ID = re.compile(r"^[Pp]\d{1,4}$")
PRICE_NOTE = "Prices: one apartments.com snapshot ({date}); they change daily, confirm on the listing."


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _clean(row: dict) -> dict:
    """Drop NULLs / empty containers and round floats: smaller tool results."""
    def tidy(v):
        if isinstance(v, float):
            return int(v) if v.is_integer() else round(v, 3)
        return v
    return {k: tidy(v) for k, v in row.items() if v is not None and v != {} and v != []}


def _topic_code(topic: str) -> str:
    """Topic code from a code or a readable label ('In-unit appliances & internet' -> 'unit_facilities')."""
    key = re.sub(r"[^a-z]", "", (topic or "").lower().split("(")[0].replace("&", "and"))
    for code, label in TOPIC_LABELS.items():
        if key in (re.sub(r"[^a-z]", "", code), re.sub(r"[^a-z]", "", label.lower().split("(")[0]),
                   re.sub(r"[^a-z]", "", label.lower().split("(")[0].replace("&", "and"))):
            return code
    return topic


def _pct(x) -> str | None:
    return None if x is None else f"{x:.0%}"


def _money(x) -> str:
    return f"${x:,.0f}"


def _minutes(x) -> int | None:
    return None if x is None else int(round(x))


# --------------------------------------------------------------------------------------------- property lookup
def _norm(name: str) -> tuple[str, str]:
    words = WORD.findall((name or "").lower().replace("&", " and "))
    core = [w for w in words if w not in GENERIC_WORDS]
    return " ".join(words), " ".join(core or words)


def resolve_property(name: str, limit: int = 5) -> dict:
    """Map a property name as the user wrote it (typos, partial names) to property IDs."""
    full_q, core_q = _norm(name)
    conn = _db()
    rows = conn.execute("SELECT property_id, name, address, is_operational, is_senior FROM property_summary").fetchall()
    conn.close()
    scored = []
    for r in rows:
        full, core = _norm(r["name"])
        s = max(SequenceMatcher(None, full_q, full).ratio(), SequenceMatcher(None, core_q, core).ratio())
        q_words, c_words = set(core_q.split()), set(core.split())
        if q_words and q_words <= c_words:  # every query word appears in the name ("amli mueller")
            s = max(s, 0.85 + 0.1 * len(q_words) / max(len(c_words), 1))
        scored.append((round(s, 3), r))
    q_tokens = core_q.split()
    guessed = set()  # matched only as an abbreviation: a guess the user must confirm
    if len(q_tokens) == 1 and 2 <= len(q_tokens[0]) <= 6 and \
            not any(q_tokens[0] in _norm(r["name"])[0].split() for _, r in scored):
        # abbreviation ("ECG" = East Campus Graduate Apartments): only when the word is in no property name,
        # so brand names that are words of a name ("AMLI") keep their normal match
        token = q_tokens[0]

        def initials(text: str) -> str:
            return "".join(w[0] for w in text.split())
        guessed = {r["property_id"] for s, r in scored
                   if token in (initials(_norm(r["name"])[1]), initials(_norm(r["name"])[0])) and s < 0.85}
        scored = [(0.98 if r["property_id"] in guessed else s, r) for s, r in scored]
    scored.sort(key=lambda x: -x[0])
    top = [_clean({"id": r["property_id"], "name": r["name"], "address": r["address"], "match_score": s,
                   "note": ("senior community" if r["is_senior"] else None) or
                           (None if r["is_operational"] else "not operational")})
           for s, r in scored[:limit] if s >= 0.6]
    interpreted = None
    if not top or top[0]["match_score"] < 0.75:
        status = "not_found"
    elif top[0]["id"] in guessed:
        status = "confirm"
        top = [t for t in top if t["id"] in guessed]  # only the guesses, not loosely similar names
    elif top[0]["match_score"] >= 0.85 and (len(top) == 1 or top[0]["match_score"] - top[1]["match_score"] >= 0.08):
        status = "match"
        interpreted = _interpreted_as(name, top[0]["name"])
        top = top[:1]  # the other, merely similar names misled the model (taken as "nearby" properties)
    else:
        status = "ambiguous"
    result = {"status": status, "candidates": top}
    if interpreted:
        result["interpreted_as"] = interpreted
    result["hint"] = (
        {"match": "Use candidates[0].id." + (f" The user wrote '{name}', which is not spelled like the property name: "
                                             f"start the answer with one short line saying you took '{name}' to mean "
                                             f"{top[0]['name'] if top else ''}." if interpreted else ""),
                     "confirm": f"A guess: '{name}' looks like an abbreviation of '{top[0]['name'] if top else ''}'. "
                                f"Ask the user to confirm (e.g. 'Did you mean {top[0]['name'] if top else ''}?') and "
                                "wait for the answer before looking anything up.",
                     "ambiguous": "Several names are close: ask the user which one, "
                     "unless the context makes it clear.", "not_found": "Not found under this name. If it looks like an "
                     "abbreviation or nickname, call resolve_property again with the likely full name; otherwise it is "
                     "probably not in the database (~710 apartment communities around UT Austin). Candidates, if "
                     "any, are only loosely similar."}[status])
    return result


COMMON_WORDS = set("""a an and are at be best can cheap close compare do does for from good how i in is it its me my
near nearby of on or quiet safe should than that the there this to under ut walk was what where which who why with
would you your hi hello thanks apartment apartments apt rent price prices review reviews campus austin""".split())


def spot_property_names(text: str, max_words: int = 4) -> list[dict]:
    """Property names in free text, found by code (for when the model answered without looking any up): the Latin
    word runs of the text are cut into 1-4 word pieces, each looked up with resolve_property; confident matches and
    abbreviation guesses are kept, longest piece first, without overlaps."""
    found, used = [], set()
    for segment in re.findall(r"[A-Za-z0-9&'.\- ]+", text or ""):
        words = WORD.findall(segment.lower())
        pieces = [(i, n) for n in range(min(max_words, len(words)), 0, -1) for i in range(len(words) - n + 1)]
        for i, n in pieces:
            span = set(range(i, i + n))
            piece = words[i:i + n]
            if span & used or piece[0] in COMMON_WORDS or piece[-1] in COMMON_WORDS or \
                    (n == 1 and len(piece[0]) < 3):
                continue
            r = resolve_property(" ".join(piece))
            if (r["status"] == "match" and r["candidates"][0]["match_score"] >= 0.9) or r["status"] == "confirm":
                used |= span
                found.append({"written": " ".join(segment.split()) if n == len(words) else " ".join(piece),
                              "resolve_property": r})
    return found


def _interpreted_as(written: str, name: str) -> dict | None:
    """{'written', 'property'} when a name matched only by similarity (typo, different spelling), so the answer can
    state the assumption; None when every word the user wrote is in the name ('castilian', 'fivetwo')."""
    q_full, q_core = _norm(written)
    n_full, n_core = _norm(name)
    words = set(n_full.split()) | set(n_core.split())
    if set(q_core.split()) <= words or set(q_full.split()) <= words:
        return None
    return {"written": written.strip(), "property": name}


def _name_refs(args: dict) -> list[str]:
    """Property references in tool arguments that are names, not short IDs or place_ids."""
    refs = [args.get("property_id")] + list(args.get("property_ids") or [])
    return [r for r in refs if isinstance(r, str) and r.strip() and not SHORT_ID.match(r.strip())
            and not r.strip().startswith("ChIJ")]


def _summary(conn, ref: str) -> dict:
    """The property_summary row for a short ID, a place_id or an unambiguous name; {'error': ...} otherwise."""
    ref = (ref or "").strip()
    if SHORT_ID.match(ref):
        row = conn.execute("SELECT * FROM property_summary WHERE property_id = ?",
                           (f"P{int(ref[1:]):03d}",)).fetchone()
    else:
        row = conn.execute("SELECT * FROM property_summary WHERE place_id = ?", (ref,)).fetchone()
        if row is None:
            r = resolve_property(ref)
            if r["status"] != "match":
                return {"error": f"unknown property '{ref}'", "resolve": r}
            row = conn.execute("SELECT * FROM property_summary WHERE property_id = ?",
                               (r["candidates"][0]["id"],)).fetchone()
    return dict(row) if row else {"error": f"unknown property ID '{ref}'; use resolve_property"}


def _flags(s: dict) -> list[str]:
    return [f for f, on in (("SENIOR COMMUNITY (55+): not for students", s["is_senior"] == 1),
                            ("not operational (closed)", s["is_operational"] == 0),
                            ("student housing: prices are per bed, not per unit", s["rent_per_bed"] == 1),
                            ("income-restricted units: eligibility rules apply", s["is_income_restricted"] == 1),
                            ("few resident reviews: topic shares unreliable", (s["n_lived_reviews"] or 0) < 10))
            if on]


def _rents(s: dict, beds: list[str] | None = None) -> dict:
    out = {}
    for b in beds or BEDROOMS:
        lo, hi = s[f"rent_min_{b}"], s[f"rent_max_{b}"]
        if lo is not None:
            out[BED_LABELS[b]] = _money(lo) if hi in (None, lo) else f"{_money(lo)}-{_money(hi)}"
    return out


def _amenities(s: dict) -> dict:
    listed = [a.replace("_", " ") for a, c in AMENITIES.items() if s[c] == 1]
    not_listed = [a.replace("_", " ") for a, c in AMENITIES.items() if s[c] == 0]
    if not listed and not not_listed:
        return {"note": "no amenity list available"}
    return {"listed": listed, "not_listed": not_listed}


def _topics(s: dict, kind: str, k: int = 3) -> list[dict]:
    """Main complaint (kind='neg') or praise ('pos') topics: shares of resident reviews, enough reviews to count."""
    n = s["n_lived_reviews"] or 0
    min_count = max(3, round(0.05 * n))  # a topic must come up in enough reviews to be a pattern
    rows = [(t, s[f"{t}_{kind}_rate"]) for t in TOPICS if s[f"{t}_{kind}_rate"] is not None]
    rows = sorted([x for x in rows if x[1] * n >= min_count], key=lambda x: -x[1])[:k]
    return [{"topic": TOPIC_LABELS[t], "code": t, "share": _pct(v)} for t, v in rows]


def _trend(conn, place_id: str) -> list[dict]:
    latest = conn.execute("SELECT MAX(posted_at) FROM reviews WHERE place_id = ? AND source = 'google_maps'",
                          (place_id,)).fetchone()[0]
    if not latest:
        return []
    rows = conn.execute(
        "SELECT CASE WHEN posted_at >= date(?, '-12 months') THEN 'last 12 months' ELSE 'earlier (2022+)' END AS period,"
        " COUNT(*) AS reviews, ROUND(AVG(rating), 2) AS avg_stars FROM reviews WHERE place_id = ? "
        "AND source = 'google_maps' AND text IS NOT NULL GROUP BY period ORDER BY period DESC", (latest, place_id))
    return [dict(r) for r in rows]


def _commute(conn, place_id: str) -> dict:
    out = {}
    for c in conn.execute("SELECT destination, mode, minutes FROM commute_times WHERE place_id = ?", (place_id,)):
        out.setdefault(c["destination"], {})[c["mode"]] = _minutes(c["minutes"])
    return out


# --------------------------------------------------------------------------------------------- places ("near X")
CAMPUS_ALIASES = {"ut": "tower", "ut austin": "tower", "campus": "tower", "ut campus": "tower", "ut tower": "tower",
                  "tower": "tower", "main building": "tower", "university of texas": "tower",
                  "gdc": "gdc", "gates dell complex": "gdc", "pcl": "pcl", "perry castaneda library": "pcl",
                  "eer": "engineering", "engineering": "engineering", "dell med": "dell_med",
                  "dell medical school": "dell_med", "moody": "moody", "law school": "law", "ut law": "law"}


def _km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (great-circle) distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def _in_austin(lat: float, lng: float) -> bool:
    (s, w), (n, e) = config.AUSTIN_BOUNDS
    return s <= lat <= n and w <= lng <= e


def _google_place_search(query: str) -> dict:
    """Google Places Text Search, biased to Austin; cached per query, at most PLACE_SEARCH_MONTHLY_CAP paid calls."""
    import hashlib
    import os
    from datetime import date
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if not key:
        return {"error": "place lookup is not configured on this server (no GOOGLE_MAPS_API_KEY)"}
    q = " ".join(query.lower().split())
    path = config.PLACE_SEARCH_DIR / f"{hashlib.sha1(q.encode()).hexdigest()[:16]}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    log = config.PLACE_SEARCH_DIR / "calls.log"
    month = date.today().strftime("%Y-%m")
    used = sum(line.startswith(month) for line in log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
    if used >= config.PLACE_SEARCH_MONTHLY_CAP:
        return {"error": "monthly limit of place lookups reached; ask the user for a property name or ZIP code"}
    import requests
    (s, w), (n, e) = config.AUSTIN_BOUNDS
    r = requests.post("https://places.googleapis.com/v1/places:searchText", timeout=20, headers={
        "X-Goog-Api-Key": key, "X-Goog-FieldMask": "places.displayName,places.formattedAddress,places.location"},
        json={"textQuery": query, "pageSize": 3, "locationBias": {"rectangle": {
            "low": {"latitude": s, "longitude": w}, "high": {"latitude": n, "longitude": e}}}})
    config.PLACE_SEARCH_DIR.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{date.today().isoformat()}\t{r.status_code}\t{q}\n")
    if r.status_code != 200:
        return {"error": f"place lookup failed (HTTP {r.status_code})"}
    result = {"query": query, "places": [
        {"name": p.get("displayName", {}).get("text"), "address": p.get("formattedAddress"),
         "lat": p["location"]["latitude"], "lng": p["location"]["longitude"]}
        for p in r.json().get("places", []) if "location" in p]}
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def _is_area_name(text: str) -> bool:
    """True when text is a place name of the system prompt's area guide ('The Domain', 'Mueller', 'Hyde Park') and
    does not say it means an apartment."""
    from src.agent.prompt import SYSTEM_PROMPT
    words = WORD.findall(text.lower())
    if not words or {"apartment", "apartments", "apts", "apt"} & set(words):
        return False
    guide = SYSTEM_PROMPT.split("## Area guide")[-1].lower()
    core = [w for w in words if w not in ("the", "area", "near", "in")]
    return bool(core) and f" {' '.join(core)}" in " " + " ".join(WORD.findall(guide)) + " "


def locate_place(place: str) -> dict:
    """Where a place is: a property of the database, a UT campus point, or (Google) any other place in Austin.
    Returns {"status": "found", "place": {...}} or the resolve / lookup status to show the user."""
    text = (place or "").strip()
    if not text:
        return {"status": "not_found", "hint": "No place given."}
    key = " ".join(WORD.findall(text.lower()))
    if key in CAMPUS_ALIASES or key in config.CAMPUS_POINTS:
        label, lat, lng = config.CAMPUS_POINTS[CAMPUS_ALIASES.get(key, key)]
        return {"status": "found", "place": {"name": label, "source": "UT campus point", "lat": lat, "lng": lng}}
    conn = _db()
    if SHORT_ID.match(text) or text.startswith("ChIJ"):
        s = _summary(conn, text)
        conn.close()
        if "error" in s:
            return {"status": "not_found", "hint": s["error"]}
        return {"status": "found", "place": {"name": s["name"], "address": s["address"], "source": "property",
                                             "id": s["property_id"], "lat": s["lat"], "lng": s["lng"]}}
    conn.close()
    r = resolve_property(text)
    if r["status"] == "match" and _is_area_name(text):
        # "The Domain", "Mueller": an area that also names a property ("Residences at the Domain") -> the place first
        g = _google_place_search(f"{text}, Austin, TX")
        places = [p for p in g.get("places", []) if _in_austin(p["lat"], p["lng"])]
        if places:
            return {"status": "found", "place": {**places[0], "source": "Google Maps search"},
                    "hint": f"Taken as the area / place '{text}', not the property {r['candidates'][0]['name']}: "
                            "say so in the answer."}
    if r["status"] == "match":
        c = r["candidates"][0]
        conn = _db()
        s = dict(conn.execute("SELECT lat, lng FROM property_summary WHERE property_id = ?", (c["id"],)).fetchone())
        conn.close()
        out = {"status": "found", "place": {"name": c["name"], "address": c["address"], "source": "property",
                                            "id": c["id"], "lat": s["lat"], "lng": s["lng"]}}
        if r.get("interpreted_as"):
            out["interpreted_as"] = r["interpreted_as"]
        return out
    if r["status"] == "confirm":
        return r
    g = _google_place_search(text if "austin" in key else f"{text}, Austin, TX")
    if "error" in g:
        return {"status": "not_found", "hint": g["error"]}
    places = [p for p in g["places"] if _in_austin(p["lat"], p["lng"])]
    if not places:
        return {"status": "not_found", "hint": f"No place called '{text}' found in the Austin area. Ask the user for "
                                              "an address, a nearby landmark or a ZIP code."}
    best = places[0]
    return {"status": "found", "place": {**best, "source": "Google Maps search"},
            "hint": "Google's best match: say which place you used (name and address); if it is a chain or the user "
                    "may have meant another location, mention that they can give an address."}


# --------------------------------------------------------------------------------------------- search_properties
BEDS_PER_UNIT = {"studio": 1, "1b": 1, "2b": 2, "3b": 3, "4b_plus": 4}
SORTS = ["rent", "commute", "rating", "newest", "distance"]
AUSTIN_ZIP = re.compile(r"^787\d\d$")
COMMUTE_NOTES = {"walk": "Walking time on the street network at 4.8 km/h, no waiting at lights.",
                 "bike": "Cycling time on the street network at 16 km/h, no hills.",
                 "transit": "Bus time from Google, weekday 8:30 departure, includes walking to stops."}


def _invalid(param: str, value, allowed) -> dict:
    return {"error": f"{param}: {value!r} is not a valid value; use one of {list(allowed)}"}


def _per_person(s: dict, beds: list[str]) -> dict:
    """Rent per person: whole units split by bedrooms, per-bed prices as they are."""
    out = {}
    for b in beds:
        lo, hi = s[f"rent_min_{b}"], s[f"rent_max_{b}"]
        if lo is None:
            continue
        n = 1 if s["rent_per_bed"] == 1 else BEDS_PER_UNIT[b]
        lo, hi = lo / n, (hi if hi is not None else lo) / n
        out[BED_LABELS[b]] = _money(lo) if round(hi) == round(lo) else f"{_money(lo)}-{_money(hi)}"
    return out


def search_properties(max_rent: float | None = None, max_rent_per_person: float | None = None,
                      bedrooms: list[str] | None = None, per_bed: str = "include", commute_mode: str | None = None,
                      max_commute_min: float | None = None, destination: str = "tower",
                      postal_codes: list[str] | None = None, amenities: list[str] | None = None,
                      avoid_topics: list[str] | None = None, max_topic_neg_rate: float = 0.10,
                      min_google_rating: float | None = None, min_year_built: int | None = None,
                      exclude_management: list[str] | None = None, near: str | None = None,
                      max_distance_km: float | None = None, sort_by: str | None = None, limit: int = 10) -> dict:
    """Filter and rank properties in property_summary (operational, non-senior only); with near, only those within
    max_distance_km (straight line) of that place, nearest first unless sort_by says otherwise.
    Inconsistent or unknown arguments are errors (the model corrects them) rather than silently ignored filters.
    With no result, "zero_results" says how many properties each filter alone excludes."""
    bedrooms, amenities = list(bedrooms or []), list(amenities or [])
    avoid_topics = [_topic_code(t) for t in avoid_topics or []]
    postal_codes = [str(z).strip() for z in postal_codes or []]
    for name, values, allowed in (("bedrooms", bedrooms, BEDROOMS), ("amenities", amenities, AMENITIES),
                                  ("avoid_topics", avoid_topics, TOPICS)):
        for v in values:
            if v not in allowed:
                return _invalid(name, v, allowed)
    for z in postal_codes:
        if not AUSTIN_ZIP.match(z):
            return {"error": f"postal_codes: {z!r} is not an Austin ZIP code (they look like 78705)"}
    if per_bed not in ("include", "exclude", "only"):
        return _invalid("per_bed", per_bed, ["include", "exclude", "only"])
    if commute_mode is not None and commute_mode not in MODES:
        return _invalid("commute_mode", commute_mode, MODES)
    if destination not in DESTINATIONS:
        return _invalid("destination", destination, DESTINATIONS)
    if sort_by is not None and sort_by not in SORTS:
        return _invalid("sort_by", sort_by, SORTS)
    if max_commute_min is not None and commute_mode is None:
        return {"error": "max_commute_min needs commute_mode (walk, bike or transit)"}
    if (max_distance_km is not None or sort_by == "distance") and not near:
        return {"error": "max_distance_km and sort_by='distance' need near (the place to measure from)"}
    if max_rent is not None and max_rent_per_person is not None:
        return {"error": "give max_rent (budget for a whole unit) or max_rent_per_person (budget of one person "
                         "sharing a unit), not both"}
    if max_rent_per_person is not None and not bedrooms:
        return {"error": "max_rent_per_person needs bedrooms, e.g. ['2b'] for one room in a 2-bedroom"}
    limit = max(1, min(int(limit), 25))
    anchor = located = None
    if near:
        located = locate_place(near)
        if located["status"] != "found":
            return {"error": f"could not locate '{near}'", "locate": located}
        anchor = located["place"]
        max_distance_km = float(max_distance_km or config.NEAR_DEFAULT_KM)
    sort_by = sort_by or ("distance" if anchor else "rent")

    assumptions = ["Senior communities and closed properties are never included.", PRICE_NOTE.format(date="2026-11-27")]
    conds = []  # (label, sql, params): every filter, so a zero result can say which one excludes everything
    rent_cols = [f"s.rent_min_{b}" for b in bedrooms] or ["s.rent_min_any"]
    rent_expr = f"MIN({', '.join(f'COALESCE({c}, 1e9)' for c in rent_cols)})" if len(rent_cols) > 1 else rent_cols[0]
    if bedrooms:
        conds.append(("bedrooms " + "/".join(bedrooms), "(" + " OR ".join(f"{c} IS NOT NULL" for c in rent_cols) + ")",
                      []))
    if max_rent is not None:
        conds.append((f"max_rent {max_rent:g}", f"{rent_expr} <= ?", [max_rent]))
        assumptions.append("Properties without a listed price for the requested floor plans are left out.")
    if max_rent_per_person is not None:
        x = float(max_rent_per_person)
        parts, ps = [], []
        for b in bedrooms:
            parts.append(f"s.rent_min_{b} <= CASE WHEN s.rent_per_bed = 1 THEN ? ELSE ? END")
            ps += [x, x * BEDS_PER_UNIT[b]]
        conds.append((f"max_rent_per_person {x:g}", "(" + " OR ".join(parts) + ")", ps))
        example = next((b for b in bedrooms if BEDS_PER_UNIT[b] > 1), bedrooms[0])
        assumptions.append(f"Shared budget of {_money(x)} per person: whole units are compared at {_money(x)} x "
                           f"bedrooms (e.g. {BED_LABELS[example]} up to {_money(x * BEDS_PER_UNIT[example])}); "
                           f"student housing priced per bed is compared at {_money(x)} per bed. "
                           "rent_per_person in the results shows the split.")
    if per_bed == "exclude":
        conds.append(("per_bed exclude", "COALESCE(s.rent_per_bed, 0) = 0", []))
        assumptions.append("Student properties priced per bed are left out (whole-unit prices only).")
    elif per_bed == "only":
        conds.append(("per_bed only", "s.rent_per_bed = 1", []))
    commute_col = None
    if commute_mode:
        commute_col = (f"s.{commute_mode}_min_nearest_campus" if destination == "nearest" else
                       f"(SELECT minutes FROM commute_times c WHERE c.place_id = s.place_id "
                       f"AND c.destination = '{destination}' AND c.mode = '{commute_mode}')")
        if max_commute_min is not None:
            conds.append((f"{commute_mode} <= {max_commute_min:g} min to {destination}", f"{commute_col} <= ?",
                          [max_commute_min]))
        assumptions.append(COMMUTE_NOTES[commute_mode])
    if postal_codes:
        conds.append(("ZIP codes " + ",".join(postal_codes), f"s.postal_code IN ({','.join('?' * len(postal_codes))})",
                      postal_codes))
    for a in amenities:
        conds.append((f"amenity {a}", f"s.{AMENITIES[a]} = 1", []))
    if amenities:
        assumptions.append("Amenity filters keep only properties whose apartments.com listing mentions the amenity; "
                           "properties without an amenity list are left out.")
    for t in avoid_topics:
        conds.append((f"avoid {TOPIC_LABELS[t]}", f"s.{t}_neg_rate <= ? AND s.n_lived_reviews >= 5",
                      [max_topic_neg_rate]))
    if avoid_topics:
        assumptions.append(f"Topic filter: at most {max_topic_neg_rate:.0%} of resident reviews negative about "
                           "the topic (review classifier), with at least 5 such reviews.")
    if min_google_rating is not None:
        conds.append((f"min_google_rating {min_google_rating:g}", "s.google_rating >= ?", [min_google_rating]))
    if min_year_built is not None:
        conds.append((f"min_year_built {min_year_built}", "s.year_built >= ?", [min_year_built]))
        assumptions.append("Year built is known for only about half the properties; the others are left out.")
    for m in exclude_management or []:
        conds.append((f"exclude {m}", "COALESCE(s.management_company, '') NOT LIKE ?", [f"%{m}%"]))
    if exclude_management:
        assumptions.append("Properties with an unknown management company are kept (they might still be managed by "
                           "the excluded company).")
    near_label = f"within {max_distance_km:g} km of {anchor['name']}" if anchor else None
    order = {"rent": f"{rent_expr} IS NULL, {rent_expr}",
             "commute": f"{commute_col or 's.walk_min_tower'}",
             "rating": "s.google_rating DESC, s.google_review_count DESC",
             "newest": "s.year_built IS NULL, s.year_built DESC"}.get(sort_by, "s.google_rating DESC")
    conn = _db()

    def fetch(used: list, apply_near: bool = True) -> list[dict]:
        where = ["s.is_operational = 1", "s.is_senior = 0"] + [c[1] for c in used]
        sql = f"SELECT s.* {', ' + commute_col + ' AS commute_min' if commute_col else ''} " \
              f"FROM property_summary s WHERE {' AND '.join(where)} ORDER BY {order}"
        rows = [dict(r) for r in conn.execute(sql, [p for c in used for p in c[2]]).fetchall()]
        if anchor:
            for r in rows:
                r["distance_km"] = _km(anchor["lat"], anchor["lng"], r["lat"], r["lng"])
            rows = [r for r in rows if r["property_id"] != anchor.get("id")
                    and (not apply_near or r["distance_km"] <= max_distance_km)]
            if sort_by == "distance":
                rows.sort(key=lambda r: r["distance_km"])
        return rows

    rows = fetch(conds)
    zero = None
    if not rows and (conds or anchor):
        # funnel: properties left after adding the filters one by one, so the one that empties the list is visible
        funnel = ([[near_label, len(fetch([], True))]] if anchor else []) +                  [[c[0], len(fetch(conds[:i + 1], bool(anchor)))] for i, c in enumerate(conds)]
        zero = {"properties_left_after_each_filter": funnel,
                "hint": "No property passes all filters. The list shows how many are left as each filter is added: "
                        "tell the user which filter(s) leave nothing and offer to relax them; do not invent results."}
    conn.close()
    if anchor:
        assumptions.append(f"Within {max_distance_km:g} km ({max_distance_km / 1.609344:.1f} miles) in a straight "
                           f"line of {anchor['name']}" + (f", {anchor['address']}" if anchor.get("address") else "")
                           + f" (located as: {anchor['source']}); walking distance is longer.")
    results = []
    for r in rows[:limit]:
        results.append(_clean({
            "id": r["property_id"], "name": r["name"], "zip": r["postal_code"],
            "distance_km": round(r["distance_km"], 2) if anchor else None,
            "google_rating": f"{r['google_rating']} ({r['google_review_count']} ratings)",
            "rent": _rents(r, bedrooms or None),
            "rent_per_person": _per_person(r, bedrooms) if max_rent_per_person is not None else None,
            "required_monthly_fees": r["required_monthly_fixed"],
            "minutes_to_ut_tower": _clean({"walk": _minutes(r["walk_min_tower"]),
                                           "bike": _minutes(r["bike_min_tower"]),
                                           "bus": _minutes(r["transit_min_tower"])}),
            "commute_min": _minutes(r.get("commute_min")) if commute_col and destination != "tower" else None,
            "year_built": r["year_built"], "management": r["management_company"],
            "resident_reviews": r["n_lived_reviews"],
            "negative_share": {TOPIC_LABELS[t]: _pct(r[f"{t}_neg_rate"]) for t in avoid_topics},
            "flags": [f for f in _flags(r) if not f.startswith(("SENIOR", "not operational"))]}))
    out = {"matched": len(rows), "returned": len(results), "sorted_by": sort_by,
           "filters": [c[0] for c in conds] + ([near_label] if anchor else []), "assumptions": assumptions,
           "results": results}
    if zero:
        out["zero_results"] = zero
    if anchor:
        out = {"near": {k: v for k, v in anchor.items() if k not in ("lat", "lng", "id")}, **out}
        if located.get("hint"):
            out["near_hint"] = located["hint"]
        if located.get("interpreted_as"):
            out["interpreted_as"] = located["interpreted_as"]
    return out


# ------------------------------------------------------------------- filters the user did not ask for (agent only)
# The small model tends to fill every parameter of search_properties (amenities, ratings, ZIP codes...) and so finds
# nothing. call_tool(..., user_text=...) keeps such a filter only when the user's messages mention it (English or
# Chinese words below); dropped ones are reported in the result. Lists err on the side of keeping a filter.
REQUEST_WORDS = {
    "in_unit_washer_dryer": ["washer", "dryer", "laundry", "w/d", "洗衣", "烘干", "洗烘"],
    "gym": ["gym", "fitness", "workout", "健身"],
    "pool": ["pool", "swim", "泳池", "游泳"],
    "furnished": ["furnish", "furniture", "家具"],
    "pets_allowed": ["pet", "dog", "cat", "宠物", "狗", "猫"],
    "individual_leases": ["individual lease", "by the bed", "per bed", "单独", "按床位"],
    "roommate_matching": ["roommate match", "matching", "匹配"],
    "shuttle_to_campus": ["shuttle", "班车", "校车"],
    "noise": ["quiet", "noise", "noisy", "loud", "安静", "吵", "噪"],
    "safety_security": ["safe", "security", "crime", "theft", "stolen", "package", "安全", "治安", "偷", "包裹"],
    "pests_mold": ["pest", "bug", "roach", "mold", "mice", "rat", "insect", "虫", "蟑螂", "霉", "老鼠"],
    "maintenance_repairs": ["maintenance", "repair", "fix", "维修", "修"],
    "unit_facilities": ["appliance", "a/c", "air con", "internet", "wifi", "wi-fi", "空调", "网络", "电器"],
    "elevators_access": ["elevator", "access", "gate", "电梯", "门禁"],
    "cleanliness": ["clean", "dirty", "trash", "干净", "脏", "卫生"],
    "parking": ["parking", "garage", "car", "停车", "车位"],
    "staff_management": ["staff", "management", "manager", "office", "物业", "管理", "员工"],
    "leasing_process": ["lease", "leasing", "application", "move-in", "签约", "租约", "申请"],
    "fees_deposit": ["fee", "deposit", "charge", "hidden cost", "费", "押金"],
    "amenities": ["amenit", "设施"],
    "unit_building": ["unit", "building", "layout", "房子", "房间", "楼"],
    "location": ["location", "neighborhood", "位置", "地段"],
    "min_google_rating": ["rating", "rated", "star", "review", "reputation", "评分", "星", "好评", "口碑", "评价"],
    "min_year_built": ["new", "modern", "built", "renovat", "新", "年"],
    "commute": ["walk", "bike", "biking", "cycl", "bus", "transit", "commute", "minute", "min ", "close", "near",
                "campus", "school", "class", "gdc", "pcl", "tower", "步行", "走路", "骑", "公交", "巴士", "通勤",
                "分钟", "近", "学校", "校园", "上课"],
    "area": ["west campus", "north campus", "hyde park", "downtown", "east austin", "clarksville", "tarrytown",
             "south austin", "south congress", "mueller", "cherrywood", "riverside", "highland", "north lamar",
             "brentwood", "allandale", "crestview", "north austin", "domain", "arboretum", "northwest hills",
             "east mlk", "zip", "area", "neighborhood", "西校区", "北校区", "市中心", "东奥斯汀", "南奥斯汀", "区域",
             "地区", "社区", "街区"],
}


def _asked(key: str, text: str) -> bool:
    return any(w in text for w in REQUEST_WORDS[key])


def drop_unrequested_filters(args: dict, user_text: str) -> tuple[dict, list[str]]:
    """search_properties arguments without the filters the user's messages never mention, plus what was dropped."""
    text = (user_text or "").lower()
    args, dropped = dict(args), []
    for key, code in (("amenities", str), ("avoid_topics", _topic_code)):
        values = args.get(key) or []
        keep = [v for v in values if code(v) not in REQUEST_WORDS or _asked(code(v), text)]
        gone = [v for v in values if v not in keep]
        if gone:
            dropped.append(f"{key}: {', '.join(gone)}")
            args[key] = keep
    for key in ("min_google_rating", "min_year_built"):
        if args.get(key) is not None and not _asked(key, text):
            dropped.append(f"{key} {args.pop(key)}")
    if args.get("max_commute_min") is not None and not _asked("commute", text):
        dropped.append(f"max_commute_min {args.pop('max_commute_min')} ({args.get('commute_mode') or 'no mode'})")
        if args.get("sort_by") != "commute":
            args.pop("commute_mode", None)
    zips = args.get("postal_codes") or []
    if zips and not (_asked("area", text) or any(z in text for z in map(str, zips))):
        dropped.append(f"postal_codes {', '.join(map(str, zips))}")
        args.pop("postal_codes")
    gone = [m for m in args.get("exclude_management") or [] if str(m).lower() not in text]
    if gone:
        dropped.append(f"exclude_management: {', '.join(gone)}")
        args["exclude_management"] = [m for m in args["exclude_management"] if m not in gone]
    return args, dropped


# --------------------------------------------------------------------------------------------- get_property
def get_property(property_id: str, include_floor_plans: bool = False) -> dict:
    """Facts about one property: prices, fees, building, amenities, ratings, review topics, commute, nearby."""
    conn = _db()
    s = _summary(conn, property_id)
    if "error" in s:
        conn.close()
        return s
    out = {"id": s["property_id"], "name": s["name"], "address": s["address"], "website": s["website"],
           "apartments_com": s["ac_url"], "flags": _flags(s),
           "building": _clean({k: s[k] for k in ("year_built", "stories", "total_units", "management_company",
                                                 "lease_terms")}),
           "ratings": _clean({"google": f"{s['google_rating']} ({s['google_review_count']} ratings)",
                              "apartmentratings": s["ar_rating"] and f"{s['ar_rating']} ({s['ar_review_count']} reviews)",
                              "apartmentratings_aspects_1to5": _clean({
                                  "maintenance": s["ar_maintenance"], "quietness": s["ar_noise"],
                                  "safety": s["ar_safety"], "office staff": s["ar_office_staff"]})}),
           "amenities": _amenities(s)}
    if s["rent_min_any"] is not None:
        out["prices"] = _clean({"rent": _rents(s), "per_bed": bool(s["rent_per_bed"]) or None,
                                "available_units": s["available_units"], "earliest_available": s["earliest_available"],
                                "note": PRICE_NOTE.format(date=s["price_snapshot_date"])})
    else:
        out["prices"] = {"note": "no price data; check the website"}
    out["fees"] = _clean({"required_monthly_fixed": s["required_monthly_fixed"] and _money(s["required_monthly_fixed"]),
                          "usage_based_utilities_extra": bool(s["has_variable_utilities"]) or None,
                          "parking_monthly_from": s["parking_fee_monthly_min"] and _money(s["parking_fee_monthly_min"]),
                          "pet_rent_monthly_from": s["pet_rent_monthly_min"] and _money(s["pet_rent_monthly_min"]),
                          "pet_one_time_total": s["pet_one_time_total"] and _money(s["pet_one_time_total"])})
    if s["ac_listing_id"]:
        fees = conn.execute(
            "SELECT DISTINCT category, name, amount_text FROM ac_fees WHERE listing_id = ? AND category IN "
            "('required', 'parking', 'pet') AND snapshot_date = (SELECT MAX(snapshot_date) FROM ac_fees "
            "WHERE listing_id = ?) AND amount_text IS NOT NULL", (s["ac_listing_id"], s["ac_listing_id"])).fetchall()
        if fees:
            out["fees"]["items"] = [f"{f['category']}: {f['name']} {f['amount_text']}" for f in fees][:20]
        if include_floor_plans:
            plans = conn.execute(
                "SELECT plan_name, beds, baths, sqft_min, rent_min, rent_max, available_units FROM ac_floor_plans "
                "WHERE listing_id = ? AND snapshot_date = ? ORDER BY beds, rent_min",
                (s["ac_listing_id"], s["price_snapshot_date"])).fetchall()
            out["floor_plans"] = [_clean(dict(p)) for p in plans[:30]]
    if not out["fees"]:
        out["fees"] = {"note": "no fee data"}
    out["resident_reviews"] = {
        "count": s["n_lived_reviews"],
        "main_complaints": [{k: t[k] for k in ("topic", "share")} for t in _topics(s, "neg")],
        "main_praise": [{k: t[k] for k in ("topic", "share")} for t in _topics(s, "pos")],
        "note": "share = fraction of resident reviews (Google, 2022+) negative / positive about the topic, by a "
                "classifier. research_property gives quotes."}
    out["minutes_to_campus"] = _commute(conn, s["place_id"])
    out["commute_note"] = ("walk/bike on the street network without waiting; transit = bus from Google, weekday "
                           "8:30, missing = no route. Points: " +
                           ", ".join(f"{k} = {v[0]}" for k, v in config.CAMPUS_POINTS.items()))
    nearby = conn.execute("SELECT category, COUNT(*) AS n, MIN(distance_m) AS nearest_m FROM nearby_pois "
                          "WHERE place_id = ? GROUP BY category", (s["place_id"],)).fetchall()
    out["nearby_within_2km"] = {r["category"]: f"{r['n']}{'+' if r['n'] >= 20 else ''} places, nearest "
                                               f"{r['nearest_m']:.0f} m" for r in nearby}
    conn.close()
    return _clean(out)


# --------------------------------------------------------------------------------------------- review evidence
TOPIC_WORDS = {
    "maintenance_repairs": "maintenance repair fix work order a/c ac air condition leak broken plumb heater heat",
    "unit_facilities": "wifi wi-fi internet appliance washer dryer fridge dishwasher oven stove closet cabinet window",
    "elevators_access": "elevator gate fob key lock door garage access",
    "pests_mold": "roach cockroach bug pest mold mildew rat mice mouse ant insect",
    "noise": "noise noisy loud quiet thin wall neighbor party music stomp",
    "cleanliness": "clean dirty trash smell filth hallway garbage",
    "safety_security": "safe unsafe security crime theft stolen break police package homeless",
    "parking": "parking park garage tow car spot",
    "staff_management": "staff management manager office leasing agent rude friendly helpful responsive",
    "leasing_process": "lease leasing application move-in move in tour sign renew",
    "fees_deposit": "fee deposit charge rent increase refund bill utilit",
    "amenities": "pool gym amenit rooftop study lounge package locker",
    "unit_building": "unit apartment floor plan layout space view building spacious small old",
    "location": "location close to campus walk downtown area neighborhood nearby located",
}
SENT = re.compile(r"(?<=[.!?])\s+")


def _excerpt(text: str, topic: str | None = None, n: int = 600) -> str:
    """The review, or for long ones a window starting at the first sentence about the topic."""
    from src.analysis.text import clean_text
    t = " ".join(clean_text(text).split())
    if len(t) <= n:
        return t
    sents = SENT.split(t)
    start = 0
    if topic:
        words = TOPIC_WORDS[topic].split()
        start = next((i for i, x in enumerate(sents) if any(w in x.lower() for w in words)), 0)
    out = ("... " if start else "") + " ".join(sents[start:])
    return out if len(out) <= n else out[:n].rsplit(" ", 1)[0] + " ..."


EVIDENCE_SQL = (  # CROSS JOIN fixes the join order: this property's reviews first, then their labels
    "FROM reviews r CROSS JOIN review_labels l CROSS JOIN review_topics t "
    "WHERE r.place_id = ? AND r.source = 'google_maps' AND l.source = r.source AND l.review_id = r.review_id "
    "AND l.model_version = ? AND l.review_type = 'lived_experience' AND t.source = r.source "
    "AND t.review_id = r.review_id AND t.model_version = l.model_version AND t.topic = ? AND t.label = ?")


def _evidence(conn, place_id, topic, polarity, since, k, exclude=()) -> tuple[int, list]:
    args = (place_id, config.REVIEW_MODEL_VERSION, topic, polarity)
    total = conn.execute("SELECT COUNT(*) " + EVIDENCE_SQL, args).fetchone()[0]
    rows = conn.execute("SELECT r.review_id, substr(r.posted_at, 1, 10) AS date, r.rating, r.text " + EVIDENCE_SQL +
                        " AND (? IS NULL OR r.posted_at >= ?) ORDER BY r.posted_at DESC LIMIT ?",
                        args + (since, since, k + len(exclude))).fetchall()
    rows = [r for r in rows if r["review_id"] not in exclude][:k]
    return total, rows


def _quotes(conn, place_id, topic, polarity, k, used: set, n_chars: int = 600) -> list[dict]:
    """Dated quotes about a topic; a review is used for one topic only."""
    _, rows = _evidence(conn, place_id, topic, polarity, None, k, used)
    used.update(r["review_id"] for r in rows)
    return [{"date": r["date"], "stars": _minutes(r["rating"]), "quote": _excerpt(r["text"], topic, n_chars)}
            for r in rows]


def get_review_evidence(property_id: str, topic: str, polarity: str = "neg", since: str | None = None,
                        k: int = 4) -> dict:
    """Recent reviews of one property that the classifier labeled negative / positive about a topic."""
    topic = _topic_code(topic)
    if topic not in TOPICS:
        return {"error": f"topic must be one of {TOPICS}"}
    if polarity not in ("neg", "pos"):
        return {"error": "polarity must be 'neg' or 'pos'"}
    conn = _db()
    s = _summary(conn, property_id)
    if "error" in s:
        conn.close()
        return s
    total, rows = _evidence(conn, s["place_id"], topic, polarity, since, max(1, min(int(k), 10)))
    conn.close()
    return {"property": s["name"], "topic": TOPIC_LABELS[topic],
            "polarity": {"neg": "negative", "pos": "positive"}[polarity], "reviews_with_this_label": total,
            "note": "Most recent resident reviews labeled by the review classifier; labels can be wrong, so check "
                    "that the quote really supports the point before using it.",
            "reviews": [{"date": r["date"], "stars": _minutes(r["rating"]), "quote": _excerpt(r["text"], topic)}
                        for r in rows]}


# --------------------------------------------------------------------------------------------- research_property
def research_property(property_id: str) -> dict:
    """One-call evidence pack for 'what are the pros and cons of X': key facts plus quotes for the main topics."""
    conn = _db()
    s = _summary(conn, property_id)
    if "error" in s:
        conn.close()
        return s
    used: set = set()
    out = {
        "id": s["property_id"], "name": s["name"], "address": s["address"], "flags": _flags(s),
        "year_built": s["year_built"], "management": s["management_company"],
        "google_rating": f"{s['google_rating']} ({s['google_review_count']} ratings)",
        "rating_trend": _trend(conn, s["place_id"]),
        "rent": _rents(s), "price_note": s["rent_min_any"] is not None and PRICE_NOTE.format(
            date=s["price_snapshot_date"]) or "no price data",
        "apartments_com": s["ac_url"],
        "required_monthly_fees": s["required_monthly_fixed"] and _money(s["required_monthly_fixed"]),
        "amenities": _amenities(s),
        "minutes_to_ut_tower": _clean({"walk": _minutes(s["walk_min_tower"]), "bike": _minutes(s["bike_min_tower"]),
                                       "bus": _minutes(s["transit_min_tower"])}),
        "resident_reviews": s["n_lived_reviews"],
        "main_complaints": [{"topic": t["topic"], "share_negative": t["share"],
                             "quotes": _quotes(conn, s["place_id"], t["code"], "neg", 2, used)}
                            for t in _topics(s, "neg")],
        "main_praise": [{"topic": t["topic"], "share_positive": t["share"],
                         "quotes": _quotes(conn, s["place_id"], t["code"], "pos", 2, used)}
                        for t in _topics(s, "pos")],
        "note": "Shares are fractions of resident reviews (classifier labels). get_property has fee items and "
                "minutes to every campus point; get_review_evidence / search_reviews give more quotes."}
    conn.close()
    return _clean(out)


# --------------------------------------------------------------------------------------------- compare_properties
def compare_properties(property_ids: list[str], bedrooms: list[str] | None = None) -> dict:
    """Side-by-side table of 2-5 properties, built in code, plus dated quotes for each main complaint."""
    if not 2 <= len(property_ids or []) <= 5:
        return {"error": "give 2 to 5 properties"}
    beds = [b for b in (bedrooms or []) if b in BEDROOMS] or None
    conn = _db()
    props, errors = [], []
    for ref in property_ids:
        s = _summary(conn, ref)
        (errors if "error" in s else props).append(s)
    if errors:
        conn.close()
        return {"error": "some properties were not found", "details": errors}

    def cell(v, missing="no data"):
        return missing if v in (None, "", {}) else str(v)

    def yes_no(v):
        return {1: "yes", 0: "not listed"}.get(v, "no data")

    rows = {}  # dimension -> one cell per property
    trends = {}
    for s in props:
        rent = _rents(s, beds)
        trend = {t["period"]: t for t in _trend(conn, s["place_id"])}
        recent, earlier = trend.get("last 12 months"), trend.get("earlier (2022+)")
        trends[s["name"]] = (recent, earlier)
        add = lambda k, v: rows.setdefault(k, []).append(v)  # noqa: E731
        add("ZIP", s["postal_code"])
        add("Google rating", f"{s['google_rating']} ({s['google_review_count']})")
        add("Avg stars, last 12 months vs earlier",
            f"{recent['avg_stars'] if recent else '-'} ({recent['reviews'] if recent else 0}) vs "
            f"{earlier['avg_stars'] if earlier else '-'} ({earlier['reviews'] if earlier else 0})")
        add("Year built", cell(s["year_built"] and int(s["year_built"])))
        add("Rent" + (" (per bed)" if s["rent_per_bed"] == 1 else ""),
            "; ".join(f"{k} {v}" for k, v in rent.items()) or "no price data")
        add("Required monthly fees", cell(s["required_monthly_fixed"] and _money(s["required_monthly_fixed"]),
                                          "none listed" if s["fees_listed"] else "no data")
            + (" + usage-based utilities" if s["has_variable_utilities"] == 1 else ""))
        add("Parking per month from", cell(s["parking_fee_monthly_min"] and _money(s["parking_fee_monthly_min"]),
                                           "no data" if not s["fees_listed"] else "not listed"))
        add("Walk / bike / bus to UT Tower (min)",
            " / ".join(cell(_minutes(s[f"{m}_min_tower"]), "-") for m in MODES))
        add("In-unit washer/dryer", yes_no(s["has_in_unit_wd"]))
        add("Gym / pool", f"{yes_no(s['has_gym'])} / {yes_no(s['has_pool'])}")
        add("Pets", "allowed" if s["pets_allowed"] == 1 else "no data")
        add("Resident reviews", s["n_lived_reviews"])
        add("Main complaints (share negative)",
            "; ".join(f"{t['topic']} {t['share']}" for t in _topics(s, "neg")) or "none stands out")
        add("Main praise (share positive)",
            "; ".join(f"{t['topic']} {t['share']}" for t in _topics(s, "pos", 2)) or "none stands out")
    header = "| | " + " | ".join(f"{s['name']} ({s['property_id']})" for s in props) + " |"
    table = "\n".join([header, "|---" * (len(props) + 1) + "|"] +
                      [f"| {k} | " + " | ".join(str(v) for v in vals) + " |" for k, vals in rows.items()])

    # the differences that matter, computed here so the model does not have to (and does not inflate tiny gaps)
    def diff(key, label, fmt, small, higher_is_better=False):
        vals = sorted((key(s), s["name"]) for s in props if key(s) is not None)
        if len(vals) < 2:
            return None
        (lo, lo_name), (hi, hi_name) = vals[0], vals[-1]
        if hi - lo <= small:
            return f"{label}: similar ({fmt(lo)} to {fmt(hi)})"
        best_v, best_n, worst_v, worst_n = (hi, hi_name, lo, lo_name) if higher_is_better else (lo, lo_name, hi, hi_name)
        return f"{label}: best {best_n} ({fmt(best_v)}), worst {worst_n} ({fmt(worst_v)})"

    minutes = lambda v: f"{v:.0f} min"  # noqa: E731
    key_differences = [diff(lambda s, b=b: s[f"rent_min_{b}"], f"Lowest {BED_LABELS[b]} rent", _money, 50)
                       for b in (beds or ["1b"])]
    key_differences += [
        diff(lambda s: (s["required_monthly_fixed"] or 0) if s["fees_listed"] else None,
             "Required monthly fees", _money, 20),
        diff(lambda s: s["walk_min_tower"], "Walk to UT Tower", minutes, 10),
        diff(lambda s: s["bike_min_tower"], "Bike to UT Tower", minutes, 5),
        diff(lambda s: s["transit_min_tower"], "Bus to UT Tower", minutes, 10),
        diff(lambda s: s["year_built"], "Year built", lambda v: f"{v:.0f}", 2, higher_is_better=True),
        diff(lambda s: s["google_rating"], "Google rating", lambda v: f"{v:.1f}", 0.2, higher_is_better=True)]
    key_differences += [f"Usage-based utilities on top of rent: {s['name']}" for s in props
                        if s["has_variable_utilities"] == 1]
    for s, (recent, earlier) in trends.items():
        if recent and earlier and recent["reviews"] >= 10 and earlier["reviews"] >= 10                 and abs(recent["avg_stars"] - earlier["avg_stars"]) >= 0.5:
            word = "improving" if recent["avg_stars"] > earlier["avg_stars"] else "DECLINING"
            key_differences.append(f"Review trend {word} at {s}: average stars {earlier['avg_stars']} before the last "
                                   f"12 months, {recent['avg_stars']} in the last 12 months")
    key_differences = [d for d in key_differences if d]

    used: set = set()
    quotes = {s["name"]: [f'{t["topic"]}: "{q["quote"]}" ({q["date"]}, {q["stars"]} stars)'
                          for t in _topics(s, "neg", 2)
                          for q in _quotes(conn, s["place_id"], t["code"], "neg", 1, used, 220)]
              for s in props}  # preformatted lines: a small model copies them more reliably than it assembles them
    conn.close()
    return {"table_markdown": table, "key_differences": key_differences,
            "complaint_quotes": {k: v for k, v in quotes.items() if v},
            "links": {s["name"]: s["ac_url"] or s["website"] for s in props},
            "notes": [PRICE_NOTE.format(date="2026-11-27"),
                      "Shares are fractions of resident reviews labeled by a classifier; with fewer than about 10 "
                      "reviews they are unreliable.",
                      "'not listed' = the apartments.com amenity list does not mention it; 'no data' = unknown."]}


# --------------------------------------------------------------------------------------------- search_reviews
def search_reviews(query: str, property_ids: list[str] | None = None, since: str | None = None,
                   until: str | None = None, min_rating: int | None = None, max_rating: int | None = None,
                   k: int = 6) -> dict:
    """Hybrid (BM25 + vector) search over review text. The query must be English."""
    from src.retrieval.search import search_reviews as _search
    if re.search(r"[一-鿿]", query):
        return {"error": "query must be English: rewrite the question as English review keywords"}
    place_ids = None
    if property_ids:
        conn = _db()
        found = [_summary(conn, p) for p in property_ids]
        conn.close()
        bad = [f for f in found if "error" in f]
        if bad:
            return {"error": "some properties were not found", "details": bad}
        place_ids = [f["place_id"] for f in found]
    k = max(1, min(int(k), 15))
    hits = _search(query, place_ids=place_ids, since=since, until=until, min_rating=min_rating,
                   max_rating=max_rating, k=k)
    conn = _db()
    ids = dict(conn.execute("SELECT place_id, property_id FROM property_summary").fetchall())
    conn.close()
    results = []
    for h in hits:
        text = h["text"] or h["snippet"]
        results.append(_clean({"property": h["property_name"], "id": ids.get(h["place_id"]), "source": h["source"],
                               "date": (h["posted_at"] or "")[:10], "stars": h["rating"],
                               "quote": h["snippet"] if len(text) > 700 else text}))
    return {"query": query, "returned": len(results), "results": results,
            "note": "Quote with dates; reviews are individual opinions. A result can mention the words without "
                    "describing the problem: check before using it."}


# --------------------------------------------------------------------------------------------- get_nearby
def get_nearby(property_id: str, category: str, limit: int = 8, sort_by: str = "distance",
               min_rating_count: int = 0) -> dict:
    """Places near a property (Google Places, within 2 km, at most 20 per category)."""
    if category not in CATEGORIES:
        return {"error": f"category must be one of {CATEGORIES}"}
    order = "distance_m" if sort_by == "distance" else "rating IS NULL, rating DESC, user_rating_count DESC"
    conn = _db()
    s = _summary(conn, property_id)
    if "error" in s:
        conn.close()
        return s
    rows = conn.execute(f"SELECT name, primary_type, distance_m, rating, user_rating_count, price_level, address "
                        f"FROM nearby_pois WHERE place_id = ? AND category = ? "
                        f"AND COALESCE(user_rating_count, 0) >= ? ORDER BY {order} LIMIT ?",
                        (s["place_id"], category, min_rating_count, max(1, min(int(limit), 20)))).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM nearby_pois WHERE place_id = ? AND category = ?",
                         (s["place_id"], category)).fetchone()[0]
    conn.close()
    return {"property": s["name"], "category": category, "found_within_2km": f"{total}+" if total >= 20 else total,
            "note": "Straight-line distance from the property; Google lists at most the 20 nearest per category.",
            "results": [_clean(dict(r)) for r in rows]}


# --------------------------------------------------------------------------------------------- run_sql
def run_sql(sql: str, max_rows: int = 50) -> dict:
    """Read-only SELECT over the agent-facing tables, for open questions the other tools can't answer."""
    q = sql.strip().rstrip(";")
    if ";" in q or not re.match(r"(?is)^\s*(select|with)\b", q):
        return {"error": "only a single SELECT (or WITH ... SELECT) statement is allowed"}

    def authorizer(action, arg1, arg2, db, source):
        if action == sqlite3.SQLITE_READ and arg1 not in SQL_TABLES and not arg1.startswith("sqlite_"):
            return sqlite3.SQLITE_DENY
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    conn = _db()
    conn.set_authorizer(authorizer)
    steps = [0]

    def guard():
        steps[0] += 1
        return 1 if steps[0] > 2000 else 0  # about 2 s of work at most
    conn.set_progress_handler(guard, 10000)
    try:
        cur = conn.execute(f"SELECT * FROM ({q}) LIMIT {max(1, min(int(max_rows), 200))}")
        cols = [d[0] for d in cur.description]
        rows = [[round(v, 3) if isinstance(v, float) else v for v in r] for r in cur.fetchall()]
    except sqlite3.Error as e:
        return {"error": f"{type(e).__name__}: {e}. Allowed tables: {sorted(SQL_TABLES)}"}
    finally:
        conn.close()
    return {"columns": cols, "rows": rows, "row_count": len(rows)}


# --------------------------------------------------------------------------------------------- schemas
def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


PROPERTY = {"type": "string", "description": "Property ID such as 'P373' (from resolve_property or search results)"}
TOPIC_ENUM = {"type": "string", "enum": TOPICS,
              "description": "; ".join(f"{k} = {v}" for k, v in TOPIC_LABELS.items())}

TOOLS = [
    {"name": "resolve_property",
     "description": "Find a property's ID from the name the user wrote (handles typos and partial names). Call it "
                    "first whenever the user names a property. If status is 'ambiguous', ask the user which "
                    "candidate they mean unless the context decides it.",
     "parameters": _obj({"name": {"type": "string", "description": "Property name as written by the user"}},
                        ["name"])},
    {"name": "search_properties",
     "description": "Search and rank apartment communities near UT Austin with hard filters. Use it for 'find me "
                    "an apartment...' questions, and with near for 'apartments near <place>' (another property, a "
                    "store, an office, a park, an address): do not imitate a location with commute or ZIP filters. "
                    "Pass ONLY the filters the user asked for (leave the others out; never add amenities, ratings, "
                    "years, ZIP codes or topics on your own). If nothing matches, the result shows which filter "
                    "leaves nothing. Results never include senior communities or closed properties. "
                    "Report the returned 'assumptions' in the answer. Student housing is usually priced per bed: "
                    "use per_bed='exclude' when the user wants a whole unit for themselves, 'only' when they ask "
                    "for student housing / individual leases.",
     "parameters": _obj({
         "max_rent": {"type": "number", "description": "Monthly rent ceiling in USD for the whole unit (lowest "
                                                       "listed rent of the requested floor plans must be at or below "
                                                       "it). Not for shared units: use max_rent_per_person"},
         "max_rent_per_person": {"type": "number", "description": "Budget of ONE person sharing a unit ('one room in "
                                                                  "a 2b2b', 'with a roommate, 1200 each'): whole units "
                                                                  "are compared at this x bedrooms, per-bed student "
                                                                  "housing at this. Needs bedrooms"},
         "bedrooms": {"type": "array", "items": {"type": "string", "enum": BEDROOMS},
                      "description": "Acceptable floor plans, e.g. ['studio','1b'] for one person living alone"},
         "per_bed": {"type": "string", "enum": ["include", "exclude", "only"]},
         "commute_mode": {"type": "string", "enum": MODES},
         "max_commute_min": {"type": "number", "description": "Maximum one-way minutes to the destination"},
         "destination": {"type": "string", "enum": DESTINATIONS,
                         "description": "Campus point: tower (UT Tower, default), engineering (EER), gdc (computer "
                                        "science), pcl (library, near McCombs), dell_med, moody, law; nearest = the "
                                        "closest of these"},
         "postal_codes": {"type": "array", "items": {"type": "string"},
                          "description": "ZIP codes, e.g. 78705 = West Campus / North Campus, 78751 = Hyde Park"},
         "amenities": {"type": "array", "items": {"type": "string", "enum": list(AMENITIES)}},
         "avoid_topics": {"type": "array", "items": TOPIC_ENUM,
                          "description": "Keep only properties with few negative resident reviews on these topics, "
                                         "e.g. noise for 'quiet', safety_security for 'safe'"},
         "max_topic_neg_rate": {"type": "number", "description": "Default 0.10"},
         "min_google_rating": {"type": "number"},
         "min_year_built": {"type": "integer", "description": "For 'new' use 2015 unless the user says otherwise"},
         "exclude_management": {"type": "array", "items": {"type": "string"},
                                "description": "Management companies to exclude, e.g. ['Greystar']"},
         "near": {"type": "string", "description": "Only properties near this place, as the user named it: a property "
                                                  "(ID or name), a campus building, or any place in Austin (e.g. "
                                                  "'The Domain', 'H-E-B Mueller', 'Tesla Giga Texas', an address). "
                                                  "Results are nearest first"},
         "max_distance_km": {"type": "number", "description": f"With near: straight-line radius, default "
                                                              f"{config.NEAR_DEFAULT_KM:g} km"},
         "sort_by": {"type": "string", "enum": ["rent", "commute", "rating", "newest", "distance"],
                     "description": "Default: distance with near, else rent"},
         "limit": {"type": "integer", "description": "Default 10, max 25"}})},
    {"name": "get_property",
     "description": "Facts about ONE property: rent by bedroom count (one snapshot), fees and fee items, building, "
                    "amenities, ratings, main complaint / praise topics, minutes to each campus point by walk / bike "
                    "/ bus, counts of nearby places. For a specific factual question about one property.",
     "parameters": _obj({"property_id": PROPERTY,
                         "include_floor_plans": {"type": "boolean",
                                                 "description": "Also list individual floor plans (long); only when "
                                                                "the user asks about specific plans or sizes"}},
                        ["property_id"])},
    {"name": "research_property",
     "description": "Evidence pack for an open question about ONE property ('is X good?', 'pros and cons of X', "
                    "'should I live at X?'): key facts, rating trend, main complaints and praise with dated review "
                    "quotes. Prefer it over several separate calls for such questions.",
     "parameters": _obj({"property_id": PROPERTY}, ["property_id"])},
    {"name": "compare_properties",
     "description": "Compare 2-5 properties side by side: returns a ready markdown table (rent, fees, year built, "
                    "commute to UT Tower, amenities, ratings, main complaints), the key differences and one dated "
                    "complaint quote per main complaint. ALWAYS use it when the user compares properties; present "
                    "the table and base the conclusion on it.",
     "parameters": _obj({
         "property_ids": {"type": "array", "items": {"type": "string"}, "description": "2-5 property IDs"},
         "bedrooms": {"type": "array", "items": {"type": "string", "enum": BEDROOMS},
                      "description": "Only show these floor plans, e.g. ['studio','1b'] for one person"}},
         ["property_ids"])},
    {"name": "get_review_evidence",
     "description": "Most recent reviews of one property labeled negative (or positive) about one topic by the "
                    "review classifier, e.g. topic='maintenance_repairs', polarity='neg' for 'what maintenance "
                    "problems do residents report?'. Use search_reviews instead for specific details that are not "
                    "a topic (e.g. 'package theft', 'gym hours').",
     "parameters": _obj({
         "property_id": PROPERTY, "topic": TOPIC_ENUM,
         "polarity": {"type": "string", "enum": ["neg", "pos"]},
         "since": {"type": "string", "description": "ISO date, e.g. 2025-01-01"},
         "k": {"type": "integer", "description": "Default 4, max 10"}}, ["property_id", "topic"])},
    {"name": "search_reviews",
     "description": "Search resident reviews (Google Maps, ApartmentRatings, apartments.com) by meaning and "
                    "keywords. The query MUST be English review-style keywords (translate Chinese questions), e.g. "
                    "'roaches bugs pest control'. Filter by property_ids for one or a few properties and by date "
                    "for recent experience. Quote with dates.",
     "parameters": _obj({
         "query": {"type": "string"},
         "property_ids": {"type": "array", "items": {"type": "string"}},
         "since": {"type": "string", "description": "ISO date, e.g. 2025-01-01"},
         "until": {"type": "string", "description": "ISO date"},
         "min_rating": {"type": "integer"}, "max_rating": {"type": "integer"},
         "k": {"type": "integer", "description": "Number of reviews, default 6, max 15"}}, ["query"])},
    {"name": "get_nearby",
     "description": "Restaurants, groceries, cafes or entertainment within 2 km of a property (Google Places, "
                    "with ratings).",
     "parameters": _obj({
         "property_id": PROPERTY,
         "category": {"type": "string", "enum": CATEGORIES},
         "limit": {"type": "integer", "description": "Default 8"},
         "sort_by": {"type": "string", "enum": ["distance", "rating"]},
         "min_rating_count": {"type": "integer", "description": "Skip places with fewer Google ratings"}},
         ["property_id", "category"])},
    {"name": "run_sql",
     "description": "Read-only SQLite SELECT for open analytical questions the other tools cannot answer (rankings, "
                    "averages by ZIP code, counts). Tables: property_summary (one row per property, property_id "
                    "P001-P710 and place_id; columns documented in the system prompt), commute_times(place_id, "
                    "destination, mode, minutes), nearby_pois(place_id, category, name, distance_m, rating, "
                    "user_rating_count), property_topic_summary(place_id, topic, model_version, n_lived_reviews, "
                    "share_neg, share_pos). Always filter is_senior = 0 and is_operational = 1 when recommending, "
                    "and select property_id and name.",
     "parameters": _obj({"sql": {"type": "string"}}, ["sql"])},
]

FUNCTIONS = {"resolve_property": resolve_property, "search_properties": search_properties,
             "get_property": get_property, "research_property": research_property,
             "compare_properties": compare_properties, "get_review_evidence": get_review_evidence,
             "search_reviews": search_reviews, "get_nearby": get_nearby, "run_sql": run_sql}
ALIASES = {"place_id": "property_id", "id": "property_id", "place_ids": "property_ids", "ids": "property_ids"}


ZERO_IS_UNSET = {"max_rent", "max_rent_per_person", "min_google_rating", "min_year_built", "max_commute_min",
                 "max_distance_km"}  # the model writes 0 for "no limit"


def call_tool(name: str, arguments: dict | str, user_text: str | None = None) -> dict:
    """Run a tool by name; errors come back as {"error": ...} so the model can correct itself.
    user_text (the user's messages of the conversation, given by the agent loop): search filters the user never
    mentioned are dropped and listed under "ignored_filters"."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        if name not in FUNCTIONS:
            return {"error": f"unknown tool {name}"}
        args = {ALIASES.get(k, k): v for k, v in args.items()
                if v not in ("", None, []) and not (k in ZERO_IS_UNSET and v == 0)}  # "", [], 0 = not given
        dropped = []
        if name == "search_properties" and user_text is not None:
            args, dropped = drop_unrequested_filters(args, user_text)
        result = FUNCTIONS[name](**args)
        if dropped and isinstance(result, dict):
            result = {"ignored_filters": {"dropped": dropped, "note": "The user did not ask for these filters, so "
                                          "they were not applied. Add one only if the user asks for it."}, **result}
        if name != "resolve_property" and isinstance(result, dict) and "error" not in result:
            # a name passed straight to a tool (resolve_property skipped) that matched only by similarity
            notes = [n for n in (_interpreted_as(ref, r["candidates"][0]["name"])
                                 for ref in _name_refs(args)
                                 for r in [resolve_property(ref)] if r["status"] == "match") if n]
            if notes:
                result = {"interpreted_as": notes, **result}
        return result
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # noqa: BLE001 - any failure is reported back to the model
        return {"error": f"{type(e).__name__}: {e}"}


def property_ids_in(tool_calls: list[dict]) -> list[str]:
    """Property IDs a turn is about, in order (for a map): every ID in the results of the property tools, plus the
    match of resolve_property (its other, merely similar candidates are left out)."""
    ids = []
    for c in tool_calls:
        r = c["result"]
        if c["tool"] == "resolve_property":
            ids += [r["candidates"][0]["id"]] if r.get("status") == "match" else []
        elif c["tool"] != "run_sql":
            ids += re.findall(r"(?<![A-Za-z0-9])P[0-9]{3}(?![0-9])", json.dumps(r, ensure_ascii=False, default=str))
        else:
            cols = [i for i, col in enumerate(r.get("columns", [])) if col == "property_id"]
            ids += [row[cols[0]] for row in r.get("rows", [])] if cols else []
    return list(dict.fromkeys(ids))
