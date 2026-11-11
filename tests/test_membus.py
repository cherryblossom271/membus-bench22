# -*- coding: utf-8 -*-
"""Unit tests for the membus-bench22 engine (no network, no keys).

    python -m unittest discover -s tests -v
"""
import datetime as dt
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from membus import calendar_cn as cal          # noqa: E402
from membus import zh                          # noqa: E402
from membus.config import Config               # noqa: E402
from membus.system import MembusSystem         # noqa: E402
from membus.temporal import date_refs          # noqa: E402

TZ = dt.timezone(dt.timedelta(hours=8))


def turn(n, when, user, assistant="嗯"):
    return {"turn": n, "time": when, "user": user, "assistant": assistant}


class CalendarTests(unittest.TestCase):
    def test_lunar_new_year_roundtrip(self):
        for year, (m, d) in cal.LUNAR_NEW_YEAR.items():
            self.assertEqual(cal.lunar_to_solar(year, 1, 1), dt.date(year, m, d))

    def test_lunar_anniversary_known_dates(self):
        # 农历腊月十八 2026 -> 2027-01-25, 腊月十二 -> 2027-01-19 (checked against the calendar)
        self.assertEqual(cal.lunar_to_solar(2026, 12, 18), dt.date(2027, 1, 25))
        self.assertEqual(cal.lunar_to_solar(2026, 12, 12), dt.date(2027, 1, 19))

    def test_solar_to_lunar_is_inverse(self):
        d = dt.date(2027, 1, 25)
        y, m, day, leap = cal.solar_to_lunar(d)
        self.assertEqual((m, day, leap), (12, 18, False))

    def test_weekday_and_stamp(self):
        d = dt.datetime(2026, 11, 8, 11, 20, tzinfo=TZ)
        self.assertEqual(cal.weekday_cn(d), "日")
        self.assertEqual(cal.fmt_stamp(d), "2026-11-08 周日 11:20")


class DateParserTests(unittest.TestCase):
    base = dt.datetime(2026, 11, 5, 14, 14, tzinfo=TZ)      # a Thursday

    def target(self, text):
        refs = date_refs(text, self.base)
        for phrase, tgt, lunar, rec in refs:
            if tgt is not None:
                return tgt
        return None

    def test_relative_days(self):
        self.assertEqual(self.target("明天交表"), dt.date(2026, 11, 6))
        self.assertEqual(self.target("后天到驿站"), dt.date(2026, 11, 7))
        self.assertEqual(self.target("大后天再说"), dt.date(2026, 11, 8))
        self.assertEqual(self.target("三天后去取"), dt.date(2026, 11, 8))
        self.assertEqual(self.target("过两周再讲"), dt.date(2026, 11, 19))

    def test_weekday_forms(self):
        self.assertEqual(self.target("这周日我自己跑一趟"), dt.date(2026, 11, 8))
        self.assertEqual(self.target("下周日我自己跑一趟"), dt.date(2026, 11, 15))   # 下 = next week
        self.assertEqual(self.target("这周日去书店"), dt.date(2026, 11, 8))
        self.assertEqual(self.target("下周二考科目二"), dt.date(2026, 11, 10))
        self.assertEqual(self.target("周六见"), dt.date(2026, 11, 7))

    def test_month_day_and_edges(self):
        self.assertEqual(self.target("这个月8号她生日"), dt.date(2026, 11, 8))
        self.assertEqual(self.target("下个月15号前交清"), dt.date(2026, 12, 15))
        self.assertEqual(self.target("月底前把电费存上"), dt.date(2026, 11, 30))
        self.assertEqual(self.target("11月27号请小赵吃麻辣烫"), dt.date(2026, 11, 27))

    def test_lunar_and_festival(self):
        got = date_refs("她生日农历腊月十八", self.base)
        self.assertTrue(any(x[3] and x[2] == (12, 18) for x in got), got)
        # 春节 2027 is 02-06, so "春节前三天" is 02-03 (the dataset's own due item says so)
        targets = [x[1] for x in date_refs("老霍说春节前三天之前给她个答复", self.base) if x[1]]
        self.assertIn(dt.date(2027, 2, 3), targets, targets)

    def test_today_resolves_to_the_base_day(self):
        refs = date_refs("今天好累啊", self.base)
        self.assertEqual(refs[0][1], dt.date(2026, 11, 5))

    def test_plain_chat_produces_no_date(self):
        self.assertEqual(date_refs("小胖猫又踩我脸了", self.base), [])


