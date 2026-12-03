"""Export the static data the website loads on start (no backend needed for the map, list and compare table).

    python site/export_data.py            # writes site/web/public/data/places.json

Standard library only, reads data/processed/austin_housing.db read-only. One row per operational, non-senior
property: location, ratings, the resident rating (average stars of Google reviews the classifier labels as lived
experience, 2022+), rents, fees, a few amenities, commute minutes to the 7 campus points, and the share of resident
reviews that complain about / praise each of the 14 topics.
"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "processed" / "austin_housing.db"
OUT = Path(__file__).resolve().parent / "web" / "public" / "data" / "places.json"
MODEL = "review_classifier_v2"
TOPICS = ["maintenance_repairs", "unit_facilities", "elevators_access", "pests_mold", "noise", "cleanliness",
          "safety_security", "parking", "staff_management", "leasing_process", "fees_deposit", "amenities",
          "unit_building", "location"]
BEDS = ["studio", "1b", "2b", "3b", "4b_plus"]
CAMPUS = {  # same points as src/config.py CAMPUS_POINTS
    "tower": ("UT Tower", 30.28627, -97.73937), "gdc": ("GDC", 30.28623, -97.73658),
    "engineering": ("EER", 30.28825, -97.73534), "pcl": ("PCL", 30.28276, -97.73821),
    "dell_med": ("Dell Med", 30.27549, -97.73330), "moody": ("Moody", 30.28916, -97.74080),
    "law": ("Law", 30.28854, -97.73080)}


def is_ac(url):
    return bool(url) and "apartments.com/" in url


def clean_url(url):
    """Drop tracking parameters; many stored links have the '?' escaped as %3F, which makes the page 404."""
    if not url:
        return None
    for cut in ("%3F", "%3f", "?"):
        url = url.split(cut)[0]
    return url


def r(x, n=2):
    return None if x is None else round(x, n)


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM property_summary WHERE is_operational = 1 AND is_senior = 0").fetchall()
    resident = {row["place_id"]: (row["avg"], row["n"]) for row in conn.execute(
        "SELECT r.place_id, AVG(r.rating) AS avg, COUNT(*) AS n FROM reviews r JOIN review_labels l "
        "ON l.source = r.source AND l.review_id = r.review_id WHERE r.source = 'google_maps' AND l.model_version = ? "
        "AND l.review_type = 'lived_experience' AND r.rating IS NOT NULL AND r.posted_at >= '2022-01-01' "
        "GROUP BY r.place_id", (MODEL,))}
    shout = {row["place_id"]: row["n"] for row in conn.execute(
        "SELECT r.place_id, COUNT(*) AS n FROM reviews r JOIN review_labels l ON l.source = r.source "
        "AND l.review_id = r.review_id WHERE r.source = 'google_maps' AND l.model_version = ? "
        "AND l.review_type = 'staff_shoutout' AND r.posted_at >= '2022-01-01' GROUP BY r.place_id", (MODEL,))}
    # resident stars by year (same reviews as the resident score), for the rating-over-time chart
    years = {}
    for row in conn.execute(
            "SELECT r.place_id, substr(r.posted_at, 1, 4) AS y, AVG(r.rating) AS avg, COUNT(*) AS n FROM reviews r "
            "JOIN review_labels l ON l.source = r.source AND l.review_id = r.review_id WHERE r.source = 'google_maps' "
            "AND l.model_version = ? AND l.review_type = 'lived_experience' AND r.rating IS NOT NULL "
            "AND r.posted_at >= '2022-01-01' GROUP BY r.place_id, y ORDER BY y", (MODEL,)):
        years.setdefault(row["place_id"], []).append([int(row["y"]), r(row["avg"]), row["n"]])
    # every Google review by year (staff thank-yous, tour reviews and the rest included), drawn next to the
    # resident line so the gap between the two is visible
    years_all = {}
    for row in conn.execute(
            "SELECT place_id, substr(posted_at, 1, 4) AS y, AVG(rating) AS avg, COUNT(*) AS n FROM reviews "
            "WHERE source = 'google_maps' AND rating IS NOT NULL AND posted_at >= '2022-01-01' "
            "GROUP BY place_id, y ORDER BY y"):
        years_all.setdefault(row["place_id"], []).append([int(row["y"]), r(row["avg"]), row["n"]])
    newest = conn.execute("SELECT MAX(posted_at) FROM reviews WHERE source = 'google_maps'").fetchone()[0]
    commute = {}
    for c in conn.execute("SELECT place_id, destination, mode, minutes FROM commute_times"):
        if c["minutes"] is not None:
            commute.setdefault(c["place_id"], {}).setdefault(c["destination"], {})[c["mode"]] = round(c["minutes"])
    places = []
    for s in rows:
        avg, n = resident.get(s["place_id"], (None, 0))
        rent = {b: s[f"rent_min_{b}"] for b in BEDS if s[f"rent_min_{b}"] is not None}
        rent_max = {b: s[f"rent_max_{b}"] for b in BEDS if s[f"rent_max_{b}"] is not None}
        places.append({
            "id": s["property_id"], "name": s["name"], "address": s["address"], "zip": s["postal_code"],
            "lat": r(s["lat"], 5), "lng": r(s["lng"], 5),
            "google": r(s["google_rating"], 1), "googleN": s["google_review_count"],
            "resident": r(avg), "residentN": n, "shoutouts": shout.get(s["place_id"], 0),
            "lived": s["n_lived_reviews"] or 0, "years": years.get(s["place_id"], []),
            "yearsAll": years_all.get(s["place_id"], []),
            "rentMin": s["rent_min_any"], "rent": rent, "rentMax": rent_max, "perBed": s["rent_per_bed"] == 1,
            "fees": s["required_monthly_fixed"] if s["fees_listed"] else None,
            "utilities": s["has_variable_utilities"] == 1,
            "parking": s["parking_fee_monthly_min"],
            "wd": s["has_in_unit_wd"], "gym": s["has_gym"], "pool": s["has_pool"], "pets": s["pets_allowed"],
            "year": s["year_built"] and int(s["year_built"]), "mgmt": s["management_company"],
            "website": clean_url(s["website"]) if not is_ac(s["website"]) else None,
            "acUrl": clean_url(s["ac_url"] or (s["website"] if is_ac(s["website"]) else None)),
            "placeId": s["place_id"],
            "commute": commute.get(s["place_id"], {}),
            "neg": {t: r(s[f"{t}_neg_rate"], 3) for t in TOPICS if s[f"{t}_neg_rate"] is not None},
            "pos": {t: r(s[f"{t}_pos_rate"], 3) for t in TOPICS if s[f"{t}_pos_rate"] is not None},
        })
    conn.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    data = {"campus": {k: {"name": v[0], "lat": v[1], "lng": v[2]} for k, v in CAMPUS.items()},
            "priceDate": "2026-11-27", "reviewsNewest": (newest or "")[:10], "places": places}
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(places)} places -> {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
