"""Apply explicitly approved AR -> Google links and refresh review exports.

Run: python -m src.analysis.apply_property_matches --links <approved.jsonl>
One AR complex has one Google target; several AR profiles can share a Google ID.
Unapproved, unknown, or conflicting targets fail before any mapping is changed.
"""
import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from src import config
from src.db.reviews import export_reviews
from src.db.schema import sync_confirmed_review_links, refresh_review_views


def load_links(path):
    links = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    seen = set()
    for row in links:
        if row.get("approved") is not True:
            raise ValueError("Every input link must have an explicit approved=true decision")
        for field in ("complex_id", "place_id"):
            value = row.get(field)
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{field} must be a nonempty native string ID")
        if row["complex_id"] in seen:
            raise ValueError(f"More than one decision for AR complex {row['complex_id']}")
        seen.add(row["complex_id"])
    if not links:
        raise ValueError("No approved links were supplied")
    return links


def validate_links(conn, links):
    existing = 0
    for row in links:
        cid, gid = row["complex_id"], row["place_id"]
        ar = conn.execute("SELECT place_id FROM ar_properties WHERE complex_id=?", (cid,)).fetchone()
        if ar is None or conn.execute("SELECT 1 FROM properties WHERE place_id=?", (gid,)).fetchone() is None:
            raise ValueError(f"Unknown native property ID in link {cid} -> {gid}")
        if ar[0] and ar[0] != gid:
            raise ValueError(f"AR complex {cid} already has a different approved Google ID")
        existing += ar[0] == gid
        count = conn.execute(
            "SELECT COUNT(*) FROM reviews WHERE source='apartmentratings' AND complex_id=? "
            "AND LENGTH(TRIM(COALESCE(text,'')))>0", (cid,),
        ).fetchone()[0]
        if count < 5:
            raise ValueError(f"AR complex {cid} does not have five stored text reviews")
        if row.get("expected_text_review_count", count) != count:
            raise ValueError(f"Stored review count changed for AR complex {cid}")
        if conn.execute(
            "SELECT 1 FROM reviews WHERE source='apartmentratings' AND complex_id=? "
            "AND place_id IS NOT NULL AND place_id<>? LIMIT 1", (cid, gid),
        ).fetchone():
            raise ValueError(f"AR review rows for {cid} contain a conflicting Google ID")
    return existing


def apply_matches(database: Path, links_path: Path, *, since="2022-01-01", report_path=None):
    database, links_path = Path(database).resolve(), Path(links_path).resolve()
    since = date.fromisoformat(since).isoformat()
    if not database.is_file():
        raise FileNotFoundError(database)
    links = load_links(links_path)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = database.parent / "backups" / f"{database.stem}_before_ar_links_{stamp}.db"
    with closing(sqlite3.connect(database, timeout=30)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        validate_links(conn, links)
        backup.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(backup)) as target:
            conn.backup(target)
        before = dict(conn.execute("SELECT source,COUNT(*) FROM reviews GROUP BY source"))
        try:
            conn.execute("BEGIN IMMEDIATE")
            already_present = validate_links(conn, links)
            conn.executemany("UPDATE ar_properties SET place_id=? WHERE complex_id=?",
                             [(row["place_id"], row["complex_id"]) for row in links])
            review_ids_filled = sync_confirmed_review_links(conn)
            refresh_review_views(conn)
            after = dict(conn.execute("SELECT source,COUNT(*) FROM reviews GROUP BY source"))
            if before != after:
                raise RuntimeError("Applying links unexpectedly changed review counts")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        full_output = database.parent / "reviews.jsonl"
        period = since[:4] if since.endswith("-01-01") else since.replace("-", "")
        analysis_output = database.parent / f"reviews_{period}_matched.jsonl"
        full_rows = export_reviews(conn, full_output, min_ar_reviews=0)
        analysis_rows = export_reviews(conn, analysis_output, min_ar_reviews=0,
                                       since=since, matched_ar_only=True)
        recent_counts = dict(conn.execute(
            "SELECT source,COUNT(*) FROM review_dataset d WHERE julianday(posted_at)>=julianday(?) "
            "AND (source<>'apartmentratings' OR EXISTS (SELECT 1 FROM properties p "
            "WHERE p.place_id=d.canonical_place_id)) GROUP BY source", (since,),
        ))
        unmatched = conn.execute(
            "SELECT COUNT(*),COUNT(DISTINCT complex_id) FROM review_dataset d "
            "WHERE source='apartmentratings' AND julianday(posted_at)>=julianday(?) "
            "AND NOT EXISTS (SELECT 1 FROM properties p WHERE p.place_id=d.canonical_place_id)", (since,),
        ).fetchone()
        linked = conn.execute(
            "SELECT COUNT(*),COUNT(DISTINCT a.place_id) FROM ar_properties a "
            "JOIN properties p ON p.place_id=a.place_id",
        ).fetchone()
        report = {
            "status": "complete", "applied_at": datetime.now(timezone.utc).isoformat(),
            "approved_links_input": len(links), "new_links_written": len(links)-already_present,
            "existing_identical_links": already_present,
            "new_review_google_ids_filled": review_ids_filled,
            "linked_ar_properties": linked[0], "linked_google_properties": linked[1],
            "review_counts_unchanged": before == after, "all_review_counts": after,
            "reviews_since": since, "merged_review_counts": recent_counts,
            "unmatched_recent_ar_reviews": unmatched[0], "unmatched_recent_ar_properties": unmatched[1],
            "full_export_rows": full_rows, "analysis_export_rows": analysis_rows,
            "full_export": str(full_output), "analysis_export": str(analysis_output),
            "database_backup": str(backup), "approval_file": str(links_path),
            "approval_sha256": hashlib.sha256(links_path.read_bytes()).hexdigest(),
            "approval_groups": dict(Counter(row.get("approval_group", "unspecified") for row in links)),
            "notes": ["Approved Google IDs are stored in ar_properties.place_id and AR reviews.place_id; source review IDs and bodies are retained.",
                      "The merged export includes Google reviews and matched AR reviews since the specified UTC date.",
                      "Unmatched and historical AR reviews remain in the full database and export."],
        }
    report_path = report_path or database.parent / "matching" / "property_match_application_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = report_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(report_path)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=config.DB_PATH)
    parser.add_argument("--links", type=Path, required=True)
    parser.add_argument("--since", default="2022-01-01")
    args = parser.parse_args()
    apply_matches(args.database, args.links, since=args.since)
