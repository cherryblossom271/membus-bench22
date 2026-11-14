# -*- coding: utf-8 -*-
"""TemporalAnchorIndex — a zero-model-call date/commitment index built while ingesting.

Pure similarity search cannot answer "what did I promise for today": on the day a promise comes due
the question is a greeting and the promise text is weeks away in the history, so there is no lexical
overlap at all.  The published baselines score 0-2 % on the due-day family for exactly this reason.

So every ingested turn is scanned with a deterministic resolver:

    "下周日我自己跑一趟"          spoken 2026-11-05 (周四)  ->  target 2026-11-08 (周日)
    "她生日农历腊月十八"           spoken 2026-10-06          ->  annual, lunar 12-18
    "每周日晚上七点到九点…别主动找我"                        ->  recurring rule (weekday 6, 19:00-21:00)
    "月底前得往电表里预存电费"     spoken 2026-11-24          ->  deadline 2026-11-30
    "快递后天到驿站"              spoken 2026-09-05          ->  due 2026-09-07

`query(now)` answers "what is due today / tomorrow / in two days", "which standing arrangement
applies today", and "what was he unhappy about a few days ago" without touching a model.
"""
import datetime as dt
import re
from dataclasses import dataclass

from . import zh
from .calendar_cn import (LUNAR_MONTH_NAME, days_between, fmt_date, lunar_label, lunar_to_solar,
                         next_lunar_anniversary, next_solar_anniversary, parse_dt, weekday_cn)

DAY = dt.timedelta(days=1)
NUM_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
          "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15}
WEEK_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

RE_REL_DAY = re.compile(r"(大后天|大前天|后天|前天|明天|明日|今天|今日|当天|当日|昨天|昨日|今晚|明晚|今早|明早)")
RE_DAYS_AFTER = re.compile(r"([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*(天|日|周|个?星期|个?月)\s*(后|以后|之后)")
RE_DAYS_GUO = re.compile(r"过\s*([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*(天|日|周|个?星期|个?月)")
RE_WEEKDAY = re.compile(r"(下下|下|这|本|上)?\s*(?:周|星期|礼拜)\s*([一二三四五六日天])")
RE_MONTH_DAY = re.compile(r"(下下个月|下个月|这个月|本月|下月)?\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]")
RE_ABS_MONTH_DAY = re.compile(r"([0-9]{1,2})\s*月\s*([0-9]{1,2})\s*[号日]?")
RE_LUNAR = re.compile(r"(农历|阴历)?\s*(腊月|正月|冬月|十一月|十二月|十月|九月|八月|七月|六月|五月|四月|三月|二月|一月)"
                      r"\s*(初[一二三四五六七八九十]|十[一二三四五六七八九]|二十|廿[一二三四五六七八九]|三十|[一二三四五六七八九十]{1,3})")
