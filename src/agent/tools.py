"""Tools the agent's LLM can call. Model-independent: plain functions plus JSON Schemas (TOOLS).

    from src.agent.tools import TOOLS, call_tool
    call_tool("resolve_property", {"name": "castillian"})

Every tool reads the database read-only and returns a small JSON-serializable dict (the LLM pays for every token of
a tool result). Business rules live here, not in the prompt: senior communities and closed properties are never
returned by search, per-bed student prices are flagged, unknown values are reported as unknown, and every filter
default the tool applied is listed under "assumptions" so the answer can state it.

Tools: resolve_property, search_properties, get_property, research_property, get_review_evidence,
search_reviews, get_nearby, run_sql.
"""
import json
import re
import sqlite3
from difflib import SequenceMatcher

from src import config

TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]
BEDROOMS = ["studio", "1b", "2b", "3b", "4b_plus"]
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


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _clean(row: dict) -> dict:
    """Drop NULLs and round floats: smaller tool results."""
    def tidy(v):
        if isinstance(v, float):
            return int(v) if v.is_integer() else round(v, 3)
        return v
    return {k: tidy(v) for k, v in row.items() if v is not None}


# --------------------------------------------------------------------------------------------- resolve_property
def _norm(name: str) -> tuple[str, str]:
    words = WORD.findall((name or "").lower().replace("&", " and "))
    core = [w for w in words if w not in GENERIC_WORDS]
    return " ".join(words), " ".join(core or words)


def resolve_property(name: str, limit: int = 5) -> dict:
    """Map a property name as the user wrote it (typos, partial names) to place_ids."""
    full_q, core_q = _norm(name)
    conn = _db()
    rows = conn.execute("SELECT place_id, name, address, postal_code, is_operational, is_senior "
                        "FROM property_summary").fetchall()
    conn.close()
    scored = []
    for r in rows:
        full, core = _norm(r["name"])
        s = max(SequenceMatcher(None, full_q, full).ratio(), SequenceMatcher(None, core_q, core).ratio())
        q_words, c_words = set(core_q.split()), set(core.split())
        if q_words and q_words <= c_words:  # every query word appears in the name ("amli mueller")
            s = max(s, 0.85 + 0.1 * len(q_words) / max(len(c_words), 1))
        scored.append((round(s, 3), r))
    scored.sort(key=lambda x: -x[0])
    top = [_clean({"place_id": r["place_id"], "name": r["name"], "address": r["address"], "match_score": s,
                   "note": ("senior community" if r["is_senior"] else None) or
                           (None if r["is_operational"] else "not operational")})
           for s, r in scored[:limit] if s >= 0.6]
    if not top or top[0]["match_score"] < 0.75:
        status = "not_found"
    elif top[0]["match_score"] >= 0.85 and (len(top) == 1 or top[0]["match_score"] - top[1]["match_score"] >= 0.08):
        status = "match"
    else:
        status = "ambiguous"
    return {"status": status, "candidates": top,
            "hint": {"match": "Use candidates[0].", "ambiguous": "Several names are close: ask the user which one, "
                     "unless the context makes it clear.", "not_found": "Probably not in the database (it covers ~710 "
                     "apartment communities around UT Austin); candidates, if any, are only loosely similar."}[status]}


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
        f"Prices are one snapshot (apartments.com, 2026-11-27); confirm current prices on the listing."]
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
            where.append(f"(SELECT minutes FROM commute_times c WHERE c.place_id = s.place_id "
                         f"AND c.destination = ? AND c.mode = ?) <= ?")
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
    for t in avoid_topics or []:
        if t in TOPICS:
            where.append(f"s.{t}_neg_rate <= ? AND s.n_lived_reviews >= 5")
            params.append(max_topic_neg_rate)
    if avoid_topics:
        assumptions.append(f"Topic filter: at most {max_topic_neg_rate:.0%} of lived-experience reviews negative about "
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
             "newest": "s.year_built IS NULL, s.year_built DESC",
             "reviews_positive": "s.n_lived_reviews < 10, s.staff_management_neg_rate"}.get(sort_by, "s.google_rating DESC")
    sql = f"SELECT s.* {', ' + commute_col + ' AS commute_min' if commute_col else ''} FROM property_summary s " \
          f"WHERE {' AND '.join(where)} ORDER BY {order}"
    conn = _db()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    results = []
    for r in rows[:limit]:
        r = dict(r)
        row = {"place_id": r["place_id"], "name": r["name"], "postal_code": r["postal_code"],
               "google_rating": r["google_rating"], "google_reviews": r["google_review_count"],
               "rents": {b: f"${r[f'rent_min_{b}']:.0f}-{r[f'rent_max_{b}']:.0f}" for b in (beds or BEDROOMS)
                         if r[f"rent_min_{b}"] is not None},
               "rent_per_bed": r["rent_per_bed"], "required_monthly_fees": r["required_monthly_fixed"],
               "walk_min_tower": r["walk_min_tower"], "bike_min_tower": r["bike_min_tower"],
               "transit_min_tower": r["transit_min_tower"], "commute_min": r.get("commute_min"),
               "year_built": r["year_built"], "management": r["management_company"],
               "n_lived_reviews": r["n_lived_reviews"],
               "topic_neg_rates": {t: r[f"{t}_neg_rate"] for t in (avoid_topics or []) if t in TOPICS},
               "flags": [f for f, on in (("price per bed (student housing)", r["rent_per_bed"] == 1),
                                         ("income-restricted units", r["is_income_restricted"] == 1),
                                         ("few reviews", r["n_lived_reviews"] < 10)) if on]}
        results.append(_clean({k: v for k, v in row.items() if v not in ({}, [])}))
    return {"matched": len(rows), "returned": len(results), "sorted_by": sort_by, "assumptions": assumptions,
            "results": results}


