"""Resumable all-complex AR review collection, then filter completed low-volume profiles.

Run: python -m src.collectors.apartmentratings_batch
All raw pages are retained. Only completed complexes with <5 distinct text
reviews are removed from the active AR review table; Google data is untouched.
"""
import argparse
import json
import math
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from src import config
from src.collectors import apartmentratings as ar
from src.db.reviews import export_reviews

STATE_PATH = config.AR_RAW_DIR / "batch_state.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def save_state(state):
    complete = [value for value in state["complexes"].values() if value.get("status") == "complete"]
    minimum = state.get("minimum_text_reviews", 5)
    state["summary"] = {
        "completed_complexes": len(complete), "target_complexes": state.get("target_count"),
        "raw_text_reviews": sum(value.get("text_review_count", 0) for value in complete),
        "retained_complexes": sum(value.get("text_review_count", 0) >= minimum for value in complete),
        "excluded_complexes": sum(value.get("text_review_count", 0) < minimum for value in complete),
        "cached_pages": sum(value.get("pages", 0) for value in complete),
    }
    state["status_counts"] = dict(Counter(value["status"] for value in state["complexes"].values()))
    state["updated_at"] = now()
    temporary = STATE_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(STATE_PATH)


def inspect_cache(cid):
    first = ar.COMPLEX_DIR / f"{cid}_p1.json"
    if not first.exists():
        return None
    ids, texts, totals = set(), set(), set()
    page_number, expected = 1, None
    while expected is None or page_number <= expected:
        path = ar.COMPLEX_DIR / f"{cid}_p{page_number}.json"
        if not path.exists():
            return None
        try:
            nd = json.loads(path.read_text(encoding="utf-8"))
            query = next(q for q in nd["props"]["pageProps"]["dehydratedState"]["queries"]
                         if (q.get("queryKey") or [None])[0] == "searchReviewsV4")
            params, data = query["queryKey"][1], query["state"]["data"]
            total, size = data["totalHits"], params["pageSize"]
            if str(params["complexId"]) != cid or params["page"] != page_number - 1:
                return None
            if data.get("success") is False or not isinstance(total, int) or total < 0 or size <= 0:
                return None
            expected = max(expected or 1, math.ceil(total / size))
            totals.add(total)
            for review in ar.review_records(data):
                rid = review.get("id") or (review.get("strings") or {}).get("id")
                if rid:
                    ids.add(rid)
                    if ar.parse_review(review, cid) is not None:
                        texts.add(rid)
        except (ValueError, KeyError, TypeError, StopIteration):
            return None
        page_number += 1
    recovered_count = 0
    for review in ar.recovery_data(cid).get("reviews", []):
        rid = review.get("id") or (review.get("strings") or {}).get("id")
        if rid:
            recovered_count += rid not in ids
            ids.add(rid)
            if ar.parse_review(review, cid) is not None:
                texts.add(rid)
    api_pages = 0
    for path in (ar.COMPLEX_DIR.parent / "api_review_pages").glob(f"{cid}_p*.json"):
        try:
            cached = ar.read_api_page(path, cid)
        except (ValueError, KeyError, TypeError):
            return None
        api_pages += 1
        totals.add(cached["data"]["totalHits"])
        for review in ar.review_records(cached["data"]):
            rid = review.get("id") or (review.get("strings") or {}).get("id")
            if rid:
                ids.add(rid)
                if ar.parse_review(review, cid) is not None:
                    texts.add(rid)
    if len(ids) < max(totals):
        return None
    return {"query_total": max(totals), "reported_totals": sorted(totals), "pages": expected,
            "unique_reviews": len(ids), "text_review_count": len(texts),
            "recovered_review_count": recovered_count, "api_pages": api_pages}


