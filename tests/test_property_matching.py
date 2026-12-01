import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from src.analysis.match_properties import (
    build_drafts, build_ar_inventory, normalize_address, normalize_name, website_key, run,
)


def google(identifier="google1", **values):
    return {
        "place_id": identifier, "name": "Example Apartments",
        "address": "123 West 24th Street, Austin, TX 78705",
        "postal_code": "78705", "lat": 30.29, "lng": -97.74, **values,
    }


def ar(identifier="9199332346275198212", **values):
    return {
        "complex_id": identifier, "name": "Example",
        "address": "123 W 24th St.", "postal_code": "78705",
        "lat": 30.29, "lng": -97.74, "url": f"https://example.test/{identifier}/",
        **values,
    }


class MatchingTests(unittest.TestCase):
    def test_normalizes_common_variants(self):
        self.assertEqual(normalize_name("The Example Apartment Homes"), "example")
        self.assertEqual(
            normalize_address("123 West 24th Street, Austin, TX 78705"),
            normalize_address("123 W 24th St. #204"),
        )
        self.assertEqual(
            normalize_address("1109 N Interstate Hwy 35"),
            normalize_address("1109 N IH-35"),
        )
        self.assertEqual(normalize_address("601 W Saint Johns Avenue"), normalize_address("601 W St Johns Ave"))
        self.assertEqual(normalize_address("10801 N Mopac Expy Bldg 4"), normalize_address("10801 North Mopac Expressway"))
        self.assertEqual(normalize_address("11915 Stonehollow Dr. Austin, Tx."), normalize_address("11915 Stonehollow Dr"))
        self.assertEqual(normalize_address("2906 E MLK Blvd"), normalize_address("2906 East Martin Luther King Jr Blvd"))

    def test_exact_match_retains_original_identifiers(self):
        rows, details = build_drafts([google()], [ar()], {"78705"})
        self.assertEqual(rows[0]["status"], "strong_candidate")
        self.assertEqual(rows[0]["place_id"], "google1")
        self.assertEqual(rows[0]["candidate_complex_id"], "9199332346275198212")
        self.assertTrue(details[0]["address_match"])

    def test_encoded_tracking_links_preserve_property_identity(self):
        self.assertEqual(website_key("https://www.example.com/%3Futm_source%3Dgoogle"),
                         website_key("http://example.com?rcstdid=tracking"))
        self.assertEqual(website_key("https://example.com/ils/112/switch_cls[id]/123"),
                         website_key("https://example.com/"))
        self.assertNotEqual(website_key("https://corporate.test/properties/one"),
                            website_key("https://corporate.test/properties/two"))
        self.assertEqual(website_key("https://www.greystar.com/"), "")

    def test_address_prefixes_do_not_hide_a_valid_street_address(self):
        for address in ("appointment 138, 123 W 24th St, Austin, TX 78705",
                        "Example Apartments, 123 W 24th St, Austin, TX 78705"):
            rows, _ = build_drafts([google(address=address)], [ar()], {"78705"})
            self.assertEqual(rows[0]["status"], "strong_candidate")

    def test_same_unique_official_site_can_support_a_renamed_property(self):
        rows, _ = build_drafts(
            [google(name="New Brand", website="https://example.test/%3Futm_source%3Dgmb")],
            [ar(name="Old Brand", website="http://www.example.test/")], {"78705"},
        )
        self.assertTrue(rows[0]["website_match"])
        self.assertEqual(rows[0]["status"], "strong_candidate")

    def test_a_shared_marketing_site_does_not_establish_identity(self):
        rows, _ = build_drafts(
            [google(name="New Brand", website="https://example.test/"),
             google("g2", name="Other Complex", address="999 Other Rd", website="https://example.test/")],
            [ar(name="Old Brand", website="https://example.test/")], {"78705"},
        )
        self.assertFalse(rows[0]["website_match"])
        self.assertEqual(rows[0]["status"], "needs_review")

    def test_unique_site_and_address_outrank_a_nearby_name_only_guess(self):
        rows, _ = build_drafts(
            [google(name="New Brand", website="https://example.test/")],
            [ar("correct", name="Old Brand", website="https://example.test/"),
             ar("neighbor", name="New Brand", address="999 Other Rd")], {"78705"},
        )
        self.assertEqual(rows[0]["candidate_complex_id"], "correct")
        self.assertGreater(rows[0]["score_gap"], 0)

    def test_a_property_subtitle_is_not_a_rename_but_a_number_alone_is_weak(self):
        rows, _ = build_drafts([google(name="High Oaks")],
                               [ar(name="High Oaks Apartments One & Two")], {"78705"})
        self.assertEqual(rows[0]["status"], "strong_candidate")
        rows, _ = build_drafts([google(name="305 Flats")], [ar(name="305 Apartments")], {"78705"})
        self.assertEqual(rows[0]["status"], "needs_review")

    def test_traced_alias_evidence_resolves_a_rename_but_not_duplicate_google_ids(self):
        sources = {("google1", "9199332346275198212"): {
            "source_urls": ["https://official.test/rename"], "note": "Official rename evidence",
        }}
        rows, _ = build_drafts([google(name="New Brand")], [ar(name="Old Brand")], {"78705"}, sources)
        self.assertTrue(rows[0]["alias_supported"])
        self.assertEqual(rows[0]["status"], "strong_candidate")
        rows, _ = build_drafts([google(name="New Brand"), google("g2", name="Old Brand")],
                               [ar(name="Old Brand")], {"78705"}, sources)
        self.assertTrue(all(row["status"] == "needs_review" for row in rows))
        self.assertTrue(all("competing_google_records" in row["flags"] for row in rows))

    def test_nearest_neighbor_alone_is_not_a_match(self):
        rows, _ = build_drafts(
            [google(name="Example")],
            [ar(name="Something Unrelated", address="999 Other Rd")], {"78705"},
        )
        self.assertEqual(rows[0]["status"], "no_reliable_candidate")
        self.assertIsNone(rows[0]["candidate_complex_id"])

    def test_weak_nearby_guess_cannot_hide_an_exact_address_rename(self):
        rows, details = build_drafts(
            [google(name="abcdefgh")],
            [ar("actual", name="zzzzzz"), ar("weak", name="abcdxx", address="123 Other Road")],
            {"78705"},
        )
        self.assertEqual(rows[0]["candidate_complex_id"], "actual")
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertEqual(rows[0]["candidate_count"], 1)
        self.assertIsNone(rows[0]["score_gap"])
        self.assertEqual(details[0]["complex_id"], "actual")

    def test_different_names_at_same_address_require_review(self):
        rows, _ = build_drafts([google(name="New Brand")], [ar(name="Old Brand")], {"78705"})
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIn("9199332346275198212", rows[0]["candidate_complex_id"])
        self.assertIn("name_difference", rows[0]["flags"])

    def test_postal_difference_does_not_drop_candidate(self):
        rows, _ = build_drafts([google(postal_code="78753")], [ar()], {"78705"})
        self.assertFalse(rows[0]["in_ar_zip_coverage"])
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIsNotNone(rows[0]["candidate_complex_id"])
        self.assertIn("postal_mismatch", rows[0]["flags"])

    def test_duplicate_ar_profiles_are_not_forced_one_to_one(self):
        rows, details = build_drafts([google()], [ar("78705"), ar("9199332346275198212")], {"78705"})
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIn("shared_ar_address", rows[0]["flags"])
        self.assertEqual({row["complex_id"] for row in details}, {"78705", "9199332346275198212"})

    def test_ar_inventory_retains_a_legacy_profile_that_is_not_googles_first_choice(self):
        properties = [ar("current", text_review_count=10),
                      ar("legacy", name="Old Brand", text_review_count=12)]
        summaries, details = build_drafts([google()], properties, {"78705"})
        inventory = build_ar_inventory(properties, summaries, details)
        legacy = next(row for row in inventory if row["complex_id"] == "legacy")
        self.assertEqual(legacy["status"], "needs_review")
        self.assertEqual(legacy["google_place_ids"], ["google1"])
        self.assertEqual(legacy["google_candidate_roles"], ["alternative"])

    def test_duplicate_google_profiles_are_flagged(self):
        rows, _ = build_drafts([google("g1"), google("g2")], [ar()], {"78705"})
        self.assertEqual({row["status"] for row in rows}, {"needs_review"})
        self.assertTrue(all("competing_google_records" in row["flags"] for row in rows))

    def test_weak_neighbor_does_not_block_strong_match(self):
        rows, _ = build_drafts(
            [google("strong"), google("weak", name="Example North", address="999 Other Road")],
            [ar()], {"78705"},
        )
        strong = next(row for row in rows if row["place_id"] == "strong")
        weak = next(row for row in rows if row["place_id"] == "weak")
        self.assertEqual(strong["status"], "strong_candidate")
        self.assertNotIn("competing_google_records", strong["flags"])
        self.assertEqual(weak["status"], "needs_review")
        self.assertIn("weaker_candidate_than_other_google_record", weak["flags"])

    def test_coordinate_disagreement_is_not_automatic_rejection(self):
        rows, _ = build_drafts([google()], [ar(lat=30.293)], {"78705"})
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIn("coordinate_disagreement", rows[0]["flags"])

    def test_missing_coordinates_are_not_strong_evidence(self):
        rows, _ = build_drafts([google(lat=None, lng=None)], [ar()], {"78705"})
        self.assertEqual(rows[0]["status"], "needs_review")

    def test_conflicting_street_type_is_not_normalized_away(self):
        rows, _ = build_drafts(
            [google(address="123 Victory Drive")],
            [ar(address="123 Victory Place")], {"78705"},
        )
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIn("street_type_conflict", rows[0]["flags"])

    def test_business_profile_needs_review_even_with_exact_name(self):
        rows, _ = build_drafts(
            [google(name="Example Apartment Locators")],
            [ar(name="Example Apartment Locators")], {"78705"},
        )
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertIn("possible_business_or_leasing_office", rows[0]["flags"])

    def test_google_without_any_candidate_is_preserved(self):
        rows, details = build_drafts([google()], [], {"78705"})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "no_reliable_candidate")
        self.assertIsNone(rows[0]["candidate_complex_id"])
        self.assertFalse(details)

    def test_rejects_lossy_numeric_ids_and_invalid_coordinates(self):
        with self.assertRaises(ValueError):
            build_drafts([google()], [ar(identifier=9199332346275198212)], {"78705"})
        with self.assertRaises(ValueError):
            build_drafts([google(lat=float("nan"))], [ar()], {"78705"})

    def test_run_exports_drafts_without_changing_database(self):
        with tempfile.TemporaryDirectory(prefix="matching_test_") as temporary:
            root = Path(temporary)
            database = root / "test.db"
            conn = sqlite3.connect(database)
            try:
                conn.executescript("""
                    CREATE TABLE properties(place_id TEXT PRIMARY KEY, name TEXT, address TEXT,
                                            postal_code TEXT, lat REAL, lng REAL);
                    CREATE TABLE ar_properties(complex_id TEXT PRIMARY KEY, name TEXT, address TEXT,
                                               postal_code TEXT, lat REAL, lng REAL, place_id TEXT);
                    CREATE TABLE reviews(source TEXT, review_id TEXT, complex_id TEXT, text TEXT);
                """)
                conn.execute("INSERT INTO properties VALUES (?,?,?,?,?,?)",
                             ("g1", "Example", "123 Main St", "78705", 30.29, -97.74))
                conn.execute("INSERT INTO ar_properties VALUES (?,?,?,?,?,?,?)",
                             ("9199332346275198212", "Example", "123 Main Street", "78705", 30.29, -97.74, None))
                conn.executemany("INSERT INTO reviews VALUES ('apartmentratings',?,?,?)",
                                 [(str(i), "9199332346275198212", "Text review") for i in range(5)])
                conn.execute("INSERT INTO ar_properties VALUES (?,?,?,?,?,?,?)",
                             ("low", "Example", "123 Main Street", "78705", 30.29, -97.74, None))
                conn.executemany("INSERT INTO reviews VALUES ('apartmentratings',?,?,?)",
                                 [(f"low{i}", "low", "Text review") for i in range(4)])
                conn.execute("INSERT INTO reviews VALUES ('apartmentratings','blank','low','  ')")
                conn.execute("INSERT INTO reviews VALUES ('google_maps','g-review','low','Google text')")
                conn.commit()
            finally:
                conn.close()
            before = database.read_bytes()
            report = run(database, root / "draft")
            self.assertEqual(database.read_bytes(), before)
            self.assertEqual(report["approved_links_written"], 0)
            self.assertEqual(report["ar_properties"], 1)
            self.assertEqual(report["ar_excluded_below_minimum"], 1)
            rows = [json.loads(line) for line in (root / "draft/property_match_draft.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(rows[0]["candidate_complex_id"], "9199332346275198212")
            self.assertEqual(rows[0]["ar_text_review_count"], 5)
            self.assertTrue((root / "draft/property_match_draft.csv").exists())
            self.assertTrue((root / "draft/property_match_review.csv").exists())
            self.assertTrue((root / "draft/property_match_review_candidates.csv").exists())
            inventory = [json.loads(line) for line in (root / "draft/ar_match_inventory.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(inventory), 1)
            self.assertEqual(inventory[0]["ar_text_review_count"], 5)


if __name__ == "__main__":
    unittest.main()
