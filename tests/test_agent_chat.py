"""Agent loop without any LLM call: search-filter fixes, the DeepSeek message format, fallback between LLMs.

    python -m unittest tests.test_agent_chat
"""
import os
import unittest

import openai

from src.agent import chat
from src.agent.tools import call_tool, drop_unrequested_filters


class SearchFilters(unittest.TestCase):
    def test_unrequested_filters_are_dropped(self):
        # what gpt-5-nano sent for "Quiet 1BR near GDC"
        args = {"bedrooms": ["1b"], "per_bed": "exclude", "commute_mode": "walk", "max_commute_min": 20,
                "destination": "gdc", "amenities": ["in_unit_washer_dryer", "gym", "furnished"],
                "avoid_topics": ["noise", "safety_security"], "min_google_rating": 3.5, "min_year_built": 2015,
                "postal_codes": ["78705"]}
        kept, dropped = drop_unrequested_filters(args, "Quiet 1BR near GDC")
        self.assertEqual(kept["avoid_topics"], ["noise"])
        self.assertEqual(kept["amenities"], [])
        self.assertEqual(kept["max_commute_min"], 20)
        for key in ("min_google_rating", "min_year_built", "postal_codes"):
            self.assertNotIn(key, kept)
        self.assertEqual(len(dropped), 5)
        kept, dropped = drop_unrequested_filters(args, "安静的一室,要有洗烘和健身房,带家具,评分高一点,新楼,West Campus")
        self.assertEqual(dropped, ["avoid_topics: safety_security"])
        r = call_tool("search_properties", args, user_text="Quiet 1BR near GDC")
        self.assertGreater(r["matched"], 0)
        self.assertEqual(len(r["ignored_filters"]["dropped"]), 5)

    def test_bad_or_inconsistent_arguments_are_errors(self):
        for args in ({"bedrooms": ["2b_plus"]}, {"max_commute_min": 20}, {"max_distance_km": 2},
                     {"sort_by": "distance"}, {"postal_codes": ["West Campus"]},
                     {"max_rent": 1200, "max_rent_per_person": 1200, "bedrooms": ["2b"]},
                     {"max_rent_per_person": 1200}):
            self.assertIn("error", call_tool("search_properties", args), args)
        r = call_tool("search_properties", {"max_rent": 0, "min_google_rating": 0, "amenities": [], "limit": 2})
        self.assertNotIn("error", r)  # 0 and [] mean "not given"
        self.assertEqual(r["filters"], [])

    def test_shared_unit_budget_per_person(self):
        r = call_tool("search_properties", {"max_rent_per_person": 1200, "bedrooms": ["2b"], "limit": 25})
        self.assertGreater(r["matched"], 0)
        for x in r["results"]:
            per_bed = "student housing: prices are per bed, not per unit" in x.get("flags", [])
            low = float(x["rent_per_person"]["2 beds"].split("-")[0].strip("$").replace(",", ""))
            self.assertLessEqual(low, 1200.5)
            if not per_bed:  # whole units: rent split by two
                whole = float(x["rent"]["2 beds"].split("-")[0].strip("$").replace(",", ""))
                self.assertAlmostEqual(low, whole / 2, delta=1)

    def test_zero_results_show_the_funnel(self):
        r = call_tool("search_properties", {"near": "Revolve", "max_distance_km": 0.3, "bedrooms": ["studio"],
                                            "max_rent": 900})
        self.assertEqual(r["matched"], 0)
        funnel = r["zero_results"]["properties_left_after_each_filter"]
        self.assertEqual(funnel[-1], ["max_rent 900", 0])
        self.assertGreater(funnel[0][1], 0)


class FakeBackend:
    def __init__(self, name, model, steps=None, error=None):
        self.name, self.model, self.steps, self.error, self.seen = name, model, list(steps or []), error, []

    def step(self, history, allow_tools):
        self.seen.append([dict(e) for e in history])
        if self.error:
            raise self.error
        return self.steps.pop(0)


def api_error(cls, status: int) -> Exception:
    """An openai API error without building an HTTP response (the SDK's HTTP library differs between versions)."""
    e = cls.__new__(cls)
    Exception.__init__(e, f"HTTP {status}")
    e.status_code, e.message = status, f"HTTP {status}"
    return e