# --------------------------------------------------------------------------------------------- get_property
def get_property(place_id: str) -> dict:
    """Everything known about one property: summary, floor plans, fees, review topics, commute, nearby counts."""
    conn = _db()
    s = conn.execute("SELECT * FROM property_summary WHERE place_id = ?", (place_id,)).fetchone()
    if s is None:
        conn.close()
        return {"error": f"unknown place_id {place_id}; use resolve_property first"}
    s = dict(s)
    out = {"place_id": place_id, "name": s["name"], "address": s["address"], "website": s["website"],
           "apartments_com": s["ac_url"], "status": s["status"],
           "flags": [f for f, on in (("SENIOR COMMUNITY: not for students", s["is_senior"] == 1),
                                     ("student housing, prices usually per bed", s["rent_per_bed"] == 1),
                                     ("income-restricted units: eligibility rules apply", s["is_income_restricted"] == 1),
                                     ("not operational", s["is_operational"] == 0)) if on],
           "building": _clean({k: s[k] for k in ("year_built", "stories", "total_units", "management_company",
                                                 "lease_terms")}),
           "ratings": _clean({"google": s["google_rating"], "google_ratings_count": s["google_review_count"],
                              "apartmentratings": s["ar_rating"], "apartmentratings_reviews": s["ar_review_count"],
                              "ar_maintenance": s["ar_maintenance"], "ar_noise": s["ar_noise"],
                              "ar_safety": s["ar_safety"], "ar_office_staff": s["ar_office_staff"]}),
           "scores": _clean({k: s[k] for k in ("walk_score", "transit_score", "bike_score", "sound_score")}),
           "amenities": _clean({a: s[c] for a, c in AMENITIES.items()}),
           "fees_summary": _clean({"required_monthly_fixed": s["required_monthly_fixed"],
                                   "has_usage_based_utilities": s["has_variable_utilities"],
                                   "parking_monthly_min": s["parking_fee_monthly_min"],
                                   "pet_rent_monthly_min": s["pet_rent_monthly_min"],
                                   "pet_one_time_total": s["pet_one_time_total"]})}
    if s["price_source"]:
        out["prices"] = {"source": s["price_source"], "snapshot_date": s["price_snapshot_date"],
                         "available_units": s["available_units"], "earliest_available": s["earliest_available"]}
    if s["ac_listing_id"]:
        plans = conn.execute(
            "SELECT plan_name, beds, baths, sqft_min, sqft_max, rent_min, rent_max, available_units, available_date "
            "FROM ac_floor_plans WHERE listing_id = ? AND snapshot_date = ? ORDER BY beds, rent_min",
            (s["ac_listing_id"], s["price_snapshot_date"])).fetchall()
        out["floor_plans"] = [_clean(dict(p)) for p in plans[:30]]
        if len(plans) > 30:
            out["floor_plans_note"] = f"{len(plans)} floor plans, first 30 shown"
        fees = conn.execute(
            "SELECT category, name, amount_text, period FROM ac_fees WHERE listing_id = ? AND category IN "
            "('required', 'parking', 'pet') AND snapshot_date = (SELECT MAX(snapshot_date) FROM ac_fees "
            "WHERE listing_id = ?) AND amount_text IS NOT NULL", (s["ac_listing_id"], s["ac_listing_id"])).fetchall()
        out["fees"] = [_clean(dict(f)) for f in fees]
    if not out.get("floor_plans") and s["rent_min_any"] is not None:
        out["rent_by_bedrooms"] = {b: f"${s[f'rent_min_{b}']:.0f}-{s[f'rent_max_{b}']:.0f}" for b in BEDROOMS
                                   if s[f"rent_min_{b}"] is not None}
    topics = conn.execute(  # CROSS JOIN fixes the join order: this property's reviews first
        "SELECT t.topic, ROUND(AVG(t.label = 'pos'), 3) AS share_pos, ROUND(AVG(t.label = 'neg'), 3) AS share_neg "
        "FROM reviews r CROSS JOIN review_labels l CROSS JOIN review_topics t "
        "WHERE r.place_id = ? AND l.source = r.source AND l.review_id = r.review_id AND l.model_version = ? "
        "AND l.review_type = 'lived_experience' AND t.source = r.source AND t.review_id = r.review_id "
        "AND t.model_version = l.model_version GROUP BY t.topic",
        (place_id, config.REVIEW_MODEL_VERSION)).fetchall()
    n = s["n_lived_reviews"]
    out["review_topics"] = {"lived_experience_reviews": n,
                            "note": "share of lived-experience reviews (2022+, Google, English) negative / positive "
                                    "about each topic, by a classifier; few reviews = unreliable",
                            "topics": sorted([{"topic": t["topic"], "neg": t["share_neg"], "pos": t["share_pos"]}
                                              for t in topics], key=lambda t: -t["neg"])}
    commute = conn.execute("SELECT destination, mode, minutes FROM commute_times WHERE place_id = ?",
                           (place_id,)).fetchall()
    out["commute_minutes"] = {}
    for c in commute:
        out["commute_minutes"].setdefault(c["destination"], {})[c["mode"]] = c["minutes"]
    out["commute_note"] = ("walk/bike: street network, no waiting; transit: Google, weekday 8:30, null = no route. "
                           "Destinations: " + ", ".join(f"{k} = {v[0]}" for k, v in config.CAMPUS_POINTS.items()))
    nearby = conn.execute("SELECT category, COUNT(*) AS n, MIN(distance_m) AS nearest_m FROM nearby_pois "
                          "WHERE place_id = ? GROUP BY category", (place_id,)).fetchall()
    out["nearby_within_2km"] = {r["category"]: {"count": f"{r['n']}+" if r["n"] >= 20 else r["n"],
                                                "nearest_m": r["nearest_m"]} for r in nearby}
    conn.close()
    return out


