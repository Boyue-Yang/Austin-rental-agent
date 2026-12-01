"""Restaurants, groceries, cafes and entertainment near every property (Google Places API (New), Nearby Search).

    python -m src.geo.nearby_places --limit 1               # test: 1 property x 5 categories = 5 requests
    python -m src.geo.nearby_places --max-cost 100

One request per property and category (config.NEARBY_CATEGORIES): up to 20 places within config.NEARBY_RADIUS_M,
ranked by distance (closed places dropped). The field mask includes rating, userRatingCount and priceLevel, so every request bills as
Nearby Search Enterprise (1,000 free per month, then $35 per 1,000). Raw responses are cached per property and
category in data/raw/google/nearby/ and never requested again; requests are logged to runs.jsonl. Rows are written
to nearby_pois (replaced for the properties processed).
"""
import argparse
import hashlib
import json
import math
import os
import time
from datetime import datetime

import pandas as pd
import requests

from src import config

URL = "https://places.googleapis.com/v1/places:searchNearby"
FIELDS = ",".join("places." + f for f in ("id", "displayName", "primaryType", "formattedAddress", "location",
                                          "rating", "userRatingCount", "priceLevel", "businessStatus",
                                          "googleMapsUri"))
PRICE_PER_1000, FREE_PER_MONTH = 35.0, 1000  # Nearby Search Enterprise
RAW = config.ROOT / "data" / "raw" / "google" / "nearby"


def metres(lat1, lng1, lat2, lng2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def search(lat: float, lng: float, match: str, types: list[str], key: str, retries: int = 5) -> dict:
    body = {("includedPrimaryTypes" if match == "primary" else "includedTypes"): types, "maxResultCount": 20, "rankPreference": "DISTANCE",
            "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lng},
                                               "radius": float(config.NEARBY_RADIUS_M)}}}
    for attempt in range(retries):
        r = requests.post(URL, json=body, timeout=60, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELDS})
        if r.status_code == 429 and attempt < retries - 1:
            print("  rate limited, waiting 65 s", flush=True)
            time.sleep(65)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Places API {r.status_code}: {r.text[:500]}")  # the key is never in the response
        return r.json()


def main(limit: int | None, max_cost: float) -> None:
    from src.db.schema import connect
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if not key:
        raise SystemExit("GOOGLE_MAPS_API_KEY is not set in .env")
    conn = connect()
    props = pd.read_sql_query("SELECT place_id, name, lat, lng FROM properties WHERE lat IS NOT NULL ORDER BY place_id",
                              conn)
    if limit:
        props = props.head(limit)
    RAW.mkdir(parents=True, exist_ok=True)
    params = lambda cat: hashlib.sha1(json.dumps([config.NEARBY_RADIUS_M, config.NEARBY_CATEGORIES[cat]]).encode()
                                      ).hexdigest()[:8]  # new settings -> new cache file
    jobs = [(p, cat, spec, RAW / f"{p.place_id}__{cat}__{params(cat)}.json")
            for p in props.itertuples() for cat, spec in config.NEARBY_CATEGORIES.items()]
    new = sum(not path.exists() for *_, path in jobs)
    done_this_month = 0
    log = RAW / "runs.jsonl"
    if log.exists():
        month = datetime.now().strftime("%Y-%m")
        done_this_month = sum(json.loads(l)["at"].startswith(month) for l in open(log, encoding="utf-8"))
    billable = max(0, done_this_month + new - FREE_PER_MONTH) - max(0, done_this_month - FREE_PER_MONTH)
    cost = billable * PRICE_PER_1000 / 1000
    print(f"{len(props)} properties x {len(config.NEARBY_CATEGORIES)} categories: {new} new requests "
          f"({done_this_month} already this month); estimated cost ${cost:.2f} (cap ${max_cost:.2f})", flush=True)
    if cost > max_cost:
        raise SystemExit("over --max-cost: nothing requested")

    rows, now = [], datetime.now().isoformat(timespec="seconds")
    for i, (p, cat, (match, types), path) in enumerate(jobs, 1):
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            payload = search(p.lat, p.lng, match, types, key)
            path.write_text(json.dumps(payload), encoding="utf-8")
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": now, "file": path.name}) + "\n")
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)} requests", flush=True)
        for x in payload.get("places", []):
            if x.get("businessStatus", "OPERATIONAL") != "OPERATIONAL":
                continue
            loc = x.get("location", {})
            rows.append((p.place_id, cat, x["id"], (x.get("displayName") or {}).get("text"), x.get("primaryType"),
                         x.get("formattedAddress"), loc.get("latitude"), loc.get("longitude"),
                         round(metres(p.lat, p.lng, loc["latitude"], loc["longitude"]), 0) if loc else None,
                         x.get("rating"), x.get("userRatingCount"), x.get("priceLevel"), x.get("businessStatus"),
                         x.get("googleMapsUri"), now))
    with conn:
        conn.executemany(f"DELETE FROM nearby_pois WHERE place_id = ?", [(pid,) for pid in props.place_id])
        conn.executemany("INSERT OR REPLACE INTO nearby_pois VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.close()
    out = pd.DataFrame(rows, columns=["place_id", "category", "poi_id", "name", "primary_type", "address", "lat", "lng",
                                      "distance_m", "rating", "user_rating_count", "price_level", "business_status",
                                      "maps_uri", "fetched_at"])
    print(f"stored {len(out)} nearby places")
    print(out.groupby("category").agg(n=("poi_id", "size"), median_m=("distance_m", "median"),
                                      rated=("rating", "count")).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, help="only the first N properties (test)")
    ap.add_argument("--max-cost", type=float, default=0.0, help="refuse to run if the estimated cost is higher")
    a = ap.parse_args()
    main(a.limit, a.max_cost)