class TokenizerTests(unittest.TestCase):
    def test_canonical_marks(self):
        toks = zh.tokenize("每周日晚上七点到九点跟爸妈视频")
        self.assertIn("#wd6", toks)
        self.assertIn("#rng-19-21", toks)      # 晚上七点 = 19:00, not 07:00

    def test_amounts_and_dates(self):
        toks = zh.tokenize("11月27号一人三十块，两公斤")
        self.assertIn("#md-11-27", toks)
        self.assertIn("#nu-两-公斤", toks)

    def test_content_tokens_are_short(self):
        toks = zh.content_tokens("这周日我自己跑一趟，看到底开不开")
        self.assertTrue(all(len(t) <= 4 for t in toks), toks)
        self.assertIn("书店", zh.content_tokens("街角书店周日休息"))


class IndexTests(unittest.TestCase):
    def make(self, n=40):
        cfg = Config()
        cfg.embed_mode = "local"
        sysm = MembusSystem(None, cfg)
        for i in range(n):
            sysm.ingest(turn(i + 1, "2026-09-%02dT10:00:00+08:00" % (1 + i % 28),
                             "第%d件事：小胖猫今天称了两公斤" % (i + 1) if i % 5 == 0 else "闲聊%d" % i))
        return sysm

    def test_mark_rewind_leaves_no_residue(self):
        sysm = self.make(30)
        tok = sysm.mark()
        before = (len(sysm.turns), len(sysm.lex.dl), sysm.vec.n, len(sysm.ents.occ),
                  len(sysm.temp.anchors), len(sysm.whole_doc))
        for i in range(5):
            sysm.ingest(turn(31 + i, "2026-10-0%dT10:00:00+08:00" % (i + 1), "尾巴%d 小胖猫" % i, "好"))
        self.assertGreater(len(sysm.turns), tok)
        sysm.rewind(tok)
        after = (len(sysm.turns), len(sysm.lex.dl), sysm.vec.n, len(sysm.ents.occ),
                 len(sysm.temp.anchors), len(sysm.whole_doc))
        self.assertEqual(sysm.mark(), tok)
        self.assertEqual(before, after)
        # the postings table must equal a freshly built one
        fresh = self.make(30)
        self.assertEqual(len(sysm.lex.post), len(fresh.lex.post))
        self.assertEqual(sum(len(v) for v in sysm.lex.post.values()),
                         sum(len(v) for v in fresh.lex.post.values()))

    def test_retrieve_is_read_only(self):
        sysm = self.make(30)
        tok = sysm.mark()
        before = len(sysm.lex.dl)
        sysm.retrieve("小胖猫多重了", "2026-09-30T10:00:00+08:00", tok)
        self.assertEqual(len(sysm.lex.dl), before)
        self.assertEqual(len(sysm.turns), tok)

    def test_cutoff_assertion(self):
        sysm = self.make(10)
        with self.assertRaises(AssertionError):
            sysm.retrieve("小胖猫", "2026-09-30T10:00:00+08:00", 99)


class RenderingTests(unittest.TestCase):
    def make(self):
        cfg = Config()
        cfg.embed_mode = "local"
        sysm = MembusSystem(None, cfg)
        sysm.ingest(turn(1, "2026-11-05T14:14:00+08:00", "这周日我自己跑一趟，看到底开不开", "行，去之前先打电话"))
        sysm.ingest(turn(2, "2026-11-05T14:16:00+08:00", "嗯", "嗯"))
        return sysm

    def test_due_block_fires_on_the_day(self):
        sysm = self.make()
        r = sysm.retrieve("刚起床\n小胖猫在啃我脚", "2026-11-08T11:20:00+08:00", 2)
        self.assertIn("今天到期", r.prompt)
        self.assertIn("2026-11-08", r.prompt)
        self.assertIn(1, r.used_turns)

    def test_no_due_block_two_days_early(self):
        sysm = self.make()
        r = sysm.retrieve("刚起床\n小胖猫在啃我脚", "2026-11-06T11:20:00+08:00", 2)
        self.assertNotIn("今天到期", r.prompt)

    def test_never_uses_a_turn_past_the_cutoff(self):
        sysm = self.make()
        r = sysm.retrieve("小胖猫", "2026-11-08T11:20:00+08:00", 2)
        self.assertTrue(all(t <= 2 for t in r.used_turns), r.used_turns)
        # and the adapter refuses to be queried at a cutoff it has not been fed to
        with self.assertRaises(AssertionError):
            sysm.retrieve("小胖猫", "2026-11-08T11:20:00+08:00", 1)

    def test_stamp_carries_weekday_and_delta(self):
        sysm = self.make()
        r = sysm.retrieve("周日的事", "2026-11-08T11:20:00+08:00", 2)
        self.assertIn("周四", r.prompt)
        self.assertIn("3天前", r.prompt)


if __name__ == "__main__":
    unittest.main()