# --------------------------------------------------------------------------------------------- search_reviews
def search_reviews(query: str, place_ids: list[str] | None = None, since: str | None = None,
                   until: str | None = None, min_rating: int | None = None, max_rating: int | None = None,
                   k: int = 6) -> dict:
    """Hybrid (BM25 + vector) search over review text. The query must be English."""
    from src.retrieval.search import search_reviews as _search
    if re.search(r"[一-鿿]", query):
        return {"error": "query must be English: rewrite the question as English review keywords"}
    k = max(1, min(int(k), 15))
    hits = _search(query, place_ids=place_ids or None, since=since, until=until, min_rating=min_rating,
                   max_rating=max_rating, k=k)
    results = []
    for h in hits:
        text = h["text"] or h["snippet"]
        results.append(_clean({"property": h["property_name"], "place_id": h["place_id"], "source": h["source"],
                               "date": (h["posted_at"] or "")[:10], "rating": h["rating"],
                               "excerpt": h["snippet"] if len(text) > 700 else text,
                               "has_owner_reply": bool(h["owner_reply"])}))
    return {"query": query, "returned": len(results), "results": results,
            "note": "Quote excerpts with their date; reviews are individual opinions."}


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


def get_review_evidence(place_id: str, topic: str, polarity: str = "neg", since: str | None = None,
                        k: int = 4) -> dict:
    """Recent reviews of one property that the classifier labeled negative / positive about a topic."""
    if topic not in TOPICS:
        return {"error": f"topic must be one of {TOPICS}"}
    if polarity not in ("neg", "pos"):
        return {"error": "polarity must be 'neg' or 'pos'"}
    conn = _db()
    total, rows = _evidence(conn, place_id, topic, polarity, since, max(1, min(int(k), 10)))
    conn.close()
    return {"topic": topic, "polarity": polarity, "total_labeled": total,
            "note": "Most recent Google reviews (lived experience) labeled by the review classifier; labels can be "
                    "wrong, so check that the excerpt really supports the point before quoting it.",
            "reviews": [{"date": r["date"], "rating": r["rating"], "excerpt": _excerpt(r["text"], topic)}
                        for r in rows]}


