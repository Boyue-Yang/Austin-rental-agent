"""Business rules of the agent tools, checked against the built database (skipped when it is absent)."""
import json
import unittest

from src import config
from src.agent.tools import TOOLS, FUNCTIONS, call_tool

HAS_DB = config.DB_PATH.exists()


@unittest.skipUnless(HAS_DB, "database not built")
class AgentToolsTest(unittest.TestCase):
    def test_schemas_match_functions(self):
        self.assertEqual({t["name"] for t in TOOLS}, set(FUNCTIONS))
        for t in TOOLS:
            self.assertFalse(t["parameters"]["additionalProperties"])

    def test_resolve_typos_and_partial_names(self):
        for query, expected in [("castillian", "The Castilian"), ("AMLI Mueller", "AMLI at Mueller"),
                                ("Stndard at austin", "The Standard at Austin"),
                                ("fivetwo highlands", "Fivetwo at Highland")]:
            r = call_tool("resolve_property", {"name": query})
            self.assertEqual(r["status"], "match", query)
            self.assertEqual(r["candidates"][0]["name"], expected)
        self.assertEqual(call_tool("resolve_property", {"name": "Dallas Tower"})["status"], "not_found")

    def test_abbreviation_needs_confirmation(self):
        for query in ("ECG", "ecg apartments"):
            r = call_tool("resolve_property", {"name": query})
            self.assertEqual(r["status"], "confirm", query)
            self.assertEqual(r["candidates"][0]["name"], "East Campus Graduate Apartments")
        self.assertIn("error", call_tool("get_property", {"property_id": "ECG"}))  # a guess is not used silently
        self.assertEqual(call_tool("resolve_property", {"name": "AMLI Mueller"})["status"], "match")

    def test_topic_accepts_readable_label(self):
        r = call_tool("get_review_evidence", {"property_id": "Medina Highlands",
                                              "topic": "In-unit appliances & internet"})
        self.assertNotIn("error", r)

    def test_search_never_returns_senior_or_closed(self):
        r = call_tool("search_properties", {"limit": 25, "sort_by": "rating"})
        names = [x["name"] for x in r["results"]]
        self.assertFalse(any("55+" in n or "Overture" in n for n in names))
        self.assertGreater(r["matched"], 600)

    def test_per_bed_exclusion_and_rent_ceiling(self):
        r = call_tool("search_properties", {"max_rent": 1200, "bedrooms": ["1b"], "per_bed": "exclude", "limit": 25})
        for x in r["results"]:
            self.assertNotIn("price per bed (student housing)", x.get("flags", []))
            low = int(x["rent"]["1 bed"].split("-")[0].lstrip("$").replace(",", ""))
            self.assertLessEqual(low, 1200)
        self.assertTrue(any("per bed" in a for a in r["assumptions"]))

    def test_commute_filter(self):
        r = call_tool("search_properties", {"commute_mode": "walk", "max_commute_min": 15, "limit": 25})
        self.assertTrue(r["results"])
        self.assertTrue(all(x["minutes_to_ut_tower"]["walk"] <= 15 for x in r["results"]))

    def test_get_property_flags_senior(self):
        pid = call_tool("resolve_property", {"name": "Overture Domain"})["candidates"][0]["id"]
        self.assertTrue(any("SENIOR" in f for f in call_tool("get_property", {"property_id": pid})["flags"]))

    def test_property_accepted_as_short_id_place_id_or_name(self):
        by_name = call_tool("get_property", {"property_id": "Medina Highlands"})
        self.assertEqual(by_name["name"], "Medina Highlands")
        self.assertEqual(call_tool("get_property", {"property_id": by_name["id"].lower()})["name"], "Medina Highlands")
        self.assertIn("error", call_tool("get_property", {"property_id": "P9999"}))

    def test_compare_properties_table(self):
        r = call_tool("compare_properties", {"property_ids": ["Revolve", "Fivetwo at Highland", "Medina Highlands"],
                                             "bedrooms": ["studio", "1b"]})
        self.assertIn("| Rent", r["table_markdown"])
        self.assertEqual(r["table_markdown"].splitlines()[0].count("|"), 5)
        self.assertTrue(any("similar" in d for d in r["key_differences"]))
        self.assertNotIn("_neg_rate", json.dumps(r))
        self.assertIn("error", call_tool("compare_properties", {"property_ids": ["Revolve"]}))

    def test_review_query_must_be_english(self):
        self.assertIn("error", call_tool("search_reviews", {"query": "噪音"}))

    def test_run_sql_is_read_only_and_restricted(self):
        self.assertIn("error", call_tool("run_sql", {"sql": "DELETE FROM property_summary"}))
        self.assertIn("error", call_tool("run_sql", {"sql": "SELECT * FROM reviews"}))
        self.assertIn("error", call_tool("run_sql", {"sql": "SELECT 1; DROP TABLE x"}))
        r = call_tool("run_sql", {"sql": "SELECT COUNT(*) FROM property_summary"})
        self.assertEqual(r["rows"][0][0], 710)

    def test_bad_arguments_come_back_as_errors(self):
        self.assertIn("error", call_tool("get_property", {"id": "x"}))
        self.assertIn("error", call_tool("no_such_tool", {}))

    def test_near_a_property_or_campus_point(self):
        r = call_tool("search_properties", {"near": "revolve apartment", "limit": 5})
        self.assertEqual(r["near"]["name"], "Revolve")
        dists = [x["distance_km"] for x in r["results"]]
        self.assertEqual(dists, sorted(dists))
        self.assertTrue(all(0 < d <= 2 for d in dists))
        self.assertNotIn("Revolve", [x["name"] for x in r["results"]])  # the place itself is left out
        r = call_tool("search_properties", {"near": "GDC", "max_distance_km": 1.0})
        self.assertEqual(r["near"]["source"], "UT campus point")
        self.assertTrue(r["results"] and all(x["distance_km"] <= 1.0 for x in r["results"]))
        self.assertEqual(call_tool("search_properties", {"near": "ECG"})["locate"]["status"], "confirm")

    def test_match_returns_only_the_match(self):
        r = call_tool("resolve_property", {"name": "revolve apartment"})  # similar names misled the model before
        self.assertEqual([c["name"] for c in r["candidates"]], ["Revolve"])

    def test_misspelled_name_states_interpretation(self):
        r = call_tool("resolve_property", {"name": "Castillian"})
        self.assertEqual(r["status"], "match")
        self.assertEqual(r["interpreted_as"]["property"], "The Castilian")
        for spelled_right in ("castilian", "Fivetwo"):  # same words, or a partial name: nothing to state
            self.assertNotIn("interpreted_as", call_tool("resolve_property", {"name": spelled_right}))
        r = call_tool("get_property", {"property_id": "Castillian"})  # a name passed straight to a tool
        self.assertEqual(r["interpreted_as"][0]["property"], "The Castilian")
        self.assertNotIn("interpreted_as", call_tool("get_property", {"property_id": "The Castilian"}))


if __name__ == "__main__":
    unittest.main()