def recover_archived_reviews(cid):
    """Recover reviews displaced between offset pages from retained snapshots."""
    current_ids, totals, archived = set(), set(), {}
    source_url = None
    current = list(ar.COMPLEX_DIR.glob(f"{cid}_p*.json"))
    history = []
    for folder in ("retry_archive", "front_refresh_archive"):
        history.extend((config.AR_RAW_DIR / folder / cid).rglob("*.json"))
    for path in sorted(history, key=lambda p: p.stat().st_mtime_ns) + current:
        nd = json.loads(path.read_text(encoding="utf-8"))
        query = next((q for q in nd.get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
                      if (q.get("queryKey") or [None])[0] == "searchReviewsV4"), None)
        if not query or str(query["queryKey"][1].get("complexId")) != cid:
            continue
        data = query["state"]["data"]
        if data.get("success") is False:
            continue
        is_current = path.parent.resolve() == ar.COMPLEX_DIR.resolve()
        if is_current:
            totals.add(data["totalHits"])
            source_path = (ar.queries(nd).get("getComplexURL") or {}).get("url")
            if source_path:
                source_url = ar.SITE + source_path
        for review in ar.review_records(data):
            rid = review.get("id") or (review.get("strings") or {}).get("id")
            if not rid or str(review.get("complexId", cid)) != cid:
                continue
            if is_current:
                current_ids.add(rid)
            else:
                archived[rid] = (review, str(path.relative_to(config.AR_RAW_DIR)))
    missing = {rid: item for rid, item in archived.items() if rid not in current_ids}
    if not totals or not missing or len(current_ids) + len(missing) < max(totals):
        return None
    payload = {
        "complex_id": cid, "query_total": max(totals), "recovered_at": now(),
        "source_url": source_url,
        "reviews": [item[0] for item in missing.values()],
        "provenance": {rid: item[1] for rid, item in missing.items()},
    }
    ar.redact_reviewer_identity(payload)
    path = config.AR_RAW_DIR / "recovered_reviews" / f"{cid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    result = inspect_cache(cid)
    if result:
        print(f"RECOVERED {cid}: {len(missing)} displaced reviews from archived snapshots", flush=True)
    return result


def reconcile_front_pages(page, cid, path_url, limit=3):
    """Recover new reviews inserted while offset pagination was in progress."""
    archive = config.AR_RAW_DIR / "front_refresh_archive" / cid / str(time.time_ns())
    if not archive.resolve().is_relative_to(config.AR_RAW_DIR.resolve()):
        raise RuntimeError("Unexpected front-page archive path.")
    for number in range(1, limit + 1):
        # The unparameterized landing page can be older than paginated responses.
        url = ar.SITE + path_url + f"?page={number}"
        nd = ar.load_next_data(page, url)
        if nd is None:
            return None
        query = next((q for q in nd.get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
                      if (q.get("queryKey") or [None])[0] == "searchReviewsV4"), None)
        if query is None:
            return None
        params = query["queryKey"][1]
        if str(params.get("complexId")) != cid or params.get("page") != number - 1:
            return None
        path = ar.COMPLEX_DIR / f"{cid}_p{number}.json"
        if path.exists():
            archive.mkdir(parents=True, exist_ok=True)
            (archive / path.name).write_bytes(path.read_bytes())
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(nd, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
        ar.pause()
        result = inspect_cache(cid)
        if result:
            print(f"RECONCILED {cid}: {result['unique_reviews']} distinct reviews after refreshing {number} front pages",
                  flush=True)
            return result
    return None


def archive_cache(cid):
    destination = config.AR_RAW_DIR / "retry_archive" / cid / str(time.time_ns())
    source = ar.COMPLEX_DIR.resolve()
    if not source.is_relative_to(config.ROOT.resolve()) or not destination.resolve().is_relative_to(config.AR_RAW_DIR.resolve()):
        raise RuntimeError("Cache archive path is outside the project.")
    destination.mkdir(parents=True, exist_ok=True)
    for path in source.glob(f"{cid}_p*.json"):
        if path.parent.resolve() != source:
            raise RuntimeError("Unexpected cache path.")
        path.replace(destination / path.name)


def ingest(state, ids, minimum):
    if not ids:
        return
    if not state.get("database_backup"):
        backup = config.DB_PATH.parent / "backups" / f"austin_housing_before_ar_batch_{time.time_ns()}.db"
        backup.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(config.DB_PATH)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)
        state["database_backup"] = str(backup)
        save_state(state)
    ar.parse(min_reviews=0, complex_ids=set(ids), write_export=False)
    low = [cid for cid in ids if state["complexes"][cid]["text_review_count"] < minimum]
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        if low:
            conn.executemany(
                "DELETE FROM reviews WHERE source='apartmentratings' AND complex_id=?",
                [(cid,) for cid in low],
            )
        conn.commit()
    for cid in ids:
        state["complexes"][cid]["ingested"] = True
        state["complexes"][cid]["retained"] = cid not in low
    save_state(state)


