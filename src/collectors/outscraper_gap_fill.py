"""Look up, one by one, the active complexes that our Google Maps area searches never returned
(data/processed/matching/coverage_gaps_active_missing.csv, from src.analysis.coverage_gaps).

Each lookup is a Google Maps search for "<name>, <street>, Austin, TX <zip>" (limit 3), cached in
data/raw/outscraper/gap_fill/<slug>.json. Only results whose house number or name agrees with the target are
written to data/raw/outscraper/places/gap-fill.json, so `outscraper_places --parse-only` applies the usual
filters (rental category, Austin TX, >= 10 reviews, website) to them like to every other search result.

    python -m src.collectors.outscraper_gap_fill --max-queries 3   # test
    python -m src.collectors.outscraper_gap_fill
"""
import argparse
import csv
import json

from outscraper import ApiClient

from src import config
from src.analysis.coverage_gaps import addr_key, house_street
from src.analysis.match_properties import normalize_name, similarity
from src.collectors.outscraper_places import PLACES_DIR, slug

GAPS = config.DB_PATH.parent / "matching" / "coverage_gaps_active_missing.csv"
CACHE = config.RAW_DIR / "gap_fill"
OUT = PLACES_DIR / "gap-fill.json"


def query_for(row: dict) -> str:
    street = row["address"].split(",")[0].strip()
    return f"{row['name']}, {street}, Austin, TX {row['zip']}"


def agrees(target: dict, place: dict) -> bool:
    t_house, t_street = house_street(addr_key(target["address"]))
    p_house, p_street = house_street(addr_key(place.get("address") or place.get("full_address") or ""))
    same_address = bool(t_house) and t_house == p_house and similarity(t_street, p_street) >= 0.7
    same_name = similarity(normalize_name(target["name"]), normalize_name(place.get("name") or "")) >= 0.85
    return same_address or same_name and place.get("postal_code") == target["zip"]


def run(max_queries: int | None) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    targets = list(csv.DictReader(GAPS.open(encoding="utf-8-sig")))[:max_queries]
    client = ApiClient(api_key=config.OUTSCRAPER_API_KEY)
    groups, fetched = [], 0
    for row in targets:
        q = query_for(row)
        path = CACHE / f"{slug(q)}.json"
        if not path.exists():
            results = client.google_maps_search(q, limit=3, language="en", region="US")
            path.write_text(json.dumps({"query": q, "results": results}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
            fetched += 1
        places = [p for group in json.loads(path.read_text(encoding="utf-8"))["results"] for p in group]
        hits = [p for p in places if agrees(row, p)]
        groups.append(hits)
        best = hits[0] if hits else None
        print(f"{'OK ' if best else '-- '} {row['name'][:32]:33} -> "
              + (f"{best.get('name')} | {best.get('reviews')} reviews | website={'Y' if best.get('website') else '-'}"
                 f" | {best.get('postal_code')}" if best else f"no agreeing result ({len(places)} returned)"))
    OUT.write_text(json.dumps({"query": "gap fill: complexes missing from area searches", "results": groups},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{fetched} new lookups; {sum(bool(g) for g in groups)}/{len(targets)} found -> {OUT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-queries", type=int)
    run(ap.parse_args().max_queries)