def research_property(place_id: str) -> dict:
    """One-call evidence pack for 'what are the pros and cons of X': profile plus quotes for the top topics."""
    p = get_property(place_id)
    if "error" in p:
        return p
    topics = p["review_topics"]["topics"]
    n = p["review_topics"]["lived_experience_reviews"]
    conn = _db()
    latest = conn.execute("SELECT MAX(posted_at) FROM reviews WHERE place_id = ? AND source = 'google_maps'",
                          (place_id,)).fetchone()[0]
    trend = conn.execute(
        "SELECT CASE WHEN posted_at >= date(?, '-12 months') THEN 'last_12_months' ELSE 'earlier' END AS period, "
        "COUNT(*) AS reviews, ROUND(AVG(rating), 2) AS avg_stars FROM reviews WHERE place_id = ? "
        "AND source = 'google_maps' AND text IS NOT NULL GROUP BY period", (latest, place_id)).fetchall() \
        if latest else []
    conn.close()
    min_count = max(3, round(0.05 * n))  # a topic must be mentioned by enough reviews to count as a pattern
    neg = [t for t in topics if t["neg"] * n >= min_count][:3]
    pos = sorted([t for t in topics if t["pos"] * n >= min_count], key=lambda t: -t["pos"])[:3]
    used: set = set()
    conn = _db()

    def evidence(t, pol):
        _, rows = _evidence(conn, place_id, t["topic"], pol, None, 2, used)
        used.update(r["review_id"] for r in rows)
        return [{"date": r["date"], "rating": r["rating"], "excerpt": _excerpt(r["text"], t["topic"])} for r in rows]

    out = {
        "name": p["name"], "address": p["address"], "flags": p["flags"], "building": p["building"],
        "ratings": p["ratings"], "rating_trend": [dict(r) for r in trend],
        "prices": p.get("prices"), "rent_by_bedrooms": p.get("rent_by_bedrooms") or {
            b: f"${min(fp['rent_min'] for fp in p['floor_plans'] if fp.get('beds') == i)}+"
            for b, i in (("studio", 0), ("1b", 1), ("2b", 2), ("3b", 3))
            if any(fp.get("beds") == i and fp.get("rent_min") for fp in p.get("floor_plans", []))},
        "fees_summary": p["fees_summary"], "amenities": p["amenities"],
        "commute_minutes_to_tower": p["commute_minutes"].get("tower"), "nearby_within_2km": p["nearby_within_2km"],
        "lived_experience_reviews": n,
        "main_complaints": [{"topic": t["topic"], "share_negative": t["neg"], "examples": evidence(t, "neg")}
                            for t in neg],
        "main_praise": [{"topic": t["topic"], "share_positive": t["pos"], "examples": evidence(t, "pos")}
                        for t in pos],
        "note": "Shares are fractions of lived-experience reviews (classifier labels). Use get_review_evidence or "
                "search_reviews for more detail on one topic, and get_property for floor plans and fee items.",
    }
    conn.close()
    return out


