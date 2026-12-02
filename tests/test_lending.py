import unittest
from decimal import Decimal

from membus.config import Config
from membus.lending import amount_value, principal_evidence, principal_query
from membus.system import MembusSystem


def turn(n, user, assistant="知道了"):
    return dict(turn=n, time=f"2031-02-{n:02d}T09:00:00+08:00", user=user, assistant=assistant)


class LentPrincipalTests(unittest.TestCase):
    def test_people_directions_repayment_and_future(self):
        turns = [turn(1, "昨日闲聊。", "我借给叶舟999元。"),
                 turn(2, "昨天我借给林桥一百二十元。"),
                 turn(3, "顾夏找我借了六十元，傍晚我转了。"),
                 turn(4, "上次我借给林桥一百二十元。"),
                 turn(5, "顾夏已还我30元。"), turn(6, "我向石琪借了800元。"),
                 turn(7, "如果她开口，我借给叶舟30元也行。"),
                 turn(8, "我借给叶舟一本书，她明天还我。")]
        block, sources = principal_evidence(turns)
        self.assertEqual(sources, [2, 3])
        self.assertIn("记录日期 2031-02-02 · 借给林桥 120元", block)
        self.assertIn("以上2笔已确认的出借本金小计 180 元", block)
        self.assertIn(turns[1]["user"], block)

    def test_same_amount_multiple_or_ambiguous(self):
        a = turn(1, "我借给Kira 80元。".replace(" ", ""))
        b = turn(2, "我又借给Kira80元。")
        self.assertEqual(principal_evidence([a, b])[1], [1, 2])
        self.assertEqual(principal_evidence([a, turn(2, "我借给Kira80元。")])[1], [])
        self.assertEqual(principal_evidence([a, turn(2, "我借给Kira80元周转。")])[1], [])

    def test_corrections_foreign_money_and_items(self):
        a = turn(1, "我借给阿哲100元。")
        b = turn(2, "我借给冬青50元。")
        for bad in ("我借给冬青一块橡皮。", "我借给冬青一万元。", "我借给冬青7美元。", "我借给冬青一张车票。",
                    "我借给冬青1,200元周转。", "我借给冬青1.234元。", "明天，冬青找我借了三十元。"):
            self.assertFalse(principal_evidence([a, turn(2, bad)])[1], bad)
        self.assertFalse(principal_evidence([a, b, turn(3, "冬青那笔记错了，是四十。")])[1])

    def test_query_scope(self):
        for sample in ("借出去的钱哪一笔最小？", "我借给别人的钱一共多少？"):
            self.assertTrue(principal_query(sample), sample)
        for sample in ("我一共欠别人多少钱？", "借出去的钱一共还剩多少？", "上个月借出去的钱合计多少？",
                       "借出去的书一共几本？", "借给王森的几笔钱里哪笔最小？", "今天借出去的合计多少？",
                       "借出去和我欠别人的分别有几笔？"):
            self.assertFalse(principal_query(sample), sample)

    def test_reported_speech_and_undisbursed_request(self):
        a = turn(1, "我借给杏云70元。")
        for text in ("林墨说：我借给冬青50元。", "陶引问我借30元，还没转。", "明天我借给尔青90元。"):
            self.assertFalse(principal_evidence([a, turn(2, text)])[1], text)

    def test_colloquial_chinese_amounts(self):
        for raw, expected in [("一百二", 120), ("一百零二", 102), ("两千三", 2300), ("十", 10), ("20.50", "20.50")]:
            self.assertEqual(amount_value(raw), Decimal(expected))

    def test_source_visibility_and_natural_tail(self):
        cfg = Config(lending_summary=True, embed_mode="local")
        s = MembusSystem(None, cfg)
        q = "借出去的钱一共多少？"
        s.ingest(turn(1, "我借给辛乐20元。"))
        self.assertNotIn("出借本金小计", s.retrieve(q, turn(1, "")["time"], 1).prompt)
        mark = s.mark()
        s.ingest(turn(2, "我借给路安80元。"))
        r = s.retrieve(q, turn(2, "")["time"], 2)
        self.assertEqual(r.meta["lending_turns"], [1, 2])
        self.assertIn("出借本金小计 100 元", r.prompt)
        self.assertTrue(set(r.meta["lending_turns"]) <= set(r.used_turns))
        s.begin_tail()
        self.assertNotIn("出借本金小计", s.retrieve(q, turn(2, "")["time"], 2).prompt)
        s.rewind(mark)
        self.assertNotIn("出借本金小计", s.retrieve(q, turn(1, "")["time"], 1).prompt)