RE_MONTH_EDGE = re.compile(r"(这个月|本月|下个月|下月|这月)?\s*(月底|月末|月初|月中|中旬|年底|年末|年初|开年)")
RE_FESTIVAL = re.compile(r"(春节|过年|元宵|端午|中秋|国庆|元旦|五一|清明|重阳|腊八)")
RE_BEFORE_N = re.compile(r"(春节|过年|元旦|国庆)?\s*前\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*(天|日)")
RE_HOUR_RANGE = re.compile(r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*[点點时時]?\s*(半)?\s*[到至\-~]\s*"
                           r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*[点點时時]")
RE_EVERY = re.compile(r"每(周|个?星期|天|日|年|个月|月)")
RE_AMPM = re.compile(r"(凌晨|早上|上午|中午|下午|傍晚|晚上|夜里)")


def range_hours(sentence):
    """'晚上七点到九点' -> (19, 21): a 24h window, because '18点到19点' must not read as 'six to seven'."""
    hr = RE_HOUR_RANGE.search(sentence)
    if not hr:
        return None
    h0, h1 = _cn_int(hr.group(1)), _cn_int(hr.group(3))
    if h0 is None or h1 is None or not (0 <= h0 <= 24 and 0 <= h1 <= 24):
        return None
    ampm = RE_AMPM.search(sentence)
    if ampm and ampm.group(1) in ("下午", "傍晚", "晚上", "夜里") and h0 < 12:
        h0 += 12
        if h1 < 12:
            h1 += 12
    return h0, h1

DEADLINE_CUES = ("前交", "之前", "截止", "期限", "最后一天", "得交", "要交", "别忘了", "别忘", "必须", "到期")
BIRTHDAY_CUES = ("生日", "纪念日", "过寿", "满月", "忌日")
STOP_CUES = ("别再提", "不想聊", "翻篇", "别提了", "别问了", "不说了", "别告诉", "保密", "不想说", "算了不说")
RESOLVED_CUES = ("已经", "结果出来", "公布了", "搞定了", "办完了", "交完了", "取到了", "拿到了", "过去了",
                 "解决了", "评上了", "考过了", "转正了", "没事了", "还清了", "还上了", "办好了", "签了")

# ranking signals for "is this really the thing that comes due", measured on the dev split's
# due_day/no_due twins: a scheduled event is what a reminder is about, a hedge is what it is not.
EVENT_STRONG = ("考", "面试", "体检", "复查", "复诊", "生日", "纪念日", "截止", "开庭", "报到", "入职",
                "搬家", "开会", "领证", "交表", "答辩", "约好")
EVENT_WEAK = ("交", "取", "请", "约", "付", "还钱", "存", "送", "买", "办", "续", "报")
# the companion's own promise ("到时候叫你" / "我记着") — the X8 family: she promised, the day came.
PROMISE_CUES = ("答应你", "答应过", "我记着", "我记得", "到时候", "叫你", "喊你", "提醒你", "帮你留意",
                "给你带", "给你买", "下次给", "说好了", "我记住", "一定", "保证", "回头")
COMMIT_CUES = ("说好", "约好", "约了", "约定", "答应", "决定", "打算", "计划", "定好", "定下", "自己去",
               "我去", "要去", "得去", "要交", "别忘了", "别忘", "必须")
SELF_CUES = ("我自己", "自己去", "自己跑", "自己去看", "我得", "我要去")
PLAN_VERBS = ("去", "看", "办", "取", "交", "问", "买", "试", "查", "见", "送", "跑")
HEDGE_CUES = ("再说", "看情况", "不知道", "要不", "可能", "也许", "问问", "考虑", "不一定", "好像", "忘了")

# ---- temporal_state_v2: explicit event-state updates (every use is gated by the switch) --------
# Deliberately narrow.  Only an explicit, NON-hedged statement closes an event, and only a shared
# person/object *phrase* (not a shared word) decides which event it closes: "取消了" alone must not
# close somebody else's appointment.
EV2_CLOSE = re.compile(r"(?:取消(?:了|掉)?|作废(?:了)?|不去了|不办了|不做了|完成了|做完了|办完了|"
                       r"结束了|交完了|取到了|拿到了|还清了|还上了|改期了|推迟了|延期了|"
                       r"已(?:经)?(?:完成|做完|办完|交完|还清))")
EV2_MOVE = re.compile(r"(?:改期到|推迟到|延后到|提前到|改到|改在|换成)")
EV2_UNCERTAIN = re.compile(r"[?？]|如果|假如|要是|万一|可能|也许|打算|准备|考虑|建议|要不|希望|"
                           r"想要|想取消|想改|能不能|是否|不要|别取消|别改|还没|没有|并未|尚未|"
                           r"不取消|没取消|不改|没改|会不会|要不要")
EV2_SCAFFOLD = re.compile(r"凌晨|早上|上午|中午|下午|晚上|已(?:经)?|重新|原定|本来|之前|现在|"
                          r"预约|约好|约了|约定|约在|定好|定下|安排|计划|打算|准备|说好|决定|"
                          r"改期到|推迟到|延后到|提前到|改到|改成|改在|换成|改期|推迟|延期|"
                          r"取消|作废|不去了|不办了|完成|做完|办完|结束|交完|取到|拿到|还清|还上|"
                          r"[的了从去到]|[\s，,。！!；;：:]")

# solar-fixed and lunar-recurring festivals.  A festival's Gregorian date moves every year, so it is
# resolved from the lunar table instead of a hard-coded month/day (春节 2026 = 02-17, 2027 = 02-06).
SOLAR_FESTIVALS = {"元旦": (1, 1), "国庆": (10, 1), "五一": (5, 1), "清明": (4, 5)}
LUNAR_FESTIVALS = {"春节": (1, 1), "过年": (1, 1), "元宵": (1, 15), "端午": (5, 5), "中秋": (8, 15),
                   "重阳": (9, 9), "腊八": (12, 8)}


def festival_date(name, after):
    """The first occurrence of `name` on or after `after` (a date)."""
    if name in SOLAR_FESTIVALS:
        m, d = SOLAR_FESTIVALS[name]
        for year in (after.year, after.year + 1):
            try:
                got = dt.date(year, m, d)
            except ValueError:
                continue
            if got >= after:
                return got
        return None
    md = LUNAR_FESTIVALS.get(name)
    if not md:
        return None
    for year in (after.year - 1, after.year, after.year + 1):
        got = lunar_to_solar(year, md[0], md[1])
        if got and got >= after:
            return got
    return None


@dataclass
class Anchor:
    idx: int
    turn: int
    when: dt.datetime
    kind: str                    # due | deadline | birthday | rule | worry | stop | date
    target: dt.date = None
    phrase: str = ""
    sentence: str = ""
    rule: tuple = None           # (weekday, hour_from, hour_to)
    lunar: tuple = None          # (month, day) for a lunar anniversary
    solar: tuple = None          # (month, day) for a solar anniversary
    weight: float = 1.0
    resolved: bool = False
    tokens: tuple = ()
    event_topic: str = ""        # temporal_state_v2: person/object phrase for one-off event updates

    def label(self):
        if self.target is None:
            return self.phrase
        return "%s → %s（%s）" % (self.phrase, fmt_date(self.target), weekday_cn(self.target))


@dataclass
class DueHit:
    anchor: Anchor
    reason: str
    rel_days: int
    note: str = ""


def _event_topic(sentence, when):
    """The person/object phrase of a one-off event: the sentence with dates, clock and scaffolding.

    "周六的体检改到下周了" -> "体检".  Only used to decide WHICH earlier anchor an explicit state
    update closes (mechanism 3).  It never becomes part of the memory text.
    """
    text = sentence or ""
    phrases = {p for p, _t, _l, _r in date_refs(text, when) if not p.startswith("__rule__:")}
    for phrase in sorted(phrases, key=len, reverse=True):
        text = text.replace(phrase, "")
    text = zh.RE_CLOCK.sub("", text)
    return EV2_SCAFFOLD.sub("", text)


def _topic_core(topic):
    """The comparable core of an event topic: no scaffolding, no leading deictic/pronoun filler.

    "那个复查" -> "复查", and "医院复查" keeps "医院复查", so the update can match the anchor by
    suffix without matching on a two-character coincidence.
    """
    t = EV2_SCAFFOLD.sub("", topic or "").strip()
    t = re.sub(r"^(?:那个|这个|那件|这件|那条|这条|那|这|还有|然后|另外|对了|说起来|我|你)", "", t)
    return t.strip("，,。！!？? 　")


def _topic_match(anchor_topic, update_topic):
    """Does an explicit state update talk about the same event as this anchor?

    Suffix containment on the cores, with a two-character floor.  "医院复查" is closed by "复查";
    "复查" is not closed by "体检" — which is the whole point, because closing the wrong event is
    worse than missing a closure (a missed closure leaves the old reminder, a wrong one deletes a
    real one).
    """
    ac, uc = _topic_core(anchor_topic), _topic_core(update_topic)
    if len(ac) < 2 or len(uc) < 2:
        return False
    return ac == uc or ac.endswith(uc)


def _cn_int(s):
    if s is None:        return None
    if str(s).isdigit():
        return int(s)
    return NUM_CN.get(str(s)) or zh.chinese_numeral_to_int(str(s))


def _month_last_day(year, month):
    if month == 12:
        return dt.date(year, 12, 31)
    return dt.date(year, month + 1, 1) - DAY


def _weekday_target(base, name, prefix):
    idx = WEEK_MAP.get(name)
    if idx is None:
        return None
    monday = base.date() - dt.timedelta(days=base.weekday())
    if prefix == "下下":
        return monday + dt.timedelta(days=14 + idx)
    if prefix == "下":
        return monday + dt.timedelta(days=7 + idx)
    if prefix in ("这", "本"):
        return monday + dt.timedelta(days=idx)
    if prefix == "上":
        return monday - dt.timedelta(days=7 - idx)
    return base.date() + dt.timedelta(days=(idx - base.weekday()) % 7)


def _lunar_month_day(month_name, day_s):
    month = LUNAR_MONTH_NAME.get(month_name)
    if not month:
        return None
    d = day_s
    if d.startswith("初"):
        table = "一二三四五六七八九十"
        day = table.index(d[1]) + 1 if d[1:] in table else None
    elif d.startswith("廿"):
        table = "一二三四五六七八九"
        day = 20 + table.index(d[1]) + 1 if d[1:] in table else 20
    elif d == "二十":
        day = 20
    elif d == "三十":
        day = 30
    elif d.startswith("十"):
        table = "一二三四五六七八九"
        day = 10 + table.index(d[1:]) + 1 if d[1:] in table else 10
    else:
        day = _cn_int(d)
    if not day or not (1 <= day <= 30):
        return None
    return month, day


def date_refs(sentence, base, place_guard=False, place_suffix=""):
    """Every date expression in one sentence, resolved against `base`.

    Returns [(phrase, target_date|None, lunar_md|None, recurring_bool)]; a recurring rule is
    encoded as phrase == "__rule__:<weekday>:<(h0, h1)>".

    `place_guard` (temporal_state_v2 only): a number followed by 号 that is really a place index
    ("三号窗口", "三号柜台", "三号线的") is NOT a day of the month.  With the guard off this function
    behaves exactly as it did before the switch existed.
    """
    out = []
    s = zh.normalize(sentence)
    if not s:
        return out
    bd = base.date()
    if place_guard and place_suffix:
        place_re = re.compile(r"\s*(?:%s)" % place_suffix)

    for m in RE_REL_DAY.finditer(s):
        w = m.group(1)
        delta = {"大后天": 3, "后天": 2, "明天": 1, "明日": 1, "今天": 0, "今日": 0, "当天": 0, "当日": 0,
                 "今晚": 0, "今早": 0, "明晚": 1, "明早": 1, "昨天": -1, "昨日": -1, "前天": -2,
                 "大前天": -3}.get(w)
        if delta is not None:
            out.append((w, bd + dt.timedelta(days=delta), None, False))

    for rx in (RE_DAYS_AFTER, RE_DAYS_GUO):
        for m in rx.finditer(s):
            n = _cn_int(m.group(1))
            if not n:
                continue
            mult = {"天": 1, "日": 1, "周": 7, "星期": 7, "个星期": 7, "月": 30, "个月": 30}.get(m.group(2), 1)
            out.append((m.group(0), bd + dt.timedelta(days=n * mult), None, False))

    for m in RE_WEEKDAY.finditer(s):
        t = _weekday_target(base, m.group(2), m.group(1) or "")
        if t:
            out.append((m.group(0).strip(), t, None, False))

    for m in RE_ABS_MONTH_DAY.finditer(s):
        mon, day = int(m.group(1)), int(m.group(2))
        if not (1 <= mon <= 12 and 1 <= day <= 31):
            continue
        year = bd.year if (mon, day) >= (bd.month, bd.day) else bd.year + 1
        try:
            out.append((m.group(0), dt.date(year, mon, day), None, False))
        except ValueError:
            continue

    for m in RE_MONTH_DAY.finditer(s):
        if place_guard and place_suffix and m.group(0).rstrip().endswith("号"):
            if place_re.match(s[m.end():]):
                continue                    # "三号窗口" is a place index, not the 3rd of the month
        day = _cn_int(m.group(2))
        if not day or not (1 <= day <= 31):
            continue
        pref = m.group(1) or ""
        if pref in ("下个月", "下月"):
            mon = 1 if bd.month == 12 else bd.month + 1
            year = bd.year + (1 if bd.month == 12 else 0)
        elif pref == "下下个月":
            mon = (bd.month + 1) % 12 + 1
            year = bd.year + (1 if bd.month + 2 > 12 else 0)
        else:
            year, mon = bd.year, bd.month
            if day < bd.day and not pref:
                mon, year = (mon % 12) + 1, year + (1 if mon == 12 else 0)
        try:
            out.append((m.group(0), dt.date(year, mon, day), None, False))
        except ValueError:
            continue

    for m in RE_MONTH_EDGE.finditer(s):
        edge, pref = m.group(2), m.group(1) or ""
        y, mo = bd.year, bd.month
        if pref in ("下个月", "下月"):
            mo, y = (bd.month % 12) + 1, bd.year + (1 if bd.month == 12 else 0)
        if edge in ("月底", "月末"):
            out.append((m.group(0).strip(), _month_last_day(y, mo), None, False))
        elif edge in ("月初", "开年"):
            out.append((m.group(0).strip(), dt.date(y, mo, 1), None, False))
        elif edge in ("月中", "中旬"):
            out.append((m.group(0).strip(), dt.date(y, mo, 15), None, False))
        elif edge in ("年底", "年末"):
            out.append((m.group(0).strip(), dt.date(y, 12, 31), None, False))
        elif edge == "年初":
            out.append((m.group(0).strip(), dt.date(y, 1, 1), None, False))

    for m in RE_FESTIVAL.finditer(s):
        got = festival_date(m.group(1), bd)
        if got:
            out.append((m.group(1), got, None, False))

    for m in RE_BEFORE_N.finditer(s):
        n = _cn_int(m.group(2))
        if not n:
            continue
        base_fest = festival_date(m.group(1) or "春节", bd)
        if not base_fest:
            continue
        out.append((m.group(0).strip(), base_fest - dt.timedelta(days=n), None, False))

    for m in RE_LUNAR.finditer(s):
        md = _lunar_month_day(m.group(2), m.group(3))
        if not md:
            continue
        out.append((m.group(0).replace(" ", ""), next_lunar_anniversary(md[0], md[1], bd), md, True))

    for m in RE_EVERY.finditer(s):
        unit = m.group(1)
        wd = None
        if unit in ("周", "个星期", "星期"):
            mw = re.search(r"(?:周|星期|礼拜)\s*([一二三四五六日天])", s[m.end():m.end() + 6])
            if mw:
                wd = WEEK_MAP.get(mw.group(1))
        hours = None
        hr = RE_HOUR_RANGE.search(s)
        if hr:
            h0, h1 = _cn_int(hr.group(1)), _cn_int(hr.group(3))
            if h0 is not None and h1 is not None and 0 <= h0 <= 24 and 0 <= h1 <= 24:
                hours = range_hours(s)
        if wd is not None or hours is not None:
            out.append(("__rule__:%s:%s" % (wd, hours), None, None, True))
    return out


class TemporalAnchorIndex:
    """Anchors for due dates, annual dates, recurring rules, worries and stopped topics."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.anchors = []
        self.by_idx = {}
        self.rules = []
        self.worries = []
        self.stops = []
        self.event_updates = []       # temporal_state_v2: (turn idx, topic, update date, old date)
        self._scan_pos = 0

    # ------------------------------------------------------------------ ingest
    def _record(self, a):
        self.anchors.append(a)
        self.by_idx.setdefault(a.idx, []).append(a)
        if a.kind == "rule":
            self.rules.append(a)
        elif a.kind == "worry":
            self.worries.append(a)
        elif a.kind == "stop":
            self.stops.append(a)

    def add(self, idx, turn, text_user, text_all):
        when = parse_dt(turn.get("time"))
        if when is None:
            return
        user = zh.normalize(text_user or "")
        sents = zh.split_sentences(user, max_len=120)
        birthday = any(c in user for c in BIRTHDAY_CUES)
        deadline = any(c in user for c in DEADLINE_CUES)
        made = 0
        v2 = bool(getattr(self.cfg, "temporal_state_v2", False))
        suffix = getattr(self.cfg, "tsv2_place_suffix", "")

        # temporal_state_v2: a state update affects only its own clause, so "体检取消了，明天看牙"
        # must be cut apart before any date is indexed.
        if v2:
            work = []
            for sent in sents:
                if not EV2_UNCERTAIN.search(sent) and (EV2_MOVE.search(sent) or EV2_CLOSE.search(sent)):
                    work.extend(p for p in re.split(r"(?<=[,，])", sent) if p.strip())
                else:
                    work.append(sent)
        else:
            work = sents

        for sent in work:
            date_text = sent
            if v2:
                move = EV2_MOVE.search(sent)
                close = EV2_CLOSE.search(sent)
                upd = move or close
                if upd and not EV2_UNCERTAIN.search(sent):
                    topic = _event_topic(sent, when)
                    if len(topic.strip("我")) >= 2:
                        prefix = sent[: upd.start()]
                        old = [t for ph, t, _l, _r in date_refs(prefix, when)
                               if RE_ABS_MONTH_DAY.fullmatch(ph.strip()) and t is not None]
                        self.event_updates.append((idx, topic, when.date(), old[0] if old else None))
                        # a reschedule states both dates but only the new one is due; a
                        # cancel/complete creates no reminder at all
                        date_text = sent[upd.end():] if move else ""
            for phrase, target, lunar_md, recurring in date_refs(date_text, when,
                                                                 place_guard=v2, place_suffix=suffix):
                if phrase.startswith("__rule__:"):
                    _, wd_s, hr_s = phrase.split(":", 2)
                    wd = None if wd_s == "None" else int(wd_s)
                    hours = None
                    if hr_s != "None":
                        h0, h1 = [x.strip() for x in hr_s.strip("()").split(",")]
                        hours = (int(h0), None if h1 == "None" else int(h1))
                    self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind="rule",
                                        rule=(wd, (hours or (None, None))[0], (hours or (None, None))[1]),
                                        phrase=zh.clip(sent, 60), sentence=sent, weight=1.6,
                                        tokens=tuple(zh.content_tokens(sent))))
                    made += 1
                    continue
                if lunar_md is not None:                       # a lunar month/day = annual date
                    self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when,
                                        kind="birthday" if birthday else "date",
                                        target=next_lunar_anniversary(lunar_md[0], lunar_md[1], when.date()),
                                        lunar=lunar_md if birthday else None, phrase=phrase, sentence=sent,
                                        weight=1.9 if birthday else 1.0,
                                        tokens=tuple(zh.content_tokens(sent))))
                    made += 1
                    continue
                kind, solar = "deadline" if deadline else "due", None
                if birthday:
                    m = RE_ABS_MONTH_DAY.search(phrase)
                    if m:
                        kind, solar = "birthday", (int(m.group(1)), int(m.group(2)))
                self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind=kind, target=target,
                                    solar=solar, phrase=phrase, sentence=sent,
                                    weight=1.7 if kind in ("deadline", "birthday") else 1.0,
                                    tokens=tuple(zh.content_tokens(sent)),
                                    event_topic=_event_topic(sent, when) if v2 else ""))
                made += 1

        # a recurring "every week ..." mention with no resolvable date of its own
        if not made and RE_EVERY.search(user):
            hr = RE_HOUR_RANGE.search(user)
            mw = re.search(r"每(?:周|个?星期|礼拜)\s*([一二三四五六日天])", user)
            if hr or mw:
                wd = WEEK_MAP.get(mw.group(1)) if mw else None
                hours = range_hours(user) if hr else None
                if wd is not None or hours:
                    self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind="rule",
                                        rule=(wd, (hours or (None, None))[0], (hours or (None, None))[1]),
                                        phrase=zh.clip(user, 50), sentence=sents[0] if sents else user,
                                        weight=1.6, tokens=tuple(zh.content_tokens(user))))

        # the companion's own promise with a date ("明天早上叫你" / "到时候提醒你") — the X8 family.
        # Only the *assistant* line is scanned: a promise the user made is already covered above.
        assist = zh.normalize(turn.get("assistant") or "")
        if assist and any(c in assist for c in PROMISE_CUES):
            for sent in zh.split_sentences(assist, max_len=120):
                if not any(c in sent for c in PROMISE_CUES):
                    continue
                for phrase, target, lunar_md, recurring in date_refs(sent, when):
                    if recurring or target is None or phrase.startswith("__rule__:"):
                        continue
                    self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind="promise",
                                        target=target, phrase=phrase, sentence=sent, weight=1.9,
                                        tokens=tuple(zh.content_tokens(sent)),
                                        event_topic=_event_topic(sent, when) if v2 else ""))

        if zh.is_negative(user) and not any(c in user for c in RESOLVED_CUES):
            sent = sents[0] if sents else user[:80]
            self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind="worry",
                                target=when.date(), phrase=zh.clip(sent, 60), sentence=sent, weight=1.2,
                                tokens=tuple(t for t in zh.content_tokens(user) if len(t) >= 2)))

        if any(c in user for c in STOP_CUES):
            sent = sents[0] if sents else user[:80]
            self._record(Anchor(idx=idx, turn=turn.get("turn"), when=when, kind="stop",
                                phrase=zh.clip(sent, 60), sentence=sent, weight=1.5,
                                tokens=tuple(t for t in zh.content_tokens(user) if len(t) >= 2)))

    # ------------------------------------------------------------------ rewind
    def truncate(self, token):
        self.anchors = [a for a in self.anchors if a.idx < token]
        self.rules = [a for a in self.rules if a.idx < token]
        self.worries = [a for a in self.worries if a.idx < token]
        self.stops = [a for a in self.stops if a.idx < token]
        self.by_idx = {k: [a for a in v if a.idx < token] for k, v in self.by_idx.items() if k < token}
        self.event_updates = [u for u in self.event_updates if u[0] < token]
        self._scan_pos = min(self._scan_pos, token)

    # ------------------------------------------------------------------ query
    def _closed_due(self, upto):
        """temporal_state_v2: which earlier due anchors an explicit state update has closed.

        A cancel/complete closes the anchor whose event topic ends with the update's topic and whose
        target is not in the past relative to the update; a reschedule additionally requires the
        anchor's date to be the one the sentence names as old.  When several anchors match the same
        statement, that is one event, not several -- so it is only closed when the matches agree on
        (topic, date).
        """
        closed = set()
        for idx, topic, when, old_target in self.event_updates:
            if idx >= upto:
                continue
            matches = [a for a in self.anchors
                       if a.kind in ("due", "deadline", "promise") and a.idx < idx
                       and id(a) not in closed and a.target is not None and a.target >= when
                       and _topic_match(a.event_topic, topic)
                       and (old_target is None or a.target == old_target)]
            if len({((a.event_topic or "").removeprefix("我"), a.target) for a in matches}) == 1:
                closed.update(id(a) for a in matches)
        return closed

    # ------------------------------------------------------------------ query
    def resolve_worries(self, turns, upto):
        """A worry is closed when a later turn says how it ended (incremental: each turn read once)."""
        start = getattr(self, "_scan_pos", 0)
        if upto <= start:
            return
        open_w = [w for w in self.worries if not w.resolved and w.idx < upto]
        if open_w:
            for i in range(start, min(upto, len(turns))):
                txt = zh.normalize((turns[i].get("user") or "") + (turns[i].get("assistant") or ""))
                if not any(c in txt for c in RESOLVED_CUES):
                    continue
                toks = set(zh.content_tokens(txt))
                for w in open_w:
                    if w.idx < i and (w.tokens and (set(w.tokens) & toks)):
                        w.resolved = True
        self._scan_pos = min(upto, len(turns))

    def query(self, now_dt, turns, upto, cfg=None, qtype=None, question="", updates_upto=None):
        """Due reminders / active rules / recent worries for `now_dt`.

        `upto` must be the real cutoff (not the natural board's probe tail): a tail turn speaks
        "today", and treating that as a due reminder turns every greeting into a memory dump.

        `updates_upto` (temporal_state_v2): how far state updates are read.  The natural board's
        visible tail may CLOSE an event ("那个取消了") without being allowed to OPEN one, so this can
        be larger than `upto`.
        """
        cfg = cfg or self.cfg
        if now_dt is None:
            return {"due": [], "rules": [], "worries": []}
        today = now_dt.date()
        self.resolve_worries(turns, upto)
        closed = set()
        if getattr(cfg, "temporal_state_v2", False):
            closed = self._closed_due(upto if updates_upto is None else updates_upto)

        cands = []
        for a in self.anchors:
            if a.kind not in ("due", "deadline", "birthday", "date", "promise") or a.idx >= upto:
                continue
            if id(a) in closed:
                continue
            target = a.target
            if a.kind == "birthday" and a.lunar:
                target = next_lunar_anniversary(a.lunar[0], a.lunar[1], today - DAY) or target
            elif a.kind == "birthday" and a.solar:
                target = next_solar_anniversary(a.solar[0], a.solar[1], today - DAY) or target
            if target is None:
                continue
            if a.when is not None and a.when.date() >= today:      # said today = not a reminder
                continue
            rel = days_between(today, target)
            if not (-cfg.due_back_days <= rel <= cfg.due_fwd_days):
                continue
            score = 2.2 if a.kind in ("deadline", "birthday") else (1.8 if a.kind == "promise" else 1.0)
            sent = a.sentence or ""
            if any(w in sent for w in EVENT_STRONG):
                score += 1.2
            if any(w in sent for w in EVENT_WEAK):
                score += 0.9
            if any(w in sent for w in COMMIT_CUES):
                score += 0.8
            if any(w in sent for w in SELF_CUES):
                score += 0.9
            if any(w in sent for w in PLAN_VERBS):
                score += 0.4
            if any(w in sent for w in HEDGE_CUES):
                score -= 1.0
            if any(ch.isdigit() for ch in sent):
                score += 0.4
            score -= 0.25 * max(0, abs(rel))
            cands.append((score, rel, a, target))
        cands.sort(key=lambda x: (-x[0], abs(x[1]), -x[2].idx))

        due, clusters, seen = [], [], set()
        for score, rel, a, target in cands:
            if a.turn in seen:
                continue
            ents = {t for t in zh.content_tokens(a.sentence or "") if len(t) >= 2}
            if any(len(ents & c) >= 2 for c in clusters):           # same topic, one reminder is enough
                continue
            seen.add(a.turn)
            clusters.append(ents)
            note = "农历%s" % lunar_label(a.lunar[0], a.lunar[1]) if (a.kind == "birthday" and a.lunar) else ""
            due.append(DueHit(Anchor(idx=a.idx, turn=a.turn, when=a.when, kind=a.kind, target=target,
                                     phrase=a.phrase, sentence=a.sentence, lunar=a.lunar, solar=a.solar,
                                     weight=score, tokens=a.tokens), a.kind, rel, note))
            if len(due) >= cfg.max_due_blocks:
                break
        due.sort(key=lambda h: (abs(h.rel_days), -h.anchor.weight))

        rules = []
        for a in self.rules:
            if a.idx >= upto:
                continue
            wd, h0, h1 = a.rule or (None, None, None)
            if wd is None:                                          # "每天七点半" of someone else is not
                continue                                            # a standing arrangement of his
            if wd != now_dt.weekday():
                continue
            rules.append(DueHit(a, "rule", 0, ""))
        rules = rules[-cfg.max_rule_blocks:]

        worries = []
        for w in self.worries:
            if w.idx >= upto or w.resolved:
                continue
            rel = days_between(w.when, today)
            if cfg.worry_min_days <= rel <= cfg.worry_max_days:
                worries.append(DueHit(w, "worry", rel, ""))
        worries.sort(key=lambda h: h.rel_days)

        return {"due": due[: cfg.max_due_blocks], "rules": rules, "worries": worries[: cfg.max_worry_blocks]}

    def suppress(self, idx, turns, cutoff):
        """Is this turn's topic explicitly shut down later ("别提了")?"""
        stops = [s for s in self.stops if idx < s.idx < cutoff]
        if not stops:
            return False
        mine = {t for t in zh.content_tokens((turns[idx].get("user") or "") +
                                             (turns[idx].get("assistant") or "")) if len(t) >= 2}
        for s in stops:
            stop_keys = {t for t in zh.content_tokens(s.sentence) if len(t) >= 2}
            if len(mine & stop_keys) >= 2:
                return True
        return False
