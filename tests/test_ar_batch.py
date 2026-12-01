import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from src import config
from src.collectors import apartmentratings as ar, apartmentratings_batch as batch
from src.db import schema
from src.db.reviews import save_review
from test_ar_min_reviews import next_data


class BatchTests(unittest.TestCase):
    def test_cached_pages_exclude_reviewer_identity_but_retain_content(self):
        page = {"reviews": [[{"id": "review-1", "strings": {
            "author_s": "Reviewer", "review_text_s": "Useful review",
        }, "longs": {"user_id_l": 123, "response_id_l": 456}}]]}
        self.assertEqual(ar.redact_reviewer_identity(page), 2)
        review = page["reviews"][0][0]
        self.assertEqual(review["id"], "review-1")
        self.assertEqual(review["strings"], {"review_text_s": "Useful review"})
        self.assertEqual(review["longs"], {"response_id_l": 456})

    def test_cache_requires_all_pages_and_counts_distinct_text_reviews(self):
        with tempfile.TemporaryDirectory(prefix="ar_batch_cache_") as temporary:
            folder = Path(temporary)
            first = next_data(count=5)
            query = first["props"]["pageProps"]["dehydratedState"]["queries"][0]
            query["queryKey"][1]["pageSize"] = 3
            query["state"]["data"]["reviews"] = query["state"]["data"]["reviews"][:3]
            (folder / "123456_p1.json").write_text(json.dumps(first), encoding="utf-8")
            with patch.object(ar, "COMPLEX_DIR", folder):
                self.assertIsNone(batch.inspect_cache("123456"))
                second = next_data(count=5)
                query = second["props"]["pageProps"]["dehydratedState"]["queries"][0]
                query["queryKey"][1].update(page=1, pageSize=3)
                query["state"]["data"]["reviews"] = query["state"]["data"]["reviews"][3:]
                (folder / "123456_p2.json").write_text(json.dumps(second), encoding="utf-8")
                result = batch.inspect_cache("123456")
                self.assertEqual(result["text_review_count"], 5)
                self.assertEqual(result["pages"], 2)

    def test_rate_limit_retains_retry_after(self):
        error = ar.HTTPAccessError(429, "https://example.test", "120")
        self.assertEqual(error.status, 429)
        self.assertEqual(error.retry_after, 120)

    def test_api_cache_rejects_cross_property_or_wrong_page_records(self):
        with tempfile.TemporaryDirectory(prefix="ar_api_cache_") as temporary:
            path = Path(temporary) / "123456_p1.json"
            data = next_data(count=6)["props"]["pageProps"]["dehydratedState"]["queries"][0]["state"]["data"]
            payload = {"complex_id": "123456", "params": {"complexId": "123456", "page": "0"}, "data": data}
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(ar.read_api_page(path, "123456")["data"]["totalHits"], 6)
            payload["params"]["page"] = "1"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                ar.read_api_page(path, "123456")
            payload["params"]["page"] = "0"
            payload["complex_id"] = "654321"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ValueError):
                ar.read_api_page(path, "123456")

    def test_offset_reordering_recovers_native_reviews_from_archived_pages(self):
        with tempfile.TemporaryDirectory(prefix="ar_offset_recovery_") as temporary:
            root = Path(temporary)
            raw = root / "complexes"
            raw.mkdir()
            history = root / "front_refresh_archive" / "123456" / "snapshot"
            history.mkdir(parents=True)
            for number, indices, folder in ((1, [0, 1, 2], raw), (2, [2, 3, 4], raw),
                                            (1, [0, 1, 5], history)):
                data = next_data(count=6)
                query = data["props"]["pageProps"]["dehydratedState"]["queries"][0]
                query["queryKey"][1].update(page=number - 1, pageSize=3)
                rows = query["state"]["data"]["reviews"]
                query["state"]["data"]["reviews"] = [rows[i] for i in indices]
                (folder / f"123456_p{number}.json").write_text(json.dumps(data), encoding="utf-8")
            database = root / "test.db"
            with closing(sqlite3.connect(database)) as conn:
                conn.executescript(schema.SCHEMA)
            with patch.object(ar, "COMPLEX_DIR", raw), patch.object(config, "AR_RAW_DIR", root), \
                    patch.object(config, "DB_PATH", database), patch.object(schema, "DB_PATH", database), \
                    patch.object(ar, "ZIP_DIR", root / "zips"), \
                    patch.object(batch, "STATE_PATH", root / "state.json"):
                self.assertIsNone(batch.inspect_cache("123456"))
                result = batch.recover_archived_reviews("123456")
                self.assertEqual(result["unique_reviews"], 6)
                self.assertEqual(result["recovered_review_count"], 1)
                state = {"complexes": {"123456": {**result, "status": "complete"}}}
                batch.ingest(state, ["123456"], 5)
            with closing(sqlite3.connect(database)) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 6)
            payload = json.loads((root / "recovered_reviews" / "123456.json").read_text(encoding="utf-8"))
            self.assertEqual(len(payload["provenance"]), 1)
            self.assertEqual(len(payload["reviews"]), 1)

    def test_front_refresh_recovers_review_added_during_pagination(self):
        with tempfile.TemporaryDirectory(prefix="ar_front_refresh_") as temporary:
            root = Path(temporary)
            raw = root / "complexes"
            raw.mkdir()
            first = next_data(count=6)
            query = first["props"]["pageProps"]["dehydratedState"]["queries"][0]
            query["queryKey"][1]["pageSize"] = 3
            query["state"]["data"]["reviews"] = query["state"]["data"]["reviews"][:3]
            first_path = raw / "123456_p1.json"
            first_path.write_text(json.dumps(first), encoding="utf-8")
            second = next_data(count=6)
            query = second["props"]["pageProps"]["dehydratedState"]["queries"][0]
            query["queryKey"][1].update(page=1, pageSize=3)
            query["state"]["data"]["reviews"] = query["state"]["data"]["reviews"][2:5]
            (raw / "123456_p2.json").write_text(json.dumps(second), encoding="utf-8")
            refreshed = next_data(count=6)
            query = refreshed["props"]["pageProps"]["dehydratedState"]["queries"][0]
            query["queryKey"][1]["pageSize"] = 3
            query["state"]["data"]["reviews"] = [
                [{"id": "new-review", "strings": {"review_text_s": "New review"}}],
                *query["state"]["data"]["reviews"][:2],
            ]
            with patch.object(ar, "COMPLEX_DIR", raw), patch.object(config, "AR_RAW_DIR", root), \
                    patch.object(ar, "pause"), patch.object(ar, "load_next_data", return_value=refreshed):
                self.assertIsNone(batch.inspect_cache("123456"))
                result = batch.reconcile_front_pages(None, "123456", "/tx/austin/example_123456/")
                self.assertEqual(result["unique_reviews"], 6)
                self.assertEqual(result["text_review_count"], 6)
            self.assertEqual(len(list((root / "front_refresh_archive").rglob("*.json"))), 1)

    def test_post_filter_removes_only_completed_low_volume_ar(self):
        with tempfile.TemporaryDirectory(prefix="ar_batch_filter_") as temporary:
            root = Path(temporary)
            database = root / "test.db"
            raw = root / "complexes"
            raw.mkdir()
            for cid, count in (("123456", 4), ("654321", 5)):
                data = next_data(cid, count)
                queries = data["props"]["pageProps"]["dehydratedState"]["queries"]
                queries.extend([
                    {"queryKey": ["getComplexInfo"], "state": {"data": {"name": cid, "zip": "78705"}}},
                    {"queryKey": ["getComplexURL"], "state": {"data": {"url": f"/tx/austin/example_{cid}/"}}},
                ])
                (raw / f"{cid}_p1.json").write_text(json.dumps(data), encoding="utf-8")
            with closing(sqlite3.connect(database)) as conn:
                conn.executescript(schema.SCHEMA)
                conn.execute("INSERT INTO properties(place_id,name) VALUES ('g1','Google')")
                save_review(conn, {"source": "google_maps", "review_id": "g1-review",
                                   "place_id": "g1", "text": "Keep Google"})
                conn.commit()
            state = {"complexes": {
                "123456": {"status": "complete", "text_review_count": 4},
                "654321": {"status": "complete", "text_review_count": 5},
            }}
            with patch.object(config, "DB_PATH", database), patch.object(schema, "DB_PATH", database), \
                    patch.object(ar, "COMPLEX_DIR", raw), patch.object(ar, "ZIP_DIR", root / "zips"), \
                    patch.object(batch, "STATE_PATH", root / "state.json"):
                batch.ingest(state, ["123456", "654321"], 5)
            with closing(sqlite3.connect(database)) as conn:
                counts = dict(conn.execute("SELECT source,COUNT(*) FROM reviews GROUP BY source"))
                self.assertEqual(counts, {"google_maps": 1, "apartmentratings": 5})
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM reviews WHERE complex_id='123456'").fetchone()[0], 0)
            self.assertTrue((raw / "123456_p1.json").exists())
            self.assertFalse(state["complexes"]["123456"]["retained"])
            self.assertTrue(state["complexes"]["654321"]["retained"])
            self.assertTrue(Path(state["database_backup"]).exists())


if __name__ == "__main__":
    unittest.main()
