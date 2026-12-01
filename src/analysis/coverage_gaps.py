"""Which apartment complexes in the target ZIPs are missing from our Google Maps property list?

Reference lists: ApartmentRatings (ar_properties) and apartments.com search results (cached Apify output).
Each reference complex is compared with *every* place our Outscraper searches returned (kept or dropped),
so the output separates "Google search never returned it" from "returned, but our filters dropped it".
Offline: reads only the DB and raw caches.

    python -m src.analysis.coverage_gaps
Output: data/processed/matching/coverage_gaps.csv (one row per reference complex not in `properties`).
"""
import csv
import glob
import json
import math
import re
import sqlite3

from src import config
from src.analysis.match_properties import normalize_address, normalize_name, similarity

OUT = config.DB_PATH.parent / "matching" / "coverage_gaps.csv"
AC_RAW = config.APIFY_RAW_DIR / "apartments_com"
UNIT_TAIL = re.compile(r"\s+(?:[a-z]?\d{1,4}[a-z]?|[a-z])$")  # "2222 rio grande st d200" -> "2222 rio grande st"


def addr_key(address: str) -> str:
    key = normalize_address(address or "")
    return UNIT_TAIL.sub("", key) if len(key.split()) > 3 else key


def house_street(key: str) -> tuple[str, str]:
    number, _, street = key.partition(" ")
    return (number, street) if number[:1].isdigit() else ("", key)


