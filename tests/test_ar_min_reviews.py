import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.analysis.ar_review_plan import plan_rows
from src.collectors import apartmentratings as ar
from src.collectors.apartmentratings_counts import count_value, load_inventory
from src.db.reviews import export_reviews, save_review
from src.db.schema import SCHEMA


def next_data(cid="123456", count=5):
    return {"props": {"pageProps": {"dehydratedState": {"queries": [{
        "queryKey": ["searchReviewsV4", {"complexId": cid, "page": 0, "pageSize": 25}],
        "state": {"data": {"success": True, "totalHits": count, "reviews": [
            [{"id": f"review-{i}", "strings": {"review_text_s": f"Review {i}"}}]
            for i in range(count)
        ]}},
    }]}}}}


class MinimumReviewsTests(unittest.TestCase):
    def test_invalid_or_unknown_counts_are_not_zero(self):
        for value in (None, True, -1, "unknown", 3.7):
            self.assertIsNone(count_value(value))
        self.assertEqual(count_value(0), 0)
        self.assertEqual(count_value("5"), 5)

    def test_detail_count_takes_precedence_over_listing(self):
        with tempfile.TemporaryDirectory(prefix="ar_counts_") as tmp:
            root = Path(tmp)
            (root / "zips").mkdir()
            (root / "complexes").mkdir()
            row = ["123456"] + [None] * 15 + [10]
            listing = {"props": {"pageProps": {"dehydratedState": {"queries": [{
                "queryKey": ["getComplexesWithinBoundsFiltered"],
                "state": {"data": {"complexes": {"complexesShortForm": [row]}}},
            }]}}}}
            (root / "zips/78705_p1.json").write_text(json.dumps(listing), encoding="utf-8")
            (root / "complexes/123456_p1.json").write_text(json.dumps(next_data(count=4)), encoding="utf-8")
            item = load_inventory(root)["123456"]
            self.assertEqual(item["listed_review_count"], 10)
            self.assertEqual(item["effective_review_count"], 4)
            self.assertEqual(item["count_source"], "review_query")

    def test_known_low_count_never_requests_page(self):
        with patch.object(ar, "load_next_data") as load:
            self.assertFalse(ar.fetch_complex(None, "/tx/austin/example_123456/", None,
                                              min_reviews=5, known_review_count=4))
            load.assert_not_called()

    def test_live_query_below_minimum_stops_after_first_page(self):
        with tempfile.TemporaryDirectory(prefix="ar_low_") as tmp:
            with patch.object(ar, "COMPLEX_DIR", Path(tmp)), patch.object(ar, "pause"), \
                    patch.object(ar, "load_next_data", return_value=next_data(count=4)) as load:
                self.assertFalse(ar.fetch_complex(None, "/tx/austin/example_123456/", None, 5))
                self.assertEqual(load.call_count, 1)
                self.assertTrue((Path(tmp) / "123456_p1.json").exists())

    def test_exactly_five_is_collected(self):
        with tempfile.TemporaryDirectory(prefix="ar_five_") as tmp:
            with patch.object(ar, "COMPLEX_DIR", Path(tmp)), patch.object(ar, "pause"), \
                    patch.object(ar, "load_next_data", return_value=next_data(count=5)) as load:
                self.assertTrue(ar.fetch_complex(None, "/tx/austin/example_123456/", None, 5))
                self.assertEqual(load.call_count, 1)

    def test_plan_retains_google_and_checks_credible_alternatives(self):
        drafts = [
            {"place_id": "g1", "candidate_complex_id": "low", "status": "needs_review"},
            {"place_id": "g2", "candidate_complex_id": "five", "status": "strong_candidate"},
            {"place_id": "g3", "candidate_complex_id": "unknown", "status": "needs_review"},
            {"place_id": "g4", "candidate_complex_id": None, "status": "no_reliable_candidate"},
        ]
        inventory = {
            "low": {"effective_review_count": 4}, "five": {"effective_review_count": 5},
        }
        plans = plan_rows(drafts, [], inventory, 5)
        self.assertEqual([r["ar_collection_action"] for r in plans], [
            "skip_low_review_count", "collect_after_match_confirmation",
            "verify_review_count", "google_only_no_match",
        ])
        pairs = [{"place_id": "g1", "complex_id": "five", "plausible": True,
                  "address_match": True, "strong_rule": False}]
        plans = plan_rows(drafts, pairs, inventory, 5)
        self.assertEqual(plans[0]["ar_collection_action"], "review_eligible_alternative")
        self.assertEqual(plans[0]["candidate_complex_id"], "low")
        self.assertEqual(plans[0]["eligible_alternative_ids"], ["five"])

    def test_export_filters_low_ar_without_deleting_or_filtering_google(self):
        with tempfile.TemporaryDirectory(prefix="ar_export_") as tmp:
            conn = sqlite3.connect(":memory:")
            try:
                conn.executescript(SCHEMA)
                conn.execute("INSERT INTO properties(place_id,name) VALUES ('g1','Google')")
                conn.executemany("INSERT INTO ar_properties(complex_id,review_total) VALUES (?,?)",
                                 [("low", 4), ("five", 5), ("unknown", None)])
                save_review(conn, {"review_id": "g", "source": "google_maps", "place_id": "g1", "text": "Google"})
                for cid in ("low", "five", "unknown"):
                    save_review(conn, {"review_id": cid, "source": "apartmentratings",
                                       "complex_id": cid, "text": cid})
                output = Path(tmp) / "reviews.jsonl"
                self.assertEqual(export_reviews(conn, output, min_ar_reviews=5), 3)
                rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
                self.assertEqual({r["review_id"] for r in rows}, {"g", "five", "unknown"})
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 4)
                self.assertEqual(export_reviews(conn, output, min_ar_reviews=0), 4)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
