"""apartments.com floor plans / fees / year built via the Apify Actor pro100chok/apartments-scraper-usage.

Only properties that we already hold Google Maps reviews for are fetched in detail:
    1. search   one Actor run per ZIP (apartment-only search page), cached per ZIP
    2. match    pre-match search results to Google properties by address / name (search has no coordinates)
    3. details  fetch candidate listings, cached per listing; final match then also uses coordinates

Usage:
    python -m src.collectors.apartments_com --token-env APIFY_API_TOKEN_4 --max-cost 9
    python -m src.collectors.apartments_com --step match          # offline: rebuild match tables from cache
Costs (2026-11): $0.0013 per search result and per detail result, plus ~$0.00005 per run start.
Every Actor run is logged to data/raw/apify/apartments_com/runs.jsonl; --max-cost covers all logged runs
of this collector. Raw JSON keeps the Actor's output as is (it contains reviewer names); parsed tables
must not store reviewer identity.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from src import config
from src.analysis.match_properties import name_contains, normalize_address, normalize_name, similarity
from src.analysis.text import NON_PROPERTY, name_variants

ACTOR = "pro100chok~apartments-scraper-usage"
RAW = config.APIFY_RAW_DIR / "apartments_com"
SEARCH_DIR, DETAIL_DIR, LEDGER = RAW / "search", RAW / "details", RAW / "runs.jsonl"
MATCH_DIR = config.DB_PATH.parent / "matching"
API = "https://api.apify.com/v2"
DETAIL_BATCH = 50
PRICE_PER_ITEM = 0.0013


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def spent() -> float:
    if not LEDGER.exists():
        return 0.0
    return sum(json.loads(line).get("usd") or 0 for line in LEDGER.read_text(encoding="utf-8").splitlines() if line)


def get_json(url: str, headers: dict, params: dict | None = None, tries: int = 5):
    for attempt in range(tries):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=120)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(10 * (attempt + 1))


def account_left(token: str) -> float:
    data = get_json(f"{API}/users/me/limits", {"Authorization": f"Bearer {token}"})["data"]
    return data["limits"]["maxMonthlyUsageUsd"] - data["current"]["monthlyUsageUsd"]


def collect_run(token: str, run: dict, label: str, price: float = PRICE_PER_ITEM) -> tuple[list[dict], dict]:
    """Wait for a run, download its dataset and log it in the ledger."""
    headers = {"Authorization": f"Bearer {token}"}
    while run["status"] in ("READY", "RUNNING"):
        time.sleep(10)
        run = get_json(f"{API}/actor-runs/{run['id']}", headers)["data"]
    items, offset = [], 0
    while True:
        page = get_json(f"{API}/datasets/{run['defaultDatasetId']}/items", headers,
                        {"clean": 1, "offset": offset, "limit": 1000})
        items += page
        if len(page) < 1000:
            break
        offset += 1000
    # Charge counters update with a delay, so never log less than items x unit price.
    usd = max(run.get("usageTotalUsd") or 0, len(items) * price + 0.00005)
    entry = {"at": now(), "label": label, "run_id": run["id"], "status": run["status"],
             "items": len(items), "usd": round(usd, 5),
             "events": {k: v for k, v in (run.get("chargedEventCounts") or {}).items() if v}}
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    print(f"  {label}: {run['status']}, {len(items)} items, ${entry['usd']:.4f} (total ${spent():.2f})", flush=True)
    return items, entry


def run_actor(token: str, actor_input: dict, cap: float, label: str, actor: str = ACTOR,
              price: float = PRICE_PER_ITEM) -> tuple[list[dict], dict]:
    # Start without waiting: a dropped connection while waiting would leave a paid run unrecorded.
    # If the POST itself fails after Apify accepted it, recover_runs() picks the run up on the next start.
    response = requests.post(f"{API}/acts/{actor}/runs", headers={"Authorization": f"Bearer {token}"},
                             json=actor_input, params={"maxTotalChargeUsd": round(cap, 4)}, timeout=120)
    response.raise_for_status()
    return collect_run(token, response.json()["data"], label, price)


def save_details(items: list[dict], fetched_at: str) -> None:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    for item in items:
        if item.get("listingId"):
            item["_fetched_at"] = fetched_at
            (DETAIL_DIR / f"{item['listingId']}.json").write_text(json.dumps(item, ensure_ascii=False),
                                                                  encoding="utf-8")


def recover_runs(token: str) -> None:
    """Save results of finished detail runs that were charged but never logged (e.g. network drop)."""
    headers = {"Authorization": f"Bearer {token}"}
    logged = {json.loads(line)["run_id"] for line in LEDGER.read_text(encoding="utf-8").splitlines() if line} \
        if LEDGER.exists() else set()
    runs = get_json(f"{API}/acts/{ACTOR}/runs", headers, {"desc": 1, "limit": 20})["data"]["items"]
    for run in runs:
        if run["id"] in logged or run["status"] in ("READY", "RUNNING", "ABORTING"):
            continue
        actor_input = get_json(f"{API}/key-value-stores/{run['defaultKeyValueStoreId']}/records/INPUT", headers)
        if actor_input.get("action") != "details":
            continue  # search runs are not used outside the per-ZIP cache; only log their cost
        items, entry = collect_run(token, get_json(f"{API}/actor-runs/{run['id']}", headers)["data"],
                                   f"recovered {run['id']}")
        save_details(items, entry["at"])


def google_properties() -> list[dict]:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT place_id, name, address, postal_code, lat, lng FROM properties p
        WHERE EXISTS (SELECT 1 FROM reviews r WHERE r.place_id = p.place_id AND r.source = 'google_maps')
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def keys(name: str, address: str) -> dict:
    address_key = normalize_address(address)
    number, _, street = address_key.partition(" ")
    return {"name_key": normalize_name(name), "address_key": address_key,
            "house": number if number[:1].isdigit() else "", "street": street if number[:1].isdigit() else address_key}


def search(token: str, zips: list[str], max_cost: float) -> None:
    SEARCH_DIR.mkdir(parents=True, exist_ok=True)
    for zip_code in zips:
        path = SEARCH_DIR / f"{zip_code}.json"
        if path.exists():
            continue
        remaining = max_cost - spent()
        if remaining < 0.05:
            print(f"stopping: --max-cost {max_cost} reached")
            return
        url = f"https://www.apartments.com/apartments/austin-tx-{zip_code}/"
        items, entry = run_actor(token, {"action": "search", "startUrls": [{"url": url}], "maxItems": 0},
                                 min(remaining, 2.0), f"search {zip_code}")
        if entry["status"] != "SUCCEEDED":
            print(f"  {zip_code}: run {entry['status']}, not cached (rerun to retry)")
            continue
        path.write_text(json.dumps({"zip": zip_code, "url": url, "fetched_at": entry["at"], "run_id": entry["run_id"],
                                    "items": items}, ensure_ascii=False), encoding="utf-8")


def search_results() -> dict[str, dict]:
    listings = {}
    for path in sorted(SEARCH_DIR.glob("*.json")):
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]:
            listings.setdefault(item["listingId"], item)
    return listings


def detail_results() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in DETAIL_DIR.glob("*.json")}


def distance_m(a, b) -> float | None:
    if None in (a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng")):
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(min(1.0, math.sqrt(h)))


def score_pair(g: dict, a: dict) -> dict:
    name_score = similarity(g["name_key"], a["name_key"])
    contained = name_contains(g["name_key"], a["name_key"])
    same_house = bool(g["house"] and g["house"] == a["house"])
    same_address = same_house and (g["street"] == a["street"] or similarity(g["street"], a["street"]) >= 0.8)
    dist = distance_m(g, a)
    strong = (same_address and (name_score >= 0.6 or contained) and (dist is None or dist <= 300)
              or (name_score >= 0.9 or contained) and dist is not None and dist <= 150)
    plausible = same_address or name_score >= 0.75 or contained or (dist is not None and dist <= 60)
    score = 0.5 * name_score + 0.35 * same_address + 0.15 * (max(0.0, 1 - dist / 400) if dist is not None else 0)
    return {"name_similarity": round(name_score, 3), "name_containment": contained, "address_match": same_address,
            "distance_m": round(dist, 1) if dist is not None else None, "strong": strong, "plausible": plausible,
            "score": round(score, 4)}


def is_community(item: dict | None, detail: dict | None) -> bool:
    """Whole-community page? Single units / condo-owner ads (no name, Condo, ApartmentUnitForRent,
    SingleFamily, Townhouse) are never matched or stored. Unknown (no data yet) counts as a community."""
    if detail:
        return detail.get("propertyType") == "Apartment" and bool((detail.get("name") or "").strip())
    if item:
        return bool(item.get("address")) and item.get("tier") != "prosumer"
    return True


def listing_row(listing_id: str, item: dict, detail: dict | None) -> dict:
    src = detail or item
    # Single-unit listings from individual landlords have no address object; their name is the address.
    address = (src.get("address") or {}).get("full") or (item.get("name") if not item.get("address") else "") or ""
    loc = (detail or {}).get("location") or {}
    return {"listing_id": listing_id, "name": src.get("name") or "", "address": address,
            "zip": (src.get("address") or {}).get("zip"), "url": src.get("url"),
            "lat": loc.get("latitude"), "lng": loc.get("longitude"), **keys(src.get("name") or "", address)}


RECHECK = MATCH_DIR / "apartments_com_not_found_recheck.jsonl"


def manual_matches() -> dict[str, dict]:
    """place_id -> manually verified whole-community page (from the not_found recheck)."""
    if not RECHECK.exists():
        return {}
    out = {}
    for line in RECHECK.read_text(encoding="utf-8").splitlines():
        c = json.loads(line) if line.strip() else None
        if c and c["recheck_outcome"] in ("community_found", "historical_community_found"):
            m = LISTING_URL.match(c["ac_url"]) or re.match(r".*/([a-z0-9]{7})/$", c["ac_url"])
            out[c["place_id"]] = {**c, "listing_id": m.groups()[-1],
                                  "historical": c["recheck_outcome"] == "historical_community_found"}
    return out


def fetch_confirmed(token: str, max_cost: float) -> None:
    """Fetch details for manually confirmed pages that have no detail file yet."""
    have = set(detail_results())
    wanted = {m["listing_id"]: m["ac_url"] for m in manual_matches().values() if m["listing_id"] not in have}
    print(f"confirmed pages: {len(wanted)} details to fetch (~${len(wanted) * PRICE_PER_ITEM:.2f})")
    ids = list(wanted)
    for start in range(0, len(ids), DETAIL_BATCH):
        batch = ids[start:start + DETAIL_BATCH]
        remaining = min(max_cost - spent(), account_left(token) - 0.02)
        if remaining < len(batch) * PRICE_PER_ITEM + 0.01:
            print("stopping: budget reached (--max-cost or account limit)")
            return
        items, entry = run_actor(token, {"action": "details", "listingUrls": [{"url": wanted[i]} for i in batch],
                                         "maxItems": len(batch)}, remaining, f"confirmed details {start}-{start + len(batch)}")
        save_details(items, entry["at"])
        missing = set(batch) - {i.get("listingId") for i in items}
        if missing:
            print(f"  {len(missing)} pages returned nothing (not cached): {sorted(missing)}")


def match(write: bool = True) -> list[dict]:
    """Best candidate(s) per Google property. Before details exist, coordinates are unknown."""
    listings, details = search_results(), detail_results()
    rows_a = [listing_row(i, item, details.get(i)) for i, item in listings.items()
              if is_community(item, details.get(i))]
    # Listings found only by the Google link lookup (not in any ZIP search page) have a detail file only.
    rows_a += [listing_row(i, d, d) for i, d in details.items() if i not in listings and is_community(None, d)]
    manual = manual_matches()
    out = []
    for g in google_properties():
        g.update(keys(g["name"], g["address"]))
        cands = []
        for a in rows_a:
            if not (a["zip"] == g["postal_code"] or (g["house"] and g["house"] == a["house"])
                    or similarity(g["name_key"], a["name_key"]) >= 0.75):
                continue
            s = score_pair(g, a)
            if s["plausible"]:
                cands.append({**s, **{f"ac_{k}": a[k] for k in ("listing_id", "name", "address", "zip", "url")},
                              "has_detail": a["listing_id"] in details})
        cands.sort(key=lambda c: -c["score"])
        best = cands[0] if cands else None
        status = ("no_candidate" if not best else "strong" if best["strong"] and
                  (len(cands) == 1 or not cands[1]["strong"] or cands[1]["score"] < best["score"] - 0.1)
                  else "needs_review")
        confirmed = manual.get(g["place_id"])
        if confirmed and status != "strong":
            # Manually verified whole-community page (names often differ: Grace Woods -> Fusion 35).
            a = next((r for r in rows_a if r["listing_id"] == confirmed["listing_id"]), None)
            best = {**(score_pair(g, a) if a else {}), "ac_listing_id": confirmed["listing_id"],
                    "ac_name": confirmed["ac_name"], "ac_address": confirmed["ac_address"],
                    "ac_zip": a["zip"] if a else None, "ac_url": confirmed["ac_url"],
                    "has_detail": confirmed["listing_id"] in details}
            cands = [best] + [c for c in cands if c["ac_listing_id"] != confirmed["listing_id"]]
            status = "manual"
        out.append({"place_id": g["place_id"], "google_name": g["name"], "google_address": g["address"],
                    "google_postal_code": g["postal_code"], "status": status, "candidate_count": len(cands),
                    **(best or {}), "candidates": cands[:5]})
    if write:
        MATCH_DIR.mkdir(parents=True, exist_ok=True)
        fields = ["place_id", "google_name", "google_address", "google_postal_code", "status", "candidate_count",
                  "ac_listing_id", "ac_name", "ac_address", "ac_zip", "ac_url", "name_similarity",
                  "name_containment", "address_match", "distance_m", "score", "has_detail"]
        with (MATCH_DIR / "apartments_com_match_draft.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(out)
        with (MATCH_DIR / "apartments_com_match_draft.jsonl").open("w", encoding="utf-8") as f:
            for row in out:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        counts = {s: sum(r["status"] == s for r in out) for s in ("strong", "manual", "needs_review", "no_candidate")}
        print(f"match: {len(listings)} listings, {len(details)} with details; Google properties {len(out)}: {counts}")
    return out


def details(token: str, max_cost: float) -> None:
    DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    recover_runs(token)
    listings, have = search_results(), set(detail_results())
    wanted = []
    for row in match(write=False):
        if row["google_postal_code"] not in config.AR_ZIP_CODES:
            continue  # only the target ZIPs were searched on apartments.com
        for c in row["candidates"][:3]:  # top candidates, so the final (geo) match can still choose
            if c["ac_listing_id"] not in have and c["ac_listing_id"] not in wanted:
                wanted.append(c["ac_listing_id"])
    print(f"details: {len(wanted)} listings to fetch (~${len(wanted) * PRICE_PER_ITEM:.2f})")
    for start in range(0, len(wanted), DETAIL_BATCH):
        batch = wanted[start:start + DETAIL_BATCH]
        remaining = max_cost - spent()
        if remaining < len(batch) * PRICE_PER_ITEM + 0.01:
            print(f"stopping: --max-cost {max_cost} reached")
            return
        items, entry = run_actor(token, {"action": "details", "listingUrls": [{"url": listings[i]["url"]} for i in batch],
                                         "maxItems": len(batch)}, remaining, f"details {start}-{start + len(batch)}")
        save_details(items, entry["at"])
        missing = set(batch) - {i.get("listingId") for i in items}
        if missing:
            print(f"  {len(missing)} listings returned nothing (not cached): {sorted(missing)[:5]}")


GOOGLE_ACTOR = "apify~google-search-scraper"
GOOGLE_PRICE = 0.0045  # per results page (free plan, 2026-11)
LOOKUP_DIR = RAW / "google_lookup"
GOOGLE_MIN_CAP = 0.5  # the Actor's minimum maxTotalChargeUsd
LOOKUP_BATCH = 105  # 105 pages x $0.0045 stays under the $0.50 run cap
LISTING_URL = re.compile(r"^https://www\.apartments\.com/([a-z0-9-]+)/([a-z0-9]{5,8})/$")


def lookup_targets() -> list[dict]:
    """Target-ZIP properties with Google reviews but no strong apartments.com match, most reviewed first."""
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    counts = dict(conn.execute("SELECT place_id, review_count FROM properties"))
    conn.close()
    rows = [r for r in match(write=False) if r["status"] != "strong" and r["google_postal_code"] in config.AR_ZIP_CODES
            and not NON_PROPERTY.search(r["google_name"] or "")]
    return sorted(rows, key=lambda r: -(counts.get(r["place_id"]) or 0))


def lookup_query(name: str) -> str:
    variants = name_variants(name) or [name]
    core = variants[-1] if len(variants[-1].split()) >= 2 else variants[0]  # "Block" is too generic: "The Block"
    return f'site:apartments.com "{core}" Austin'


def lookup_hits(target: dict, item: dict) -> list[dict]:
    """Loose filter on Google results; the final decision is match() with the detail's address and coordinates."""
    g = keys(target["google_name"], target["google_address"])
    hits = []
    for r in item.get("organicResults") or []:
        m = LISTING_URL.match(r.get("url") or "")
        if not m:
            continue
        title = r.get("title") or ""
        title_name, _, title_addr = title.partition(" - ")
        same_house = bool(g["house"]) and re.search(rf"\b{g['house']}\b", f"{title_addr} {m.group(1)}") is not None
        name_ok = similarity(g["name_key"], normalize_name(title_name)) >= 0.75 or \
            name_contains(g["name_key"], normalize_name(title_name))
        if (same_house or name_ok) and ("austin" in title.lower() or "austin" in m.group(1)):
            hits.append({"listing_id": m.group(2), "url": r["url"], "title": title})
    return hits[:2]