def sync_cached_progress(minimum=5, final=False):
    """Ingest caches; do not run alongside another writer of batch_state.json."""
    catalog = config.DB_PATH.parent / "apartmentratings_properties.jsonl"
    with catalog.open(encoding="utf-8") as stream:
        targets = {row["complex_id"]: row for row in map(json.loads, stream)}
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {
        "started_at": now(), "complexes": {}, "mode": "fetch_all_then_filter",
    }
    pending = []
    for cid in targets:
        old = state["complexes"].get(cid, {})
        if old.get("status") == "complete" and old.get("ingested") and not final:
            continue
        cached = inspect_cache(cid)
        if cached:
            state["complexes"][cid] = {**old, **cached, "status": "complete"}
            pending.append(cid)
        elif old.get("status") == "complete":
            state["complexes"][cid] = {
                "status": "pending", "error": "Previously completed cache failed validation",
            }
    state.update(target_count=len(targets), minimum_text_reviews=minimum)
    ingest(state, pending, minimum)
    complete = [v for v in state["complexes"].values() if v.get("status") == "complete"]
    summary = {
        "completed_complexes": len(complete), "target_complexes": len(targets),
        "raw_text_reviews": sum(v["text_review_count"] for v in complete),
        "retained_complexes": sum(v["text_review_count"] >= minimum for v in complete),
        "excluded_complexes": sum(v["text_review_count"] < minimum for v in complete),
        "cached_pages": sum(v["pages"] for v in complete),
    }
    state["summary"] = summary
    state["run_status"] = "complete" if final and len(complete) == len(targets) else "running"
    with closing(sqlite3.connect(config.DB_PATH)) as conn:
        if pending or final:
            export_reviews(conn, min_ar_reviews=0)
        state["active_review_counts"] = dict(conn.execute("SELECT source,COUNT(*) FROM reviews GROUP BY source"))
    save_state(state)
    print("CACHE_PROGRESS " + json.dumps(summary), flush=True)
    return state