def rate_limit() -> openai.RateLimitError:
    return api_error(openai.RateLimitError, 429)


class Backends(unittest.TestCase):
    def test_deepseek_message_format(self):
        history = [{"role": "user", "content": "Is Revolve quiet?"},
                   {"role": "reasoning", "item": {"type": "reasoning", "encrypted_content": "x"}},
                   {"role": "tool_call", "id": "c1", "name": "resolve_property", "arguments": "{}"},
                   {"role": "tool_call", "id": "c2", "name": "get_property", "arguments": "{}"},
                   {"role": "tool_result", "id": "c1", "content": "{}"},
                   {"role": "tool_result", "id": "c2", "content": "{}"},
                   {"role": "developer", "content": "note"},
                   {"role": "assistant", "content": "Yes."}]
        msgs = chat.DeepSeekBackend._messages(history)
        self.assertEqual([m["role"] for m in msgs][:-1], ["system", "user", "assistant", "tool", "tool", "system",
                                                     "assistant"])
        self.assertEqual([c["id"] for c in msgs[2]["tool_calls"]], ["c1", "c2"])  # one step = one message
        self.assertTrue(all("closed" not in m for m in msgs))
        items = chat.OpenAIBackend._input(history)
        self.assertEqual([i.get("type", i.get("role")) for i in items],
                         ["user", "reasoning", "function_call", "function_call", "function_call_output",
                          "function_call_output", "developer", "assistant"])

    def test_fallback_keeps_the_conversation(self):
        os.environ.setdefault("OPENAI_API_KEY", "test")
        agent = chat.Agent()
        answer = chat.Step([{"role": "assistant", "content": "Hello from the backup."}], [],
                           "Hello from the backup.", (100, 0, 10))
        first = FakeBackend("openai", "gpt-5-nano", error=rate_limit())
        backup = FakeBackend("deepseek", "deepseek-v4-pro", steps=[answer])
        agent.backends, agent.active = [first, backup], 0
        events = []
        turn = agent.ask_turn("Hi", on_event=events.append)
        self.assertEqual(turn["answer"], "Hello from the backup.")
        self.assertEqual(turn["model"], "deepseek-v4-pro")
        self.assertEqual(events[0]["type"], "fallback")
        self.assertEqual(backup.seen[0][-1], {"role": "user", "content": "Hi"})  # the backup saw the question
        self.assertEqual(agent.model, "deepseek-v4-pro")  # and the conversation stays there

    def test_chinese_answer_is_rewritten_in_english(self):
        os.environ.setdefault("OPENAI_API_KEY", "test")
        agent = chat.Agent()
        zh = chat.Step([{"role": "assistant", "content": "这里很安静,适合学生。"}], [], "这里很安静,适合学生。", (100, 0, 10))
        en = chat.Step([{"role": "assistant", "content": "It is quiet and suits students."}], [],
                       "It is quiet and suits students.", (120, 0, 10))
        fake = FakeBackend("deepseek", "deepseek-v4-pro", steps=[zh, en])
        agent.backends = [fake]
        turn = agent.ask_turn("这里安静吗?")
        self.assertEqual(turn["answer"], "It is quiet and suits students.")
        self.assertEqual(fake.seen[1][-1]["content"], chat.REWRITE_IN_ENGLISH)  # asked to rewrite its answer
        self.assertEqual([e["role"] for e in agent.history], ["user", "assistant"])  # only the English answer kept
        self.assertEqual(turn["tokens"]["input"], 220)

    def test_other_errors_are_not_hidden(self):
        os.environ.setdefault("OPENAI_API_KEY", "test")
        agent = chat.Agent()
        bad = api_error(openai.BadRequestError, 400)
        agent.backends = [FakeBackend("openai", "gpt-5-nano", error=bad),
                          FakeBackend("deepseek", "deepseek-v4-pro")]
        with self.assertRaises(openai.BadRequestError):
            agent.ask_turn("Hi")
        self.assertEqual(agent.history, [])  # a failed turn leaves no trace


if __name__ == "__main__":
    unittest.main()
