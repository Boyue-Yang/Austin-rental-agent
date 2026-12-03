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


# --------------------------------------------------------------------------------------------- search_properties
def search_properties(max_rent: float | None = None, bedrooms: list[str] | None = None,
                      per_bed: str = "include", commute_mode: str | None = None, max_commute_min: float | None = None,
                      destination: str = "tower", postal_codes: list[str] | None = None,
                      amenities: list[str] | None = None, avoid_topics: list[str] | None = None,
                      max_topic_neg_rate: float = 0.10, min_google_rating: float | None = None,
                      min_year_built: int | None = None, exclude_management: list[str] | None = None,
                      sort_by: str = "rent", limit: int = 10) -> dict:
    """Filter and rank properties in property_summary (operational, non-senior only)."""
    limit = max(1, min(int(limit), 25))
    where, params, assumptions = ["s.is_operational = 1", "s.is_senior = 0"], [], [
        "Senior communities and closed properties are never included.",
        PRICE_NOTE.format(date="2026-11-27")]
    beds = [b for b in (bedrooms or []) if b in BEDROOMS]
    rent_cols = [f"s.rent_min_{b}" for b in beds] or ["s.rent_min_any"]
    rent_expr = f"MIN({', '.join(f'COALESCE({c}, 1e9)' for c in rent_cols)})" if len(rent_cols) > 1 else rent_cols[0]
    if beds:
        where.append("(" + " OR ".join(f"{c} IS NOT NULL" for c in rent_cols) + ")")
    if max_rent is not None:
        where.append(f"{rent_expr} <= ?")
        params.append(max_rent)
        assumptions.append("Properties without a listed price for the requested floor plans are left out.")
    if per_bed == "exclude":
        where.append("COALESCE(s.rent_per_bed, 0) = 0")
        assumptions.append("Student properties priced per bed are left out (whole-unit prices only).")
    elif per_bed == "only":
        where.append("s.rent_per_bed = 1")
    if commute_mode in MODES and max_commute_min is not None:
        if destination == "nearest":
            where.append(f"s.{commute_mode}_min_nearest_campus <= ?")
        else:
            where.append("(SELECT minutes FROM commute_times c WHERE c.place_id = s.place_id "
                         "AND c.destination = ? AND c.mode = ?) <= ?")
            params += [destination, commute_mode]
        params.append(max_commute_min)
        assumptions.append({"walk": "Walking time on the street network at 4.8 km/h, no waiting at lights.",
                            "bike": "Cycling time on the street network at 16 km/h, no hills.",
                            "transit": "Bus time from Google, weekday 8:30 departure, includes walking to stops."
                            }[commute_mode])
    if postal_codes:
        where.append(f"s.postal_code IN ({','.join('?' * len(postal_codes))})")
        params += list(postal_codes)
    for a in amenities or []:
        if a in AMENITIES:
            where.append(f"s.{AMENITIES[a]} = 1")
    if amenities:
        assumptions.append("Amenity filters keep only properties whose apartments.com listing mentions the amenity; "
                           "properties without an amenity list are left out.")
    avoid_topics = [_topic_code(t) for t in avoid_topics or []]
    for t in avoid_topics:
        if t in TOPICS:
            where.append(f"s.{t}_neg_rate <= ? AND s.n_lived_reviews >= 5")
            params.append(max_topic_neg_rate)
    if avoid_topics:
        assumptions.append(f"Topic filter: at most {max_topic_neg_rate:.0%} of resident reviews negative about "
                           "the topic (review classifier), with at least 5 such reviews.")
    if min_google_rating is not None:
        where.append("s.google_rating >= ?")
        params.append(min_google_rating)
    if min_year_built is not None:
        where.append("s.year_built >= ?")
        params.append(min_year_built)
        assumptions.append("Year built is known for only about half the properties; the others are left out.")
    for m in exclude_management or []:
        where.append("COALESCE(s.management_company, '') NOT LIKE ?")
        params.append(f"%{m}%")
    if exclude_management:
        assumptions.append("Properties with an unknown management company are kept (they might still be managed by "
                           "the excluded company).")

    commute_col = None
    if commute_mode in MODES:
        commute_col = (f"s.{commute_mode}_min_nearest_campus" if destination == "nearest" else
                       f"(SELECT minutes FROM commute_times c WHERE c.place_id = s.place_id "
                       f"AND c.destination = '{destination}' AND c.mode = '{commute_mode}')")
    order = {"rent": f"{rent_expr} IS NULL, {rent_expr}",
             "commute": f"{commute_col or 's.walk_min_tower'}",
             "rating": "s.google_rating DESC, s.google_review_count DESC",
             "newest": "s.year_built IS NULL, s.year_built DESC"}.get(sort_by, "s.google_rating DESC")
    sql = f"SELECT s.* {', ' + commute_col + ' AS commute_min' if commute_col else ''} FROM property_summary s " \
          f"WHERE {' AND '.join(where)} ORDER BY {order}"
    conn = _db()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    results = []
    for r in rows[:limit]:
        r = dict(r)
        results.append(_clean({
            "id": r["property_id"], "name": r["name"], "zip": r["postal_code"],
            "google_rating": f"{r['google_rating']} ({r['google_review_count']} ratings)",
            "rent": _rents(r, beds or None), "required_monthly_fees": r["required_monthly_fixed"],
            "minutes_to_ut_tower": _clean({"walk": _minutes(r["walk_min_tower"]),
                                           "bike": _minutes(r["bike_min_tower"]),
                                           "bus": _minutes(r["transit_min_tower"])}),
            "commute_min": _minutes(r.get("commute_min")) if commute_col and destination != "tower" else None,
            "year_built": r["year_built"], "management": r["management_company"],
            "resident_reviews": r["n_lived_reviews"],
            "negative_share": {TOPIC_LABELS[t]: _pct(r[f"{t}_neg_rate"]) for t in (avoid_topics or []) if t in TOPICS},
            "flags": [f for f in _flags(r) if not f.startswith(("SENIOR", "not operational"))]}))
    return {"matched": len(rows), "returned": len(results), "sorted_by": sort_by, "assumptions": assumptions,
            "results": results}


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
                    "an apartment...' questions. Results never include senior communities or closed properties. "
                    "Report the returned 'assumptions' in the answer. Student housing is usually priced per bed: "
                    "use per_bed='exclude' when the user wants a whole unit for themselves, 'only' when they ask "
                    "for student housing / individual leases.",
     "parameters": _obj({
         "max_rent": {"type": "number", "description": "Monthly rent ceiling in USD (lowest listed rent of the "
                                                       "requested floor plans must be at or below it)"},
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
         "sort_by": {"type": "string", "enum": ["rent", "commute", "rating", "newest"]},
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


def call_tool(name: str, arguments: dict | str) -> dict:
    """Run a tool by name; errors come back as {"error": ...} so the model can correct itself."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        if name not in FUNCTIONS:
            return {"error": f"unknown tool {name}"}
        args = {ALIASES.get(k, k): v for k, v in args.items() if v not in ("", None)}  # "" = not given
        result = FUNCTIONS[name](**args)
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
