"""Transit time from every property to the campus destinations, with the Google Routes API (computeRouteMatrix).

    python -m src.geo.transit_google --limit 1          # test: 1 property x 7 destinations = 7 elements
    python -m src.geo.transit_google --max-elements 6000

Billing: Route Matrix is billed per element (origins x destinations). TRANSIT requests allow at most 100 elements,
so properties are sent in small paced batches. No traffic-aware routing is requested, so the requests should
bill as Route Matrix Essentials (10,000 free elements per month, then $5 per 1,000; check the Cloud billing report).
Each batch's raw response is cached in data/raw/google/transit/ and never requested again; every request is logged
to runs.jsonl. Departure: the next weekday at config.TRANSIT_DEPARTURE local time (Austin). The duration includes
walking to and from stops; Google may return an all-walking route when that is faster.
"""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from src import config

URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
FIELDS = "originIndex,destinationIndex,duration,distanceMeters,status,condition"
BATCH = 7  # properties per request (49 elements): TRANSIT allows 100, but new accounts have a low
           # per-minute element quota, so requests are small and paced
RAW = config.ROOT / "data" / "raw" / "google" / "transit"


def departure() -> str:
    tz = ZoneInfo("America/Chicago")
    day = datetime.now(tz).date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    hh, mm = map(int, config.TRANSIT_DEPARTURE.split(":"))
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).isoformat()


def waypoint(lat: float, lng: float) -> dict:
    return {"waypoint": {"location": {"latLng": {"latitude": lat, "longitude": lng}}}}


def request(origins: pd.DataFrame, dests: list, depart: str, key: str, retries: int = 6) -> list:
    body = {"origins": [waypoint(r.lat, r.lng) for r in origins.itertuples()],
            "destinations": [waypoint(lat, lng) for _, (_, lat, lng) in dests],
            "travelMode": "TRANSIT", "departureTime": depart}
    for attempt in range(retries):
        r = requests.post(URL, json=body, timeout=60, headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELDS,
                                                               "Content-Type": "application/json"})
        if r.status_code == 429 and attempt < retries - 1:  # per-minute element quota: wait for the next minute
            print("  quota per minute reached, waiting 65 s", flush=True)
            time.sleep(65)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Routes API {r.status_code}: {r.text[:500]}")  # the key is never in the response
        return r.json()


def main(limit: int | None, max_elements: int) -> None:
    from src.db.schema import connect
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if not key:
        raise SystemExit("GOOGLE_MAPS_API_KEY is not set in .env")
    conn = connect()
    props = pd.read_sql_query("SELECT place_id, lat, lng FROM properties WHERE lat IS NOT NULL ORDER BY place_id",
                              conn)
    if limit:
        props = props.head(limit)
    dests = list(config.CAMPUS_POINTS.items())
    depart = departure()
    RAW.mkdir(parents=True, exist_ok=True)
    batches = [props.iloc[i:i + BATCH] for i in range(0, len(props), BATCH)]
    todo = []
    for b in batches:
        tag = hashlib.sha1(("|".join(b.place_id) + "|" + ",".join(k for k, _ in dests)).encode()).hexdigest()[:16]
        todo.append((b, RAW / f"{tag}.json"))
    new_elements = sum(len(b) * len(dests) for b, path in todo if not path.exists())
    print(f"{len(props)} properties x {len(dests)} destinations, {len(todo)} requests; "
          f"{new_elements} new elements to bill (cap {max_elements}); departure {depart}", flush=True)
    if new_elements > max_elements:
        raise SystemExit("over --max-elements: nothing requested")

    rows = []
    for b, path in todo:
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
        else:
            elements = request(b, dests, depart, key)
            payload = {"departure": depart, "place_ids": list(b.place_id), "destinations": [k for k, _ in dests],
                       "elements": elements}
            path.write_text(json.dumps(payload), encoding="utf-8")
            with open(RAW / "runs.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "file": path.name,
                                    "elements": len(b) * len(dests)}) + "\n")
            time.sleep(2)
        for e in payload["elements"]:
            if "originIndex" not in e:
                continue
            ok = e.get("condition") == "ROUTE_EXISTS"
            secs = float(e["duration"].rstrip("s")) if ok and "duration" in e else None
            rows.append((payload["place_ids"][e["originIndex"]], payload["destinations"][e.get("destinationIndex", 0)],
                         "transit", e.get("distanceMeters") if ok else None,
                         None if secs is None else round(secs / 60, 1), "google_routes",
                         json.dumps({"departure": payload["departure"], "condition": e.get("condition")}),
                         datetime.now().isoformat(timespec="seconds")))
    with conn:
        conn.executemany("INSERT OR REPLACE INTO commute_times VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.close()
    out = pd.DataFrame(rows, columns=["place_id", "destination", "mode", "distance_m", "minutes", "source", "detail",
                                      "computed_at"])
    print(f"stored {len(out)} transit rows; no route: {out.minutes.isna().sum()}")
    print(out.groupby("destination").minutes.describe().round(1).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, help="only the first N properties (test)")
    ap.add_argument("--max-elements", type=int, default=100, help="refuse to bill more new elements than this")
    a = ap.parse_args()
    main(a.limit, a.max_elements)
