import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from src.analysis.apply_property_matches import apply_matches
from src.db import schema
from src.db.reviews import save_review


class ApplyMatchesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="apply_ar_links_")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.database = self.root / "test.db"
        self.a1, self.a2, self.a3 = "9199332346275198212", "78705", "unmatched"
        with patch.object(schema, "DB_PATH", self.database), closing(schema.connect()) as conn:
            conn.executemany("INSERT INTO properties(place_id,name) VALUES (?,?)",
                             [("g1", "Google main"), ("g2", "Google second")])
            for cid in (self.a1, self.a2, self.a3):
                conn.execute("INSERT INTO ar_properties(complex_id,name,review_total) VALUES (?,?,5)",
                             (cid, "AR " + cid))
                for number in range(5):
                    posted = "2024-01-01T00:00:00Z" if cid == self.a3 else (
                        "2021-12-31T23:00:00Z" if number < 2 else "2022-01-01T01:00:00Z")
                    if cid == self.a1 and number == 2:
                        posted = "2021-12-31T19:00:00-05:00"  # Exactly the UTC cutoff.
                    save_review(conn, {"source": "apartmentratings", "review_id": f"{cid}-{number}",
                                       "complex_id": cid, "text": "AR text", "posted_at": posted})
            save_review(conn, {"source": "google_maps", "review_id": self.a1 + "-0", "place_id": "g1",
                               "text": "Google original", "posted_at": "2023-01-01T00:00:00Z"})
            save_review(conn, {"source": "google_maps", "review_id": "old-google", "place_id": "g2",
                               "text": "Old Google original", "posted_at": "2020-01-01T00:00:00Z"})
            conn.commit()
        self.links = [{"complex_id": cid, "place_id": "g1", "approved": True,
                       "expected_text_review_count": 5} for cid in (self.a1, self.a2)]

    def plan(self, links=None):
        path = self.root / "approved.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in (self.links if links is None else links)),
                        encoding="utf-8")
        return path

    def snapshot(self, *, omit_ar_google_id=False):
        with closing(sqlite3.connect(self.database)) as conn:
            fields = [row[1] for row in conn.execute("PRAGMA table_info(reviews)")]
            columns = ["CASE WHEN source='apartmentratings' THEN NULL ELSE place_id END"
                       if field == "place_id" and omit_ar_google_id else field for field in fields]
            return (conn.execute("SELECT * FROM properties ORDER BY place_id").fetchall(),
                    conn.execute(f"SELECT {','.join(columns)} FROM reviews ORDER BY source,review_id").fetchall())

    def test_many_ar_profiles_can_share_one_google_without_duplicating_reviews(self):
        original = self.snapshot(omit_ar_google_id=True)
        report = apply_matches(self.database, self.plan())
        self.assertEqual(self.snapshot(omit_ar_google_id=True), original)
        self.assertEqual(report["new_links_written"], 2)
        self.assertEqual(report["new_review_google_ids_filled"], 10)
        self.assertEqual(report["linked_google_properties"], 1)
        self.assertEqual(report["full_export_rows"], 17)
        self.assertEqual(report["merged_review_counts"], {"apartmentratings": 6, "google_maps": 1})
        self.assertEqual(report["analysis_export_rows"], 7)
        self.assertEqual(report["unmatched_recent_ar_reviews"], 5)
        self.assertEqual(report["unmatched_recent_ar_properties"], 1)
        data = [json.loads(line) for line in Path(report["analysis_export"]).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len({(row["source"], row["review_id"]) for row in data}), 7)
        ar = [row for row in data if row["source"] == "apartmentratings"]
        self.assertTrue(all(row["canonical_place_id"] == row["place_id"] == "g1" for row in ar))
        self.assertTrue(all(row["property_name"] == "Google main" for row in ar))
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews_2022_matched").fetchone()[0], 7)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews WHERE source='apartmentratings' "
                                          "AND place_id IS NULL").fetchone()[0], 5)
        with closing(sqlite3.connect(report["database_backup"])) as backup:
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM ar_properties WHERE place_id IS NOT NULL").fetchone()[0], 0)
        repeated = apply_matches(self.database, self.plan())
        self.assertEqual(repeated["new_links_written"], 0)
        self.assertEqual(repeated["existing_identical_links"], 2)
        self.assertEqual(repeated["new_review_google_ids_filled"], 0)
        self.assertEqual(repeated["analysis_export_rows"], 7)

    def test_unknown_or_unapproved_links_do_not_change_data(self):
        original = self.snapshot()
        for override in ({"place_id": "missing"}, {"approved": False}, {"complex_id": 78705}):
            with self.subTest(override=override):
                row = {**self.links[0], **override}
                with self.assertRaises(ValueError):
                    apply_matches(self.database, self.plan([row]))
                self.assertEqual(self.snapshot(), original)
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ar_properties WHERE place_id IS NOT NULL").fetchone()[0], 0)

    def test_one_ar_profile_cannot_receive_two_google_ids(self):
        rows = [self.links[0], {**self.links[0], "place_id": "g2"}]
        with self.assertRaises(ValueError):
            apply_matches(self.database, self.plan(rows))

    def test_existing_approved_link_is_not_silently_replaced(self):
        apply_matches(self.database, self.plan())
        with self.assertRaises(ValueError):
            apply_matches(self.database, self.plan([{**self.links[0], "place_id": "g2"}]))
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute("SELECT place_id FROM ar_properties WHERE complex_id=?", (self.a1,)).fetchone()[0], "g1")

    def test_database_failure_rolls_back_the_whole_mapping_batch(self):
        with closing(sqlite3.connect(self.database)) as conn:
            conn.execute("CREATE TRIGGER stop_second BEFORE UPDATE OF place_id ON ar_properties "
                         "WHEN NEW.complex_id='78705' BEGIN SELECT RAISE(ABORT,'test failure'); END")
            conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            apply_matches(self.database, self.plan())
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ar_properties WHERE place_id IS NOT NULL").fetchone()[0], 0)
        self.assertFalse((self.root / "reviews.jsonl").exists())
        self.assertEqual(len(list((self.root / "backups").glob("*.db"))), 1)


if __name__ == "__main__":
    unittest.main()