def lookup(token: str, max_cost: float, limit: int | None) -> None:
    """Find apartments.com listing URLs with `site:apartments.com "<name>" Austin`, then fetch their details."""
    LOOKUP_DIR.mkdir(parents=True, exist_ok=True)
    targets = lookup_targets()[:limit]
    todo = [t for t in targets if not (LOOKUP_DIR / f"{t['place_id']}.json").exists()]
    print(f"lookup: {len(targets)} targets, {len(todo)} not searched yet (~${len(todo) * GOOGLE_PRICE:.2f})")
    start = 0
    while start < len(todo):
        # The Actor refuses a run whose cap is below $0.50, and Apify refuses a cap above what the account has
        # left, so a run needs >= $0.50 left. Size the first run so that a second $0.50 run still fits.
        left = account_left(token) - 0.03
        budget = min(max_cost - spent(), left)
        if left < GOOGLE_MIN_CAP or budget < GOOGLE_PRICE:
            print(f"stopping: budget reached (--max-cost or account limit; ${left + 0.03:.2f} left on account)")
            break
        n = int((left - GOOGLE_MIN_CAP) / GOOGLE_PRICE)
        if n < 10:
            n = LOOKUP_BATCH
        n = min(n, LOOKUP_BATCH, len(todo) - start, int(budget / GOOGLE_PRICE))
        batch = todo[start:start + n]
        queries = {lookup_query(t["google_name"]): t for t in batch}
        try:
            items, entry = run_actor(token, {"queries": "\n".join(queries), "maxPagesPerQuery": 1, "resultsPerPage": 10,
                                         "countryCode": "us", "languageCode": "en", "mobileResults": False},
                                 GOOGLE_MIN_CAP, f"google lookup {start}-{start + n}", GOOGLE_ACTOR, GOOGLE_PRICE)
        except requests.HTTPError as e:
            if e.response is None or e.response.status_code != 402:
                raise
            print("stopping: Apify refused the run (402, account limit; usage counters may lag)")
            break
        for it in items:
            t = queries.get((it.get("searchQuery") or {}).get("term"))
            if t:
                (LOOKUP_DIR / f"{t['place_id']}.json").write_text(json.dumps(
                    {"place_id": t["place_id"], "google_name": t["google_name"], "query": it["searchQuery"]["term"],
                     "fetched_at": entry["at"], "run_id": entry["run_id"], "item": it}, ensure_ascii=False),
                    encoding="utf-8")
        start += n

    have, wanted = set(detail_results()), {}
    found = 0
    for t in targets:
        path = LOOKUP_DIR / f"{t['place_id']}.json"
        if not path.exists():
            continue
        hits = lookup_hits(t, json.loads(path.read_text(encoding="utf-8"))["item"])
        found += bool(hits)
        for h in hits:
            if h["listing_id"] not in have:
                wanted.setdefault(h["listing_id"], h["url"])
    print(f"lookup: {found} properties with a plausible listing; {len(wanted)} new listings to fetch "
          f"(~${len(wanted) * PRICE_PER_ITEM:.2f})")
    ids = list(wanted)
    for start in range(0, len(ids), DETAIL_BATCH):
        batch = ids[start:start + DETAIL_BATCH]
        remaining = min(max_cost - spent(), account_left(token) - 0.02)
        if remaining < len(batch) * PRICE_PER_ITEM + 0.01:
            print("stopping details: budget reached (--max-cost or account limit)")
            return
        items, entry = run_actor(token, {"action": "details", "listingUrls": [{"url": wanted[i]} for i in batch],
                                         "maxItems": len(batch)}, remaining, f"lookup details {start}-{start + len(batch)}")
        save_details(items, entry["at"])