# --------------------------------------------------------------------------------------------- get_nearby
def get_nearby(place_id: str, category: str, limit: int = 8, sort_by: str = "distance",
               min_rating_count: int = 0) -> dict:
    """Places near a property (Google Places, within 2 km, at most 20 per category)."""
    if category not in CATEGORIES:
        return {"error": f"category must be one of {CATEGORIES}"}
    order = "distance_m" if sort_by == "distance" else "rating IS NULL, rating DESC, user_rating_count DESC"
    conn = _db()
    rows = conn.execute(f"SELECT name, primary_type, distance_m, rating, user_rating_count, price_level, address "
                        f"FROM nearby_pois WHERE place_id = ? AND category = ? "
                        f"AND COALESCE(user_rating_count, 0) >= ? ORDER BY {order} LIMIT ?",
                        (place_id, category, min_rating_count, max(1, min(int(limit), 20)))).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM nearby_pois WHERE place_id = ? AND category = ?",
                         (place_id, category)).fetchone()[0]
    conn.close()
    return {"category": category, "found_within_2km": f"{total}+" if total >= 20 else total,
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


TOOLS = [
    {"name": "resolve_property",
     "description": "Find a property's place_id from the name the user wrote (handles typos and partial names). "
                    "Call it before get_property or property-specific review search. If status is 'ambiguous', ask "
                    "the user which candidate they mean unless the context decides it.",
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
         "avoid_topics": {"type": "array", "items": {"type": "string", "enum": TOPICS},
                          "description": "Keep only properties with few negative reviews on these topics, e.g. "
                                         "noise for 'quiet', pests_mold, safety_security, maintenance_repairs"},
         "max_topic_neg_rate": {"type": "number", "description": "Default 0.10"},
         "min_google_rating": {"type": "number"},
         "min_year_built": {"type": "integer", "description": "For 'new' use 2015 unless the user says otherwise"},
         "exclude_management": {"type": "array", "items": {"type": "string"},
                                "description": "Management companies to exclude, e.g. ['Greystar']"},
         "sort_by": {"type": "string", "enum": ["rent", "commute", "rating", "newest"]},
         "limit": {"type": "integer", "description": "Default 10, max 25"}})},
    {"name": "get_property",
     "description": "Full profile of one property by place_id: prices by floor plan (one snapshot), fees, building "
                    "facts, amenities, ratings, review topic profile, commute minutes to campus points, counts of "
                    "nearby places. Use it for questions about one property and, called once per property, for "
                    "comparisons.",
     "parameters": _obj({"place_id": {"type": "string"}}, ["place_id"])},
    {"name": "search_reviews",
     "description": "Search resident reviews (Google Maps, ApartmentRatings, apartments.com) by meaning and "
                    "keywords. The query MUST be English review-style keywords (translate Chinese questions), e.g. "
                    "'roaches bugs pest control'. Filter by place_ids for one or a few properties and by date for "
                    "recent experience. Quote excerpts with their dates.",
     "parameters": _obj({
         "query": {"type": "string"},
         "place_ids": {"type": "array", "items": {"type": "string"}},
         "since": {"type": "string", "description": "ISO date, e.g. 2025-01-01"},
         "until": {"type": "string", "description": "ISO date"},
         "min_rating": {"type": "integer"}, "max_rating": {"type": "integer"},
         "k": {"type": "integer", "description": "Number of reviews, default 6, max 15"}}, ["query"])},
    {"name": "research_property",
     "description": "Evidence pack for an open question about ONE property ('is X good?', 'pros and cons of X', "
                    "'should I live at X?'): profile, prices, fees, commute, nearby counts, rating trend, the main "
                    "complaint topics and main praised topics with dated review quotes. Prefer it over several "
                    "separate calls for such questions.",
     "parameters": _obj({"place_id": {"type": "string"}}, ["place_id"])},
    {"name": "get_review_evidence",
     "description": "Most recent reviews of one property labeled negative (or positive) about one topic by the "
                    "review classifier, e.g. topic='maintenance_repairs', polarity='neg' for 'what maintenance "
                    "problems do residents report?'. Use search_reviews instead for specific details that are not "
                    "a topic (e.g. 'package theft', 'gym hours').",
     "parameters": _obj({
         "place_id": {"type": "string"},
         "topic": {"type": "string", "enum": TOPICS},
         "polarity": {"type": "string", "enum": ["neg", "pos"]},
         "since": {"type": "string", "description": "ISO date, e.g. 2025-01-01"},
         "k": {"type": "integer", "description": "Default 4, max 10"}}, ["place_id", "topic"])},
    {"name": "get_nearby",
     "description": "Restaurants, groceries, cafes or entertainment within 2 km of a property (Google Places, "
                    "with ratings).",
     "parameters": _obj({
         "place_id": {"type": "string"},
         "category": {"type": "string", "enum": CATEGORIES},
         "limit": {"type": "integer", "description": "Default 8"},
         "sort_by": {"type": "string", "enum": ["distance", "rating"]},
         "min_rating_count": {"type": "integer", "description": "Skip places with fewer Google ratings"}},
         ["place_id", "category"])},
    {"name": "run_sql",
     "description": "Read-only SQLite SELECT for open analytical questions the other tools cannot answer (rankings, "
                    "averages by ZIP code, counts). Tables: property_summary (one row per property; columns "
                    "documented in the system prompt), commute_times(place_id, destination, mode, minutes), "
                    "nearby_pois(place_id, category, name, distance_m, rating, user_rating_count), "
                    "property_topic_summary(place_id, topic, model_version, n_lived_reviews, share_neg, share_pos). "
                    "Always filter is_senior = 0 and is_operational = 1 when recommending.",
     "parameters": _obj({"sql": {"type": "string"}}, ["sql"])},
]

FUNCTIONS = {"resolve_property": resolve_property, "search_properties": search_properties,
             "get_property": get_property, "search_reviews": search_reviews, "get_nearby": get_nearby,
             "research_property": research_property, "get_review_evidence": get_review_evidence,
             "run_sql": run_sql}


def call_tool(name: str, arguments: dict | str) -> dict:
    """Run a tool by name; errors come back as {"error": ...} so the model can correct itself."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        if name not in FUNCTIONS:
            return {"error": f"unknown tool {name}"}
        return FUNCTIONS[name](**args)
    except TypeError as e:
        return {"error": f"bad arguments for {name}: {e}"}
    except Exception as e:  # noqa: BLE001 - any failure is reported back to the model
        return {"error": f"{type(e).__name__}: {e}"}
