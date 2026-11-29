"""Offline tests for the batch mode of llm_label (the Anthropic client is mocked; no API calls).

    python -m unittest tests.test_llm_batch
"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pandas as pd

from src.labeling import llm_batch as B
from src.labeling import llm_label as L
from src.labeling.schema import TOPICS


def label_json(review_type="lived_experience", **topics):
    return json.dumps({"review_type": review_type, "topics": {t: topics.get(t, "none") for t in TOPICS}})


class FakeMessage:
    def __init__(self, text, stop_reason="end_turn", usage=None):
        self.stop_reason = stop_reason
        self.content = [SimpleNamespace(type="text", text=text)]
        self._usage = usage or {"input_tokens": 200, "cache_creation_input_tokens": 0,
                                "cache_read_input_tokens": 8000, "output_tokens": 150}
        self.usage = SimpleNamespace(to_dict=lambda: dict(self._usage))

    def to_dict(self):
        return {"content": [{"type": "text", "text": self.content[0].text}]}


def succeeded(cid, text, **kw):
    return SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="succeeded", message=FakeMessage(text, **kw)))


def errored(cid):
    return SimpleNamespace(custom_id=cid, result=SimpleNamespace(
        type="errored", error=SimpleNamespace(error=SimpleNamespace(type="api_error"))))


def batch_obj(bid, status="ended"):
    counts = SimpleNamespace(processing=0, succeeded=0, errored=0, expired=0, canceled=0)
    return SimpleNamespace(id=bid, processing_status=status, request_counts=counts)


class BatchModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(L, "LLM_RAW_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.client = mock.MagicMock()
        self.labeler = L.Labeler("claude-haiku-5-5", "low", max_cost=1.0, client=self.client)
        long_id = "Ci9DQUlRQUNvZENoZERTVWhOTUc5blMwVkpRMEZuU1VNM2RYQXlNMlpCRUFF" + "x" * 8  # > 64 chars
        self.df = pd.DataFrame({"review_id": ["short_id_1", long_id, "short_id_3"], "rating": [5, 1, 3],
                                "property_name": ["A", "B", "C"], "text": ["Great pool", "Roaches", "Ok"]})

    def test_custom_id_is_short_and_stable(self):
        cid = B.custom_id(self.df.review_id[1])
        self.assertLessEqual(len(cid), 64)
        self.assertRegex(cid, r"^[A-Za-z0-9_-]+$")
        self.assertEqual(cid, B.custom_id(self.df.review_id[1]))

    def test_submit_refuses_above_max_cost(self):
        with self.assertRaises(SystemExit):
            B.submit(self.df, self.labeler, max_cost=0.000001)
        self.client.messages.batches.create.assert_not_called()

    def test_submit_builds_requests_like_normal_mode(self):
        self.client.messages.batches.create.return_value = batch_obj("msgbatch_1", "in_progress")
        (self.labeler.cache_dir / "short_id_3.json").write_text("{}")  # already cached: not resubmitted
        ids = B.submit(self.df, self.labeler, max_cost=1.0)
        self.assertEqual(ids, ["msgbatch_1"])
        reqs = self.client.messages.batches.create.call_args.kwargs["requests"]
        self.assertEqual(len(reqs), 2)
        p = reqs[0]["params"]
        normal = self.labeler.params(p["messages"])
        self.assertEqual({k: v for k, v in p.items() if k != "system"}, {k: v for k, v in normal.items() if k != "system"})
        self.assertEqual(p["system"][0]["text"], self.labeler.system)
        self.assertEqual(p["system"][0]["cache_control"], {"type": "ephemeral", "ttl": "1h"})
        state = json.loads((self.labeler.cache_dir / "batches.json").read_text())
        self.assertEqual(set(state["batches"][0]["review_ids"].values()), {"short_id_1", self.df.review_id[1]})
        # a second submit before collecting is refused
        with self.assertRaises(SystemExit):
            B.submit(self.df, self.labeler, max_cost=1.0)

    def test_collect_caches_valid_and_reports_failed(self):
        self.client.messages.batches.create.return_value = batch_obj("msgbatch_1", "in_progress")
        B.submit(self.df, self.labeler, max_cost=1.0)
        cids = [B.custom_id(r) for r in self.df.review_id]
        # still processing -> None, nothing cached
        self.client.messages.batches.retrieve.return_value = batch_obj("msgbatch_1", "in_progress")
        self.assertIsNone(B.collect(self.labeler))
        self.client.messages.batches.retrieve.return_value = batch_obj("msgbatch_1", "ended")
        self.client.messages.batches.results.return_value = [
            succeeded(cids[0], label_json(amenities="pos")),
            succeeded(cids[1], label_json("generic", pests_mold="neg")),  # breaks a type constraint
            errored(cids[2]),
        ]
        failed = B.collect(self.labeler)
        self.assertEqual(set(failed), {self.df.review_id[1], "short_id_3"})
        rec = json.loads((self.labeler.cache_dir / "short_id_1.json").read_text())
        self.assertEqual(rec["label"]["topics"]["amenities"], "pos")
        self.assertTrue(rec["via"].startswith("batch:"))
        self.assertFalse((self.labeler.cache_dir / f"{self.df.review_id[1]}.json").exists())
        # 200 * 0.10 + 8000 * 0.01 + 150 * 0.50 = 175 micro-USD, half price in a batch
        self.assertAlmostEqual(rec["cost_usd"], 175e-6 * 0.5, places=6)  # record() rounds to 6 decimals
        state = json.loads((self.labeler.cache_dir / "batches.json").read_text())
        self.assertTrue(state["batches"][0]["collected"])
        self.assertEqual(B.collect(self.labeler), [])  # nothing left

    def test_call_cost_ttl_breakdown_and_batch(self):
        usage = {"input_tokens": 100, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 0,
                 "output_tokens": 10, "cache_creation": {"ephemeral_1h_input_tokens": 1000, "ephemeral_5m_input_tokens": 0}}
        full = (100 * 2.0 + 1000 * 2.0 * 2 + 10 * 10.0) / 1e6
        self.assertAlmostEqual(L.call_cost("claude-sonnet-5-5", usage), full)
        self.assertAlmostEqual(L.call_cost("claude-sonnet-5-5", usage, batch=True), full / 2)


if __name__ == "__main__":
    unittest.main()