def collect(minimum=5, attempts=3):
    catalog = config.DB_PATH.parent / "apartmentratings_properties.jsonl"
    with catalog.open(encoding="utf-8") as stream:
        targets = [json.loads(line) for line in stream]
    targets = {row["complex_id"]: row for row in targets}
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {
        "started_at": now(), "complexes": {}, "mode": "fetch_all_then_filter",
    }
    state["target_count"] = len(targets)
    state["minimum_text_reviews"] = minimum
    state["run_status"] = "running"
    pending_ingest = []
    for cid in targets:
        old = state["complexes"].get(cid, {})
        cached = inspect_cache(cid)
        if cached:
            state["complexes"][cid] = {**old, **cached, "status": "complete"}
            if not old.get("ingested"):
                pending_ingest.append(cid)
        elif old.get("status") == "complete":
            state["complexes"][cid] = {
                "status": "pending", "error": "Previously completed cache failed validation",
            }
    save_state(state)
    ingest(state, pending_ingest, minimum)
    pending_ingest.clear()
    consecutive_blocks = 0
    try:
        with sync_playwright() as p:
            context = ar.chrome_context(p)
            browser_context = context.__enter__()
            try:
                page = browser_context.pages[0] if browser_context.pages else browser_context.new_page()
                for index, (cid, row) in enumerate(targets.items(), 1):
                    if state["complexes"].get(cid, {}).get("status") == "complete":
                        continue
                    print(f"BATCH [{index}/{len(targets)}] {row['name']} ({cid})", flush=True)
                    error = None
                    for attempt in range(1, attempts + 1):
                        try:
                            ar.fetch_complex(page, row["url"][len(ar.SITE):], None,
                                             min_reviews=0, known_review_count=None)
                            result = inspect_cache(cid)
                            if result is None:
                                raise RuntimeError("Cache completeness check failed")
                            state["complexes"][cid] = {
                                **result, "status": "complete", "completed_at": now(), "attempts": attempt,
                            }
                            pending_ingest.append(cid)
                            consecutive_blocks = 0
                            error = None
                            break
                        except (PlaywrightError, RuntimeError, TimeoutError, ValueError, OSError) as exc:
                            if "Incomplete reviews" in str(exc):
                                try:
                                    result = reconcile_front_pages(page, cid, row["url"][len(ar.SITE):])
                                    if not result:
                                        result = recover_archived_reviews(cid)
                                    if not result:
                                        ar.fetch_api_reviews(page, row["url"][len(ar.SITE):])
                                        result = inspect_cache(cid)
                                    if result:
                                        state["complexes"][cid] = {
                                            **result, "status": "complete", "completed_at": now(),
                                            "attempts": attempt, "front_reconciled": True,
                                        }
                                        pending_ingest.append(cid)
                                        error = None
                                        consecutive_blocks = 0
                                        break
                                except (PlaywrightError, RuntimeError, TimeoutError, ValueError, OSError) as recovery_error:
                                    exc = recovery_error
                            error = f"{type(exc).__name__}: {exc}"
                            if "returned 404" in str(exc):
                                state["complexes"][cid] = {"status": "not_found", "error": error, "attempts": attempt}
                                error = None
                                break
                            blocked = (isinstance(exc, ar.CloudflareChallengeError)
                                       or isinstance(exc, ar.HTTPAccessError) and exc.status in (403, 429)
                                       or "HTTP 429" in str(exc) or "HTTP 403" in str(exc))
                            consecutive_blocks = consecutive_blocks + 1 if blocked else 0
                            print(f"RETRY {cid} ({attempt}/{attempts}): {error}", flush=True)
                            if blocked:
                                config.AR_DELAY_SECONDS = (min(30, 8 + consecutive_blocks * 3),
                                                           min(45, 14 + consecutive_blocks * 4))
                            if attempt < attempts:
                                wait = min(180, (30 if blocked else 10) * 2 ** (attempt - 1))
                                wait = max(wait, getattr(exc, "retry_after", None) or 0)
                                print(f"Cooling down {wait}s; next request delay {config.AR_DELAY_SECONDS}", flush=True)
                                time.sleep(wait)
                                if blocked or isinstance(exc, ar.TargetClosedError):
                                    context.__exit__(None, None, None)
                                    context = ar.chrome_context(p)
                                    browser_context = context.__enter__()
                                    page = browser_context.pages[0] if browser_context.pages else browser_context.new_page()
                                elif ("Incomplete reviews" in str(exc) or "repeated review page" in str(exc)
                                      or isinstance(exc, json.JSONDecodeError)):
                                    archive_cache(cid)
                    if error:
                        state["complexes"][cid] = {"status": "failed", "error": error, "attempts": attempts}
                    save_state(state)
                    if len(pending_ingest) >= 10:
                        ingest(state, pending_ingest, minimum)
                        pending_ingest.clear()
                    complete = sum(v["status"] == "complete" for v in state["complexes"].values())
                    print(f"PROGRESS {complete}/{len(targets)} complete; "
                          f"{sum(v.get('text_review_count',0) for v in state['complexes'].values())} text reviews cached",
                          flush=True)
                    if consecutive_blocks >= attempts:
                        state["run_status"] = "rate_limited"
                        print("Persistent access challenge; progress saved for a later retry.", flush=True)
                        break
            finally:
                context.__exit__(None, None, None)
    finally:
        ingest(state, pending_ingest, minimum)
        with closing(sqlite3.connect(config.DB_PATH)) as conn:
            export_reviews(conn, min_ar_reviews=0)
            state["active_review_counts"] = dict(conn.execute("SELECT source,COUNT(*) FROM reviews GROUP BY source"))
        statuses = Counter(v["status"] for v in state["complexes"].values())
        state["status_counts"] = dict(statuses)
        if state["run_status"] == "running":
            state["run_status"] = "complete" if statuses["complete"] == len(targets) else "partial"
        save_state(state)
    print(json.dumps({key: value for key, value in state.items() if key != "complexes"}, indent=2), flush=True)
    return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-reviews", type=int, default=5)
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    if args.min_reviews < 0 or args.attempts < 1:
        parser.error("minimum must be nonnegative and attempts must be positive")
    collect(args.min_reviews, args.attempts)
