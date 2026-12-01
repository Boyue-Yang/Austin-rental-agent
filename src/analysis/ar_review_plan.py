"""Prioritize AR matching/crawling by cached review volume, without fetching.

Run: python -m src.analysis.ar_review_plan
Identity proposals remain unchanged; this is a separate collection decision.
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from src import config
from src.collectors.apartmentratings_counts import load_inventory


def plan_rows(drafts, candidates, inventory, minimum=5):
    alternatives = defaultdict(list)
    for pair in candidates:
        # A nearby unrelated property with more reviews is not a substitute.
        if pair.get("plausible") and (pair.get("address_match") or pair.get("strong_rule")):
            alternatives[pair["place_id"]].append(pair)
    plans = []
    for draft in drafts:
        cid = draft.get("candidate_complex_id")
        meta = inventory.get(cid, {})
        count = meta.get("effective_review_count")
        other_ids = []
        for pair in alternatives[draft["place_id"]]:
            other = pair["complex_id"]
            other_count = inventory.get(other, {}).get("effective_review_count")
            if other != cid and (other_count is None or other_count >= minimum):
                other_ids.append(other)
        if not cid:
            action = "google_only_no_match"
        elif count is None:
            action = "verify_review_count"
        elif count < minimum:
            action = "review_eligible_alternative" if other_ids else "skip_low_review_count"
        elif draft["status"] == "strong_candidate":
            action = "collect_after_match_confirmation"
        else:
            action = "review_match"
        plans.append({
            **draft,
            "listed_review_count": meta.get("listed_review_count"),
            "query_review_count": meta.get("query_review_count"),
            "collected_text_review_count": meta.get("collected_text_review_count"),
            "effective_review_count": count,
            "review_count_source": meta.get("count_source", "unknown"),
            "min_ar_reviews": minimum,
            "ar_collection_action": action,
            "eligible_alternative_ids": sorted(set(other_ids)),
        })
    return plans


def save_table(path, rows, fields):
    with path.with_suffix(".jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    with path.with_suffix(".csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: ";".join(value) if isinstance(value, list) else value
                for key, value in row.items()
            })


def run(draft_dir, output_dir, minimum=config.AR_MIN_REVIEWS):
    if minimum < 0:
        raise ValueError("minimum must be nonnegative")
    with (draft_dir / "property_match_draft.jsonl").open(encoding="utf-8") as stream:
        drafts = [json.loads(line) for line in stream]
    with (draft_dir / "property_match_candidates.jsonl").open(encoding="utf-8") as stream:
        candidates = [json.loads(line) for line in stream]
    inventory = load_inventory()
    plans = plan_rows(drafts, candidates, inventory, minimum)
    review_actions = {"review_match", "review_eligible_alternative", "verify_review_count"}
    queue = [row for row in plans if row["ar_collection_action"] in review_actions]
    output_dir.mkdir(parents=True, exist_ok=True)
    fields = list(plans[0]) if plans else []
    save_table(output_dir / "ar_collection_plan", plans, fields)
    save_table(output_dir / "ar_review_queue", queue, fields)
    with (output_dir / "ar_review_inventory.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for cid, value in sorted(inventory.items()):
            stream.write(json.dumps({"complex_id": cid, **value}, ensure_ascii=False) + "\n")
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "minimum_ar_reviews": minimum, "google_records_retained": len(plans),
        "ar_profiles_with_count_metadata": len(inventory),
        "ar_profiles_below_minimum": sum(
            item["effective_review_count"] is not None and item["effective_review_count"] < minimum
            for item in inventory.values()
        ),
        "ar_profiles_at_least_minimum": sum(
            item["effective_review_count"] is not None and item["effective_review_count"] >= minimum
            for item in inventory.values()
        ),
        "actions": dict(Counter(row["ar_collection_action"] for row in plans)),
        "old_match_status_by_volume": {
            status: dict(Counter(
                "unknown" if row["effective_review_count"] is None else
                "below_minimum" if row["effective_review_count"] < minimum else "at_least_minimum"
                for row in plans if row["status"] == status
            )) for status in sorted({row["status"] for row in plans})
        },
        "review_queue_rows": len(queue), "database_links_written": 0,
        "notes": [
            "Review counts come from existing cached snapshots, not a new live crawl.",
            "Complete collected text-review counts take precedence, then query totals, then listing counts.",
            "Unknown counts are not treated as zero. Exactly the minimum is retained.",
            "Google properties and reviews are never removed by this threshold.",
            "Low-volume top candidates with credible eligible alternatives remain in the review queue.",
            "Collection eligibility is separate from identity matching; no links are approved.",
        ],
    }
    (output_dir / "ar_collection_plan_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft-dir", type=Path, default=config.DB_PATH.parent / "matching")
    parser.add_argument("--output-dir", type=Path, default=config.DB_PATH.parent / "matching" / "min5")
    parser.add_argument("--min-reviews", type=int, default=config.AR_MIN_REVIEWS)
    args = parser.parse_args()
    run(args.draft_dir, args.output_dir, args.min_reviews)
