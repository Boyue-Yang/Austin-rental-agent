"""Review-volume metadata from existing AR caches, without network access."""
import json
import re
from pathlib import Path

from src import config


def count_value(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return None


def cached_queries(nd: dict):
    return nd.get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])


def listing_counts(nd: dict) -> dict[str, int | None]:
    """Short-form field 16 is reviewCount, checked against named detail cards."""
    query = next((q for q in cached_queries(nd)
                  if (q.get("queryKey") or [None])[0] == "getComplexesWithinBoundsFiltered"), {})
    result = ((query.get("state") or {}).get("data") or {}).get("complexes") or {}
    out = {}
    for row in result.get("complexesShortForm") or []:
        if isinstance(row, list) and len(row) > 16 and isinstance(row[0], str):
            out[row[0]] = count_value(row[16])
    for key in ("complexes", "leanComplexes", "trimComplexes"):
        for row in result.get(key) or []:
            if not isinstance(row, dict):
                continue
            link = row.get("aptUrl") or row.get("url") or ""
            match = re.search(r"_(\d+)/$", link) if isinstance(link, str) else None
            cid = match.group(1) if match else row.get("sComplexId")
            if isinstance(cid, str):
                out.setdefault(cid, count_value(row.get("reviewCount")))
    return out


def load_inventory(raw_dir: Path | None = None) -> dict[str, dict]:
    raw_dir = raw_dir or config.AR_RAW_DIR
    inventory = {}
    # Prefer the most recently saved listing snapshot when multiple pages repeat IDs.
    for path in sorted((raw_dir / "zips").glob("*_p*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name)):
        for cid, value in listing_counts(json.loads(path.read_text(encoding="utf-8"))).items():
            inventory.setdefault(cid, {})["listed_review_count"] = value
            inventory[cid]["listing_cache"] = str(path)
    for path in sorted((raw_dir / "complexes").glob("*_p1.json")):
        cid = path.stem.rsplit("_p", 1)[0]
        nd = json.loads(path.read_text(encoding="utf-8"))
        for query in cached_queries(nd):
            key = query.get("queryKey") or [None]
            if key[0] == "searchReviewsV4":
                params = key[1] if len(key) > 1 and isinstance(key[1], dict) else {}
                if str(params.get("complexId")) != cid or params.get("page") != 0:
                    continue
                data = (query.get("state") or {}).get("data") or {}
                if data.get("success") is not False:
                    inventory.setdefault(cid, {})["query_review_count"] = count_value(data.get("totalHits"))
                    inventory[cid]["detail_cache"] = str(path)
    state_path = raw_dir / "batch_state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        for cid, result in state.get("complexes", {}).items():
            if result.get("status") == "complete":
                value = count_value(result.get("text_review_count"))
                if value is not None:
                    inventory.setdefault(cid, {})["collected_text_review_count"] = value
    for item in inventory.values():
        actual_count = item.get("collected_text_review_count")
        query_count = item.get("query_review_count")
        item["effective_review_count"] = actual_count if actual_count is not None else (
            query_count if query_count is not None else item.get("listed_review_count")
        )
        item["count_source"] = "collected_text_reviews" if actual_count is not None else (
            "review_query" if query_count is not None else (
            "listing" if item["effective_review_count"] is not None else "unknown"
        ))
    return inventory
