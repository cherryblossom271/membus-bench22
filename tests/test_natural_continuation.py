import unittest

from membus.config import Config
from membus.policy import continuation_request
from membus.system import MembusSystem


class ContinuationTests(unittest.TestCase):
    request = "心烦，咱把纸船的故事接着编吧"
    premise = "纸船的故事里，船长把蓝色印章藏进信封。"

    def setUp(self):
        self.system = MembusSystem(None, Config(embed_mode="local", temporal_state_v2=True))
        self.add(self.premise)
        self.add("我在河边真的见过纸船。")
        for _ in range(8):
            self.add("刚买了两本杂志。")
        self.system.begin_tail()

    def add(self, user, assistant="嗯"):
        n = len(self.system.turns) + 1
        self.system.ingest({"turn": n, "time": f"2026-09-10T09:{n:02}:00+08:00",
                            "user": user, "assistant": assistant})

    def retrieve(self, question=None):
        return self.system.retrieve(question or self.request, "2026-09-13T12:00:00+08:00",
                                    len(self.system.turns))

    def test_distressed_but_requests_specific_story(self):
        result = self.retrieve()
        self.assertEqual(result.meta["gate"], "continuation")
        self.assertEqual(result.meta["retrieved_turns"], [1])
        self.assertIn("蓝色印章", result.prompt)
        self.assertNotIn("在河边真的见过", result.prompt)

    def test_distress_alone_and_generic_request_stay_quiet(self):
        for question in ("心烦，陪我待会儿", "心烦，接着讲上次的故事吧", "心烦，我把纸船的故事重写了一遍"):
            with self.subTest(question=question):
                self.assertNotIn("蓝色印章", self.retrieve(question).prompt)

    def test_visible_tail_stop_applies_then_rewinds(self):
        mark = self.system.mark()
        self.add("纸船的故事不要再讲了。")
        self.assertNotIn("蓝色印章", self.retrieve().prompt)
        self.system.rewind(mark)
        self.system.begin_tail()
        self.assertIn("蓝色印章", self.retrieve().prompt)

    def test_tail_duplicate_does_not_add_an_old_pick(self):
        self.add(self.premise)
        result = self.retrieve()
        self.assertEqual(result.meta["retrieved_turns"], [])
        self.assertEqual(result.prompt.count("蓝色印章"), 1)

    def test_request_variants(self):
        self.assertEqual(continuation_request("帮我继续写春山的剧本吧"), ("春山", "剧本"))
        self.assertEqual(continuation_request("请续写《春山入梦》"), ("《春山入梦》", None))
        for question in ("她继续写春山的剧本。", "我们以后不要再讲春山的故事了", "接着讲之前的故事"):
            self.assertIsNone(continuation_request(question))