STALE_NAME = re.compile(r"historical|\(past\)|^z+\s*-|^X(?=[A-Z])", re.I)
MONEY = re.compile(r"\$\s*([\d,]+(?:\.\d+)?)")
ESTIMATE = re.compile(r"estimated cost is \$\s*([\d,]+(?:\.\d+)?)", re.I)


def _int(text) -> int | None:
    m = re.search(r"\d+", str(text or ""))
    return int(m.group()) if m else None


def _float(text) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", str(text or ""))
    return float(m.group()) if m else None


def parse_amount(text: str) -> tuple[float | None, float | None, str | None]:
    """"$18 / mo" -> (18, 18, "mo"); "$150 - $200" -> (150, 200, "once"); "Varies / mo" -> (None, None, "mo")."""
    text = text or ""
    values = [float(v.replace(",", "")) for v in MONEY.findall(text)]
    period = re.search(r"/\s*(mo|yr|qtr|occurrence)\b", text)
    period = period.group(1) if period else ("once" if values or "one-time" in text.lower() else None)
    return (min(values) if values else None, max(values) if values else None, period)


def property_record(d: dict) -> dict:
    fees = d.get("fees") if isinstance(d.get("fees"), dict) else {}
    info = fees.get("propertyInfo") or {}
    scores = d.get("scores") or {}
    meta = d.get("meta") or {}
    specialties = "" if meta.get("listingSpecialties") in (None, "None") else meta["listingSpecialties"]
    colleges = (d.get("colleges") or {}).get("Colleges & Universities") or []
    ut = next((c for c in colleges if c.get("name", "").startswith("University of Texas at Austin")), {})
    required = 0.0
    for f in fees.get("required") or []:
        low, high, period = parse_amount(f.get("amount"))
        if period == "mo" and low is not None and low == high:
            required += low
    nearby = {**(d.get("transportation") or {}), **(d.get("pointsOfInterest") or {})}
    for items in nearby.values():
        for x in items:
            x.pop("url", None)
    address, loc, rating = d.get("address") or {}, d.get("location") or {}, d.get("rating") or {}
    return {
        "listing_id": d["listingId"], "url": d.get("url"), "name": d.get("name"), "address": address.get("full"),
        "postal_code": address.get("zip"), "lat": loc.get("latitude"), "lng": loc.get("longitude"),
        "property_type": d.get("propertyType"), "management_company": (d.get("managementCompany") or {}).get("name"),
        "year_built": info.get("yearBuilt"), "total_units": info.get("totalUnits"), "stories": info.get("stories"),
        "price_min": (d.get("pricing") or {}).get("min") or None, "price_max": (d.get("pricing") or {}).get("max") or None,
        "specialties": specialties, "is_student": int("Student" in specialties),
        "is_income_restricted": int("IncomeRestriction" in specialties), "is_senior": int("Senior" in specialties),
        "is_short_term": int("ShortTerm" in specialties),
        "has_rent_specials": int(bool((d.get("flags") or {}).get("hasRentSpecials"))),
        "lease_terms": "; ".join(fees.get("leaseTerms") or []) or None,
        "walk_score": scores.get("walkScore"), "transit_score": scores.get("transitScore"),
        "bike_score": scores.get("bikeScore"), "sound_score": scores.get("soundScore"),
        "ut_mode": ut.get("mode"), "ut_duration_min": _int(ut.get("duration")), "ut_distance_mi": _float(ut.get("distance")),
        "required_monthly_fees": round(required, 2) if fees.get("required") else None,
        "amenities": json.dumps(d.get("amenities"), ensure_ascii=False) if d.get("amenities") else None,
        "nearby": json.dumps(nearby, ensure_ascii=False) if nearby else None,
        "is_stale": int(bool(STALE_NAME.search(d.get("name") or ""))),
        "rating": rating.get("value"), "rating_count": rating.get("count"), "fetched_at": d.get("_fetched_at"),
    }


