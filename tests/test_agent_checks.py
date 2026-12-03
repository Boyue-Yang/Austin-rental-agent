"""Rule checks of agent answers (src.agent.checks): real tool results, hand-written answers, no LLM calls.

    python -m unittest tests.test_agent_checks
"""
import json
import unittest

from src.agent.checks import check_answer
from src.agent.tools import call_tool


def types(issues: list[dict]) -> set[str]:
    return {i["type"] for i in issues}


class AnswerChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ev = [json.dumps(call_tool(name, args), ensure_ascii=False) for name, args in [
            ("research_property", {"property_id": "Medina Highlands"}),
            ("get_property", {"property_id": "Medina Highlands"}),
            ("get_nearby", {"property_id": "AMLI at Mueller", "category": "grocery"})]]
        cls.user = ["Tell me about Medina Highlands"]

    def check(self, answer: str, tools: int = 3, raw: str | None = None) -> list[dict]:
        return check_answer(answer, self.ev, self.user, tools, raw)

    def test_grounded_answer_passes(self):
        answer = ("Medina Highlands: Google rating 3.9 (174 ratings); 4.25 stars over the last 12 months vs 3.63 "
                  "earlier (rounded: 4.3). 1 bed $1,200-$1,911 plus $95 fees, so from $1,295 (2026-11-27 snapshot). "
                  "Walk 83 min. Noise: 28%. The nearest H-E-B is about 0.4 miles away. "
                  "\"Constant fire alarms caused by vapor\" ... \"I'm basically paying to get my sleep disturbed "
                  "a few times per month.\"")
        self.assertEqual(self.check(answer), [])

    def test_invented_numbers_quotes_and_names(self):
        answer = ("Medina Highlands has 180 ratings and costs $1,350; reviews from 2026-10-01 say "
                  "\"The staff here is amazing and always fixes everything within a day.\" Also consider Revolve. "
                  "H-E-B is 9.5 miles away.")
        found = self.check(answer)
        self.assertEqual(types(found), {"ungrounded_number", "quote_not_found", "ungrounded_property", "price_caveat"})
        detail = next(i["detail"] for i in found if i["type"] == "ungrounded_number")
        for bad in ("180", "$1,350", "2026-10-01", "9.5"):
            self.assertIn(bad, detail)

    def test_no_tool_facts_are_general_knowledge(self):
        found = check_answer("August highs are around 96-100°F.", [], ["weather?"], 0)
        self.assertEqual(types(found), {"general_knowledge"})
        self.assertEqual(check_answer("Hi! What is your budget?", [], ["hi"], 0), [])  # no facts: fine

    def test_area_names_are_not_properties(self):
        self.assertEqual(check_answer("West Campus and Hyde Park are near UT.", [], ["where to live?"], 0), [])

    def test_senior_community_must_be_flagged(self):
        ev = [json.dumps(call_tool("get_property", {"property_id": "The Villages at Ben White"}))]
        plain = check_answer("Consider The Villages at Ben White, rent from $818 (snapshot).", ev, [], 1)
        self.assertIn("senior_not_flagged", types(plain))
        flagged = check_answer("The Villages at Ben White is a 55+ senior community, not for students.", ev, [], 1)
        self.assertEqual(flagged, [])

    def test_format_rules(self):
        found = self.check("Medina Highlands 很安静,适合学生. noise_neg_rate is 28%; rent $1,200.", raw="P400 ...")
        self.assertEqual(types(found), {"not_english", "internal_name", "internal_id", "price_caveat"})


if __name__ == "__main__":
    unittest.main()