def dist(a, b) -> float | None:
    if None in (a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng")):
        return None
    p1, l1, p2, l2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    return 12_742_000 * math.asin(min(1.0, math.sqrt(h)))


def google_places(conn) -> list[dict]:
    kept = {r[0] for r in conn.execute("SELECT place_id FROM properties")}
    dropped = {}
    with open(config.DB_PATH.parent / "dropped_places.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            dropped[row["place_id"]] = row["reason"]
    places = {}
    for path in glob.glob(str(config.RAW_DIR / "places" / "*.json")):
        for group in json.load(open(path, encoding="utf-8"))["results"]:
            for r in group if isinstance(group, list) else [group]:
                pid = r.get("place_id")
                if not pid or pid in places:
                    continue
                places[pid] = {"place_id": pid, "name": r.get("name") or "", "address": r.get("address") or "",
                               "lat": r.get("latitude"), "lng": r.get("longitude"), "reviews": r.get("reviews"),
                               "status": "kept" if pid in kept else f"dropped:{dropped.get(pid, 'duplicate/other')}"}
    for p in places.values():
        p["key"] = addr_key(p["address"])
        p["house"], p["street"] = house_street(p["key"])
        p["name_key"] = normalize_name(p["name"])
    return list(places.values())


def reference_complexes(conn, zips: set[str]) -> list[dict]:
    refs = []
    for cid, name, address, zip_code, lat, lng, reviews, info, pid in conn.execute(
            "SELECT complex_id, name, address, postal_code, lat, lng, review_total, info, place_id FROM ar_properties"):
        info = json.loads(info) if info else {}
        units = info.get("numberUnits")
        year = info.get("yearBuilt")
        refs.append({"source": "apartmentratings", "id": cid, "name": name or "", "address": address or "",
                     "zip": zip_code, "lat": lat, "lng": lng, "ar_reviews": reviews,
                     "units": units if isinstance(units, int) and units > 0 else None,
                     "year_built": year if isinstance(year, int) and year > 1800 else None,
                     "url": f"https://www.apartmentratings.com/tx/austin/_{cid}/", "ar_place_id": pid})
    details = {p.split("\\")[-1].split("/")[-1][:-5]: json.load(open(p, encoding="utf-8"))
               for p in glob.glob(str(AC_RAW / "details" / "*.json"))}
    seen = set()
    for path in glob.glob(str(AC_RAW / "search" / "*.json")):
        for it in json.load(open(path, encoding="utf-8"))["items"]:
            a = it.get("address") or {}
            # Complexes only: single units from individual landlords have no address object / tier "prosumer".
            if not a or it.get("tier") == "prosumer" or it["listingId"] in seen:
                continue
            seen.add(it["listingId"])
            d = details.get(it["listingId"]) or {}
            pinfo = (d.get("fees") or {}).get("propertyInfo") or {} if isinstance(d.get("fees"), dict) else {}
            refs.append({"source": "apartments_com", "id": it["listingId"], "name": it.get("name") or "",
                         "address": a.get("full") or "", "zip": a.get("zip"),
                         "lat": (d.get("location") or {}).get("latitude"), "lng": (d.get("location") or {}).get("longitude"),
                         "ar_reviews": None, "units": pinfo.get("totalUnits"), "year_built": pinfo.get("yearBuilt"),
                         "url": it.get("url"), "ac_tier": it.get("tier")})
    refs = [r for r in refs if r["zip"] in zips]
    for r in refs:
        r["key"] = addr_key(r["address"])
        r["house"], r["street"] = house_street(r["key"])
        r["name_key"] = normalize_name(r["name"])
    return refs


def best_google(ref: dict, places: list[dict]) -> tuple[dict | None, str]:
    best, how, best_score = None, "", 0.0
    tokens = set(ref["name_key"].split())
    for p in places:
        if not (ref["house"] and ref["house"] == p["house"]) and not tokens & set(p["name_key"].split()):
            continue  # cheap prefilter: needs the same house number or a shared name word
        same_addr = bool(ref["house"]) and ref["house"] == p["house"] and (
            ref["street"] == p["street"] or similarity(ref["street"], p["street"]) >= 0.8)
        name = similarity(ref["name_key"], p["name_key"]) if ref["name_key"] and p["name_key"] else 0.0
        d = dist(ref, p)
        near = d is not None and d <= 250
        if same_addr and (name >= 0.5 or near or d is None):
            score, why = 2 + name, "address"
        elif name >= 0.85 and (near or d is None and ref["house"] == p["house"]):
            score, why = 1 + name, "name+location"
        else:
            continue
        if score > best_score:
            best, how, best_score = p, why, score
    return best, how


def run() -> None:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    zips = {r[0] for r in conn.execute("SELECT DISTINCT postal_code FROM reviews JOIN properties USING(place_id) "
                                       "WHERE source = 'google_maps'")} & set(config.AR_ZIP_CODES)
    places = google_places(conn)
    kept_ids = {p["place_id"] for p in places if p["status"] == "kept"}
    rows = []
    for ref in reference_complexes(conn, zips):
        if ref.get("ar_place_id") in kept_ids:
            continue  # already linked by the reviewed AR match
        g, how = best_google(ref, places)
        if g and g["status"] == "kept":
            continue
        rows.append({**{k: ref.get(k) for k in ("source", "id", "name", "address", "zip", "units", "year_built",
                                                 "ar_reviews", "ac_tier", "url", "key")},
                     "google_status": g["status"] if g else "not_in_google_search",
                     "google_name": g["name"] if g else "", "google_place_id": g["place_id"] if g else "",
                     "google_reviews": g["reviews"] if g else "", "matched_by": how})
    # One row per physical complex: merge the two reference sources on the address key.
    merged = {}
    for r in rows:
        k = r["key"] or f"{r['source']}:{r['id']}"
        m = merged.setdefault(k, {**r, "sources": set(), "ar_url": "", "ac_url": ""})
        m["sources"].add(r["source"])
        m["ar_url" if r["source"] == "apartmentratings" else "ac_url"] = r["url"]
        for f in ("units", "year_built", "ar_reviews", "ac_tier"):
            m[f] = m.get(f) or r.get(f)
    out = sorted(merged.values(), key=lambda r: (-(len(r["sources"])), -(r["units"] or 0), -(r["ar_reviews"] or 0)))
    fields = ["name", "address", "zip", "sources", "units", "year_built", "ar_reviews", "ac_tier",
              "google_status", "google_name", "google_reviews", "google_place_id", "matched_by", "ar_url", "ac_url"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in out:
            w.writerow({**r, "sources": "+".join(sorted(r["sources"]))})
    print(f"{len(out)} reference complexes in {len(zips)} target ZIPs are not in properties -> {OUT}")


if __name__ == "__main__":
    run()