def parse() -> None:
    """Load matched whole-community pages into ac_* tables and their reviews into `reviews`. Offline."""
    from src.db.reviews import export_reviews, save_review
    from src.db.schema import _backup, connect

    details = detail_results()
    links = {}
    for row in match(write=False):
        if row["status"] not in ("strong", "manual") or row.get("ac_listing_id") not in details:
            continue
        if not is_community(None, details[row["ac_listing_id"]]) and row["status"] != "manual":
            continue
        links[(row["place_id"], row["ac_listing_id"])] = {
            "match_status": "auto_strong" if row["status"] == "strong" else "manual",
            "name_similarity": row.get("name_similarity"), "distance_m": row.get("distance_m")}
    listing_place = {}
    for pid, lid in sorted(links):
        listing_place.setdefault(lid, pid)  # a listing shared by two Google records: reviews go to the first

    conn = connect()
    _backup(conn, "apartments_com_parse")
    try:
        conn.execute("BEGIN")
        for table in ("ac_links", "ac_properties"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM reviews WHERE source = 'apartments_com'")
        conn.executemany("INSERT INTO ac_links VALUES (?,?,?,?,?)",
                         [(pid, lid, v["match_status"], v["name_similarity"], v["distance_m"])
                          for (pid, lid), v in links.items()])
        plans = fee_rows = reviews = 0
        for lid, pid in listing_place.items():
            d = details[lid]
            rec = property_record(d)
            conn.execute(f"INSERT INTO ac_properties ({','.join(rec)}) VALUES ({','.join('?' * len(rec))})",
                         list(rec.values()))
            snapshot = (d.get("_fetched_at") or "")[:10]
            conn.execute("DELETE FROM ac_floor_plans WHERE listing_id=? AND snapshot_date=?", (lid, snapshot))
            conn.execute("DELETE FROM ac_fees WHERE listing_id=? AND snapshot_date=?", (lid, snapshot))
            for i, m in enumerate(d.get("models") or []):
                conn.execute("INSERT OR REPLACE INTO ac_floor_plans VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    lid, m.get("modelKey") or f"#{i}:{m.get('name')}", snapshot, m.get("name"), m.get("beds"),
                    m.get("baths"), m.get("sqftMin"), m.get("sqftMax"), m.get("rentMin") or None,
                    m.get("rentMax") or None, m.get("availableUnits"), (m.get("availableDate") or "")[:10] or None,
                    m.get("leaseTermMin"), m.get("leaseTermMax")))
                plans += 1
            fees = d.get("fees") if isinstance(d.get("fees"), dict) else {}
            for category, items in fees.items():
                if not isinstance(items, list):
                    continue
                for f in items:
                    if not isinstance(f, dict):
                        continue
                    low, high, period = parse_amount(f.get("amount"))
                    est = ESTIMATE.search(f.get("note") or "")
                    conn.execute("INSERT INTO ac_fees VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                        lid, snapshot, category, f.get("group"), f.get("name"), f.get("amount"), low, high, period,
                        float(est.group(1).replace(",", "")) if est else None, f.get("note")))
                    fee_rows += 1
            for r in d.get("reviews") or []:
                text = (r.get("text") or "").strip()
                if not text:
                    continue
                # No review ID in the source: hash of listing + date + text. Author is never stored.
                rid = hashlib.sha1(f"{lid}|{r.get('date')}|{text}".encode("utf-8")).hexdigest()[:20]
                save_review(conn, {"review_id": rid, "source": "apartments_com", "collector": "apify",
                                   "place_id": pid, "text": text, "title": r.get("title"),
                                   "posted_at": r.get("date"), "source_url": d.get("url")})
                reviews += 1
        conn.commit()
    except BaseException:
        conn.rollback()
        conn.close()
        raise
    n_places = len({pid for pid, _ in links})
    print(f"parse: {len(links)} links ({n_places} Google properties -> {len(listing_place)} listings), "
          f"{plans} floor plans, {fee_rows} fee rows, {reviews} reviews")
    export_reviews(conn)
    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("all", "search", "match", "details", "lookup", "confirmed", "parse"), default="all")
    ap.add_argument("--limit", type=int, help="lookup: only the first N targets (most reviewed first)")
    ap.add_argument("--zip", action="append", help="default: ZIPs of properties with Google reviews")
    ap.add_argument("--token-env", default="APIFY_API_TOKEN")
    ap.add_argument("--max-cost", type=float, default=1.0, help="USD cap over all runs logged in runs.jsonl")
    args = ap.parse_args()
    token = os.getenv(args.token_env, "")
    zips = args.zip or sorted({g["postal_code"] for g in google_properties() if g["postal_code"]})
    if args.step in ("all", "search"):
        print(f"search {len(zips)} ZIPs; spent so far ${spent():.2f}")
        search(token, zips, args.max_cost)
    if args.step in ("all", "details"):
        details(token, args.max_cost)
    if args.step == "lookup":
        lookup(token, args.max_cost, args.limit)
    if args.step == "confirmed":
        fetch_confirmed(token, args.max_cost)
    match()
    if args.step == "parse":
        parse()
