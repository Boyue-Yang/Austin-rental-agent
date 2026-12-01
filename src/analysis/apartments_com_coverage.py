"""One row per property: does it have an apartments.com page, and if not, why not? For manual checking.

    python -m src.analysis.apartments_com_coverage
Output: data/processed/matching/apartments_com_coverage.csv (offline; reads the DB, match draft and lookup cache)

ac_status:
    matched            confirmed match (address/name + coordinates), detail data available
    url_confirmed      whole-community page checked manually; detail data not yet collected
    url_confirmed_historical  manually checked whole-community historical/archive page
    url_not_confirmed  Google lookup found a listing URL, but its detail page did not confirm the match
                       (detail missing, or address/coordinates disagree) -- check ac_url / ac_candidate_urls
    not_found          no corresponding whole-community page found in the searches performed;
                       this does not establish that no page exists
    not_searched       target ZIP, not yet looked up (out of Apify credit)
    out_of_scope       outside the target ZIPs, never looked for on apartments.com
    locator            apartment-locator agency, not a property
"""
import argparse
import csv
import json
import re
import sqlite3
from urllib.parse import quote

from src import config
from src.analysis.text import NON_PROPERTY
from src.collectors.apartments_com import LOOKUP_DIR, MATCH_DIR, detail_results, is_community, lookup_hits, match

OUT = MATCH_DIR / "apartments_com_coverage.csv"
RECHECK = MATCH_DIR / "apartments_com_not_found_recheck.jsonl"
RECHECK_FIELDS = (
    "recheck_outcome", "ac_page_type", "ac_candidate_urls", "recheck_notes",
    "evidence_urls", "recheck_queries", "checked_at",
)


def apply_rechecks(rows: list[dict]) -> list[dict]:
    """Keep verified URL research across offline rebuilds, without fabricating detail data."""
    if not RECHECK.exists():
        return rows
    checks = [json.loads(line) for line in RECHECK.read_text(encoding="utf-8").splitlines() if line]
    by_id = {r["place_id"]: r for r in checks}
    if len(by_id) != len(checks):
        raise ValueError("Duplicate place_id in the manual recheck file")
    unknown = set(by_id) - {r["place_id"] for r in rows}
    if unknown:
        raise ValueError(f"Manual recheck contains unknown properties: {sorted(unknown)}")
    statuses = {"community_found": "url_confirmed",
                "historical_community_found": "url_confirmed_historical",
                "needs_review": "url_not_confirmed", "not_found": "not_found"}
    detail_url = re.compile(r"https://www\.apartments\.com/(?:building/)?[a-z0-9-]+/[a-z0-9]{7}/")
    # Validate the entire batch before changing any row.
    for row in rows:
        check = by_id.get(row["place_id"])
        if not check:
            continue
        if (row["name"], row["address"]) != (check["name"], check["address"]):
            raise ValueError(f"Property identity changed since recheck: {row['place_id']}")
        outcome = check["recheck_outcome"]
        if outcome not in statuses:
            raise ValueError(f"Unknown recheck outcome: {outcome}")
        if outcome in ("community_found", "historical_community_found"):
            if not detail_url.fullmatch(check["ac_url"]) or "-unit-" in check["ac_url"]:
                raise ValueError(f"Invalid whole-community URL: {check['ac_url']}")
            if not check["ac_name"] or not check["ac_address"]:
                raise ValueError(f"Missing page identity: {row['place_id']}")
    for row in rows:
        for field in RECHECK_FIELDS:
            row.setdefault(field, "")
        check = by_id.get(row["place_id"])
        if not check:
            continue
        for field in RECHECK_FIELDS:
            value = check.get(field, "")
            row[field] = " || ".join(value) if isinstance(value, list) else value
        # A later strong match with collected details takes precedence over URL-only research.
        if row["ac_status"] == "matched":
            continue
        outcome = check["recheck_outcome"]
        # not_found from a manual review also overrides an automatic url_not_confirmed candidate.
        row["ac_status"] = statuses[outcome]
        for field in ("ac_url", "ac_name", "ac_address"):
            row[field] = check[field]
        row["distance_m"] = ""
    return rows


def write_coverage(rows: list[dict]) -> None:
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if RECHECK.exists():
        checks = [json.loads(line) for line in RECHECK.read_text(encoding="utf-8").splitlines() if line]
        audit_path = RECHECK.with_suffix(".csv")
        with audit_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(checks[0]))
            writer.writeheader()
            writer.writerows({k: " || ".join(v) if isinstance(v, list) else v for k, v in c.items()}
                             for c in checks)
    counts = {}
    for row in rows:
        counts[row["ac_status"]] = counts.get(row["ac_status"], 0) + 1
    print(json.dumps({"properties": len(rows), "ac_status": counts, "output": str(OUT)}, indent=2))


def run() -> None:
    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    props = conn.execute("SELECT place_id, name, address, postal_code, review_count FROM properties "
                         "ORDER BY postal_code, review_count DESC").fetchall()
    conn.close()
    matches = {r["place_id"]: r for r in match(write=False)}
    details = detail_results()
    rows = []
    for pid, name, address, zip_code, n_reviews in props:
        m = matches.get(pid) or {}
        lookup = LOOKUP_DIR / f"{pid}.json"
        item = json.loads(lookup.read_text(encoding="utf-8"))["item"] if lookup.exists() else None
        hits = [h for h in (lookup_hits({"google_name": name, "google_address": address}, item) if item else [])
                if is_community(None, details.get(h["listing_id"]))]  # single-unit ads are not community pages
        if NON_PROPERTY.search(name or ""):
            status = "locator"
        elif m.get("status") in ("strong", "manual") and m.get("has_detail"):
            status = "matched"
        elif hits:
            status = "url_not_confirmed"
        elif item is not None:
            status = "not_found"
        elif zip_code in config.AR_ZIP_CODES:
            status = "not_searched"
        else:
            status = "out_of_scope"
        if status == "matched":
            ac_url, ac_name, ac_address = m.get("ac_url"), m.get("ac_name"), m.get("ac_address")
        elif hits:
            ac_url, ac_name, ac_address = hits[0]["url"], hits[0]["title"], ""
        else:
            ac_url = ac_name = ac_address = ""
        titles = [f"{r.get('title')} <{r.get('url')}>" for r in (item or {}).get("organicResults", [])[:3]]
        rows.append({
            "place_id": pid, "name": name, "address": address, "zip": zip_code, "google_reviews": n_reviews,
            "target_zip": zip_code in config.AR_ZIP_CODES, "ac_status": status,
            "ac_url": ac_url, "ac_name": ac_name, "ac_address": ac_address,
            "distance_m": m.get("distance_m") if status == "matched" else "",
            "lookup_query": ((item or {}).get("searchQuery") or {}).get("term", ""),
            "lookup_top_results": " || ".join(titles),
            "google_maps_url": f"https://www.google.com/maps/place/?q=place_id:{pid}",
            "check_url": "https://www.google.com/search?q=" + quote(f'site:apartments.com "{name}" Austin'),
        })
    write_coverage(apply_rechecks(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply-rechecks", action="store_true",
                        help="apply saved URL research to the current CSV without rebuilding other rows")
    args = parser.parse_args()
    if args.apply_rechecks:
        with OUT.open(newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        write_coverage(apply_rechecks(rows))
    else:
        run()
