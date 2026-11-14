# -*- coding: utf-8 -*-
"""Memory-text rendering.

Two rules drive this file:

1. **Never make the answer model do calendar arithmetic.**  It runs with thinking disabled, and
   "周三下午" relative to a date three weeks ago is exactly what a non-thinking model gets wrong.
   Every rendered turn therefore carries a pre-computed stamp:
       [第2347轮 | 2026-11-05 周四 14:14 | 距今3天]
   Weekday and delta are computed in Python, once.

2. **Spend characters where the answer is.**  Memory text is billed at the flash input price and a
   long-letter turn can be 800 characters of which one sentence matters.  Long picked turns are
   sentence-focused (query/entity/date overlap, ±1 sentence of context, "…" between kept spans) and
   the whole block list is trimmed to a character budget that keeps the cost term saturated.
"""
import datetime as dt
import re

from .calendar_cn import fmt_date, fmt_stamp, parse_dt, weekday_cn
from .zh import clip, normalize, split_sentences, tokenize

ELLIPSIS = "…"


def rel_days(now_dt, when_dt):
    if not now_dt or not when_dt:
        return 0
    return (now_dt.date() - when_dt.date()).days


def turn_stamp(turn, now_dt, label="", short=False):
    """`short` drops the year and the clock: `[第1234轮 11-05 周四 3天前]` is 20 chars instead of 40,
    which at ~70 chars per record is worth about one extra record per prompt."""
    when = parse_dt(turn.get("time"))
    if when is None:
        return "[第%s轮]%s" % (turn.get("turn"), label)
    d = rel_days(now_dt, when)
    tail = "今天" if d == 0 else ("%d天前" % d if d > 0 else "第%d天后" % (-d))
    if short:
        return "[第%s轮 %s %s %s]%s" % (turn.get("turn"), when.strftime("%m-%d"),
                                       weekday_cn(when), tail, label)
    return "[第%s轮 | %s | %s]%s" % (turn.get("turn"), fmt_stamp(when), tail, label)


def focus_text(text, question, extra_tokens=(), keep=4, max_chars=None, reserve=False):
    """Keep the sentences that overlap the question / entities / dates, ±1 sentence of context.

    `reserve` (the `long_render_v2` switch) changes three things, all of them about not losing the
    sentence that matters:
      * the matched sentence is admitted BEFORE its context, so a tight budget can never spend itself
        on context and then clip away the sentence the budget was for;
      * a single sentence longer than the whole allowance is clipped on purpose instead of dragging
        the earlier ("first N characters") behaviour along;
      * the result is never hard-sliced afterwards, which used to cut a Chinese sentence in half.
    """
    text = normalize(text or "")
    if reserve:
        limit = max_chars if max_chars is not None else 10 ** 9
        if limit <= 0:
            return ""
        if len(text) <= limit:
            return text
        sents = split_sentences(text, max_len=110)
        q = set(tokenize(question or ""))
        q |= set(extra_tokens or ())
        scored = []
        for i, s in enumerate(sents):
            st = set(tokenize(s))
            hit = len(st & q)
            marks = sum(1 for t in st if t[:3] in ("#md", "#wd", "#cl", "#do", "#ln", "#nu", "#rn"))
            scored.append((hit + 1.4 * marks, i))
        best = [i for _s, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:keep]]
        if best and len(sents[best[0]]) > limit:
            # one unbroken sentence may exceed the entire allocation: clip it deliberately
            return clip(sents[best[0]], limit)
        keep_idx = set()
        for i in best:
            for j in (i, i - 1, i + 1):          # matched sentence first, then its context
                if 0 <= j < len(sents):
                    candidate = sorted(keep_idx | {j})
                    gaps = sum(1 for a, b in zip(candidate, candidate[1:]) if b != a + 1)
                    if sum(len(sents[k]) for k in candidate) + gaps <= limit:
                        keep_idx.add(j)
        out, prev = [], None
        for i in sorted(keep_idx):
            if prev is not None and i != prev + 1:
                out.append(ELLIPSIS)
            out.append(sents[i])
            prev = i
        return "".join(out)

    limit = max_chars or 10 ** 9
    if len(text) <= limit:
        return text
    sents = split_sentences(text, max_len=110)
    if len(sents) <= keep:
        out = ELLIPSIS.join(sents)
        return out[:limit]
    q = set(tokenize(question or ""))
    q |= set(extra_tokens or ())
    scored = []
    for i, s in enumerate(sents):
        st = set(tokenize(s))
        hit = len(st & q)
        marks = sum(1 for t in st if t[:3] in ("#md", "#wd", "#cl", "#do", "#ln", "#nu", "#rn"))
        scored.append((hit + 1.4 * marks, i))
    best = [i for _s, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:keep]]
    keep_idx = set()
    for i in best:
        for j in (i - 1, i, i + 1):
            if 0 <= j < len(sents):
                keep_idx.add(j)
    out, prev = [], None
    for i in sorted(keep_idx):
        if prev is not None and i != prev + 1:
            out.append(ELLIPSIS)
        out.append(sents[i])
        prev = i
    res = "".join(out)
    return res if len(res) <= limit else res[: max(0, limit - 1)] + ELLIPSIS


def render_turn(turn, now_dt, question="", label="", max_chars=None, extra_tokens=(), focus_long=350,
                keep_sentences=4, assistant_max=260, short_stamp=False, reserve=False):
    stamp = turn_stamp(turn, now_dt, label, short=short_stamp)
    user = normalize(turn.get("user") or "")
    assist = normalize(turn.get("assistant") or "")
    if reserve:
        # the assistant's allowance is whatever the user's line does not need, instead of a fixed
        # half each: a long letter has a long user side and a short reply, and vice versa.
        if max_chars and len(user) + len(assist) > max_chars:
            assist_budget = min(len(assist), assistant_max, max_chars // 2)
            user_budget = min(len(user), max_chars - assist_budget)
            assist_budget = min(len(assist), assistant_max, max_chars - user_budget)
            user = focus_text(user, question, extra_tokens, keep_sentences,
                              max_chars=user_budget, reserve=True)
            assist = focus_text(assist, question, extra_tokens, keep_sentences,
                                max_chars=assist_budget, reserve=True)
        elif len(user) + len(assist) > focus_long:
            user = focus_text(user, question, extra_tokens, keep_sentences, reserve=True)
            assist = focus_text(assist, question, extra_tokens, keep_sentences, reserve=True)
        if len(assist) > assistant_max:
            assist = focus_text(assist, question, extra_tokens, keep_sentences,
                                max_chars=assistant_max, reserve=True)
        return "%s\n用户：%s\n小满：%s" % (stamp, user, assist)

    if max_chars and len(user) + len(assist) > max_chars:
        user = focus_text(user, question, extra_tokens, keep_sentences, max_chars=max_chars // 2)
        assist = focus_text(assist, question, extra_tokens, keep_sentences, max_chars=max_chars // 2)
    elif len(user) + len(assist) > focus_long:
        user = focus_text(user, question, extra_tokens, keep_sentences)
        assist = focus_text(assist, question, extra_tokens, keep_sentences)
    if len(assist) > assistant_max:
        assist = assist[: assistant_max - 1] + ELLIPSIS
    return "%s\n用户：%s\n小满：%s" % (stamp, user, assist)


def render_full(turn, now_dt, label="", short_stamp=True, stamp="", user_only=False):
    """The whole turn, untouched: user line + 小满 line.

    Measured (2026-11-11, 120-question 短对话榜 run): sentence-level trimming cut the assistant reply to
    50 characters and the user line to 200, which removed the subject and the second half of the
    sentence — the answer model then either hedged ("你当时没提") or mis-attributed the fact.  A short
    turn is 80-140 characters, so there is nothing to save by cutting it.
    """
    stamp = stamp or turn_stamp(turn, now_dt, label, short=short_stamp)
    user = normalize(turn.get("user") or "")
    assist = "" if user_only else normalize(turn.get("assistant") or "")
    if assist:
        return "%s\n用户：%s\n小满：%s" % (stamp, user, assist)
    return "%s\n用户：%s" % (stamp, user)


def render_para(turn, now_dt, question="", label="", max_chars=460, short_stamp=True):
    """Long-letter turn: keep the *paragraph* that carries the matched sentence.

    A paragraph keeps its own opening subject ("许愿说..."), which is exactly what the sentence-level
    trimmer used to throw away.  One sentence of context on each side stays inside the paragraph; the
    paragraphs that matched nothing are folded away with an ellipsis.
    """
    stamp = turn_stamp(turn, now_dt, label, short=short_stamp)
    user = para_focus(turn.get("user") or "", question, max_chars=max_chars)
    out = "%s\n用户：%s" % (stamp, user)
    assist = turn.get("assistant") or ""
    if assist:
        # the letter's recipient line is usually the conclusion; keep a short tail of it
        a = para_focus(assist, question, max_chars=max(80, max_chars // 4))
        if a:
            out += "\n小满：%s" % a
    return out


def para_focus(text, question, max_chars=460):
    """Keep the paragraphs that overlap the question; if none does, keep the first and the longest."""
    text = normalize(text or "")
    if len(text) <= max_chars:
        return text
    paras = [p for p in re.split(r"\n{2,}", text) if p.strip()]
    if len(paras) <= 1:
        sents = split_sentences(text, max_len=110)
        return fact_sentences("。".join(sents), question, keep=3, max_chars=max_chars)
    q = set(tokenize(question or ""))
    q_hard = {t for t in q if t[:3] in HARD_TAG}
    scored = []
    for i, p in enumerate(paras):
        st = set(tokenize(p))
        hard = {t for t in st if t[:3] in HARD_TAG}
        content = len({t for t in st if not t.startswith("#") and len(t) == 2} & q)
        scored.append((2.0 * len(hard & q_hard) + content + 0.3 / (1 + i), i))
    order = [i for _s, i in sorted(scored, key=lambda x: (-x[0], x[1]))]
    keep, used = [], 0
    for i in order:
        if used + len(paras[i]) > max_chars and keep:
            continue
        keep.append(i)
        used += len(paras[i]) + 2
        if len(keep) >= 3:
            break
    out, prev = [], None
    for i in sorted(keep):
        if prev is not None and i != prev + 1:
            out.append(ELLIPSIS)
        out.append(paras[i].strip())
        prev = i
    res = "\n".join(out)
    return res if len(res) <= max_chars else res[: max(0, max_chars - 1)] + ELLIPSIS


OTHER_RE = re.compile(r"(我朋友|我闺蜜|我同事|我同学|我妈|我爸|我姐|我哥|我弟|我妹|我表|我舅|我姨|我姑|"
                      r"我室友|我邻居|听说|据说|人家|他们|她妈|她爸)")
PLAN_RE = re.compile(r"(打算|计划|如果|要是|假如|万一|梦到|梦见|想过|准备去|想着)")

NAT_OTHER = "｜[他人经历，不是用户本人]"
NAT_PLAN = "｜[计划或假设，非既成事实]"

# --- experiment switch `attr_triple` (default OFF; old path unchanged when off) -----------------
# Why: the B0 failure diagnosis (2026-11-12) shows the two biggest buckets are
#   `unused` (95 units: the fact WAS in the memory text and the answer ignored it) and
#   `subject_confusion` (14 units: the fact was there but the answer moved it to another person).
# Both are "the record does not say who this is about / whether it already happened".  This switch
# adds exactly that, derived only from the record text itself -- no labels, no extra data, no change
# to selection, budget, or reranking.
SUBJ_OTHER = "｜[主体：他人]"
SUBJ_SELF = "｜[主体：用户本人]"
STATE_DONE = "｜[已发生]"
STATE_PLAN = "｜[尚未发生/打算]"
# a promise/commitment the user made ("我说好/答应/约好") -- distinct from a vague wish
COMMIT_RE = re.compile(r"(说好|答应|约好|讲好|定了|承诺|保证)")
DONE_RE = re.compile(r"(了|过|已经|刚刚|昨天|前天|上周|上个月|今天)\b|(了|过)")
NEG_PLAN_RE = re.compile(r"(没去|没买|没办|没做|去不成|不去了|算了|取消)")


def attr_tags(text, question=""):
    """Subject / state tags for the `attr_triple` experiment.  Text-only, no external signal."""
    t = text or ""
    tags = ""
    tags += SUBJ_OTHER if OTHER_RE.search(t) else SUBJ_SELF
    if PLAN_RE.search(t) and not DONE_RE.search(t):
        tags += STATE_PLAN
    elif NEG_PLAN_RE.search(t):
        tags += STATE_PLAN
    else:
        tags += STATE_DONE
    if COMMIT_RE.search(t):
        tags += "｜[承诺]"
    return tags


def annotation(text, cfg=None):
    """角标：第三方经历 / 计划假设。

    Measured (natural board, 2026-11-12): the answer model turned "米朵生日" into "你今天生日" and
    "拔智齿" into "你约的明天洗牙" — it mis-binds the subject and fills in plausible detail.  A short
    tag in front of the record is what stops that; the judge counts such a mix-up as 编造.

    `cfg.attr_triple=True` (experiment, default off) additionally prepends subject/state tags so the
    record states who it is about and whether it already happened.  With the switch off this function
    returns exactly what it returned before.
    """
    t = text or ""
    tag = ""
    if OTHER_RE.search(t):
        tag += NAT_OTHER
    if PLAN_RE.search(t):
        tag += NAT_PLAN
    if cfg is not None and getattr(cfg, "attr_triple", False):
        # experiment: state who the record is about and whether it already happened
        tag = attr_tags(t) + tag
    return tag


def render_compact(turn, now_dt, question="", label="", user_chars=70, assist_chars=0, extra_tokens=(),
                   keep_sentences=2, short_stamp=True, cfg=None):
    """A one-record-per-fact rendering for *history picks*.

    Measured on the dev split: the needed turn sits at BM25 rank 40-400 for about half the
    questions, while a full 3-line rendering only fits 4-7 records into the character budget.
    Rendering a pick as one stamped user line (the fact lives in the user's own words; the
    assistant's banter does not) fits 3-4x more records for the same characters, which is where
    the recall actually comes from.  The stamp keeps weekday + day-delta (the two things a
    non-thinking answer model cannot compute) and drops the year and the clock.
    """
    raw_user = turn.get("user") or ""
    stamp = turn_stamp(turn, now_dt, (label or "") + annotation(raw_user, cfg), short=short_stamp)
    _rv = bool(cfg is not None and getattr(cfg, "long_render_v2", False))
    user = focus_text(raw_user, question, extra_tokens, keep_sentences, max_chars=user_chars,
                      reserve=_rv)
    out = "%s\n用户：%s" % (stamp, user)
    if assist_chars:
        assist = focus_text(turn.get("assistant") or "", question, extra_tokens, 1,
                            max_chars=assist_chars, reserve=_rv)
        if assist:
            out += "\n小满：%s" % assist
    return out


HARD_TAG = ("#nu-", "#md-", "#wd", "#dom-", "#clk-", "#ln-", "#rng-")

# --- experiment switch `dense_render2` (default OFF) -------------------------------------------
# Why: on 长对话榜 the memory text uses 96.5% of its characters (6753/6999) and fits only ~9 history
# blocks, each capped at 520 chars, while a letter is 1000-2000 chars.  Diagnosis (2026-11-12):
# 43.1% of the missed evidence turns had ALREADY reached the candidate pool and simply lost the
# character fight, and the misses are concentrated in `implicit` questions whose wording shares no
# token with the record — so `focus_text`'s "overlap with the question" score has nothing to work
# with and degenerates to "keep the first four sentences".
#
# This path therefore scores a sentence by what it INTRINSICALLY carries, not by whether it matches
# the question.  Extraction only: every kept character is a whole original sentence, in original
# order; nothing is rewritten, nothing is merged across turns, and no sentence is produced that the
# record did not contain.
DENSE_COMMIT = re.compile(r"(借给|借了|借他|借你|借我|还我|还他|还你|欠|答应|说好|约好|约了|定好|期限|"
                          r"交给|托你|托他|托我|带给|送去|请他|请她|垫|尾款|定金|订金|说定|承诺|"
                          r"提醒我|提醒你|欠条|说好了|讲好|攒|花了|付了|交了)")
DENSE_NEG = re.compile(r"(不|没|别|甭|勿|无法|不能|没有|不用)")
DENSE_COND = re.compile(r"(如果|要是|假如|除非|万一|一旦|等到|等.{1,6}再)")
# generic Chinese surname compounds ("某丙" / "某甲") + kinship words — a word-formation rule, not a
# list of any dataset's characters (RULES.md §auti-cheat forbids persona-specific facts).
SURNAMES = ("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛"
            "奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康"
            "伍余元卜顾孟平黄和穆萧尹")
DENSE_PERSON = re.compile(r"([小老][%s]|爸|妈|哥|姐|弟|妹|爷爷|奶奶|阿姨|叔叔|舅舅|姑姑|师父|老板|同事|"
                          r"朋友|邻居|媳妇|老公|老婆|孩子)" % SURNAMES)


def dense_sentences(text, question="", max_chars=260):
    """Keep whole ORIGINAL sentences, chosen for fact density rather than for matching the question.

    Score is intrinsic to the record: hard value (a number/date/amount token, +2.0 capped at 4),
    commitment or loan verb (+1.6), negation (+1.2), condition (+0.9), person mention (+0.5),
    question-word overlap (+0.6 each, still useful when it exists), first/last sentence (+0.7).
    """
    text = normalize(text or "")
    if len(text) <= max_chars:
        return text
    sents = [s for s in split_sentences(text, max_len=120) if s]
    if len(sents) <= 1:
        return text[: max(0, max_chars - 1)] + ELLIPSIS
    q_words = {t for t in tokenize(question or "") if not t.startswith("#") and len(t) == 2}
    n = len(sents)
    scored = []
    for i, s in enumerate(sents):
        st = set(tokenize(s))
        hard = len({t for t in st if t[:3] in HARD_TAG})
        sc = 2.0 * min(4, hard)
        if DENSE_COMMIT.search(s):
            sc += 1.6
        if DENSE_NEG.search(s):
            sc += 1.2
        if DENSE_COND.search(s):
            sc += 0.9
        if DENSE_PERSON.search(s):
            sc += 0.5
        sc += 0.6 * len(q_words & {t for t in st if not t.startswith("#") and len(t) == 2})
        if i == 0 or i == n - 1:
            sc += 0.7
        scored.append((sc, i))
    order = [i for _s, i in sorted(scored, key=lambda x: (-x[0], x[1]))]
    pick, used = [], 0
    for i in order:
        if pick and used + len(sents[i]) > max_chars:
            continue
        pick.append(i)
        used += len(sents[i])
    out, prev = [], None
    for i in sorted(set(pick)):
        if prev is not None and i != prev + 1:
            out.append(ELLIPSIS)
        out.append(sents[i])
        prev = i
    res = "".join(out)
    return res if len(res) <= max_chars else res[: max(0, max_chars - 1)] + ELLIPSIS


def render_dense(turn, now_dt, question="", label="", max_chars=520, user_chars=0, assist_chars=0,
                 short_stamp=False, cfg=None):
    """`dense_render2`: same block budget and framing as `render_turn`, denser sentence choice."""
    _extra = annotation(turn.get("user") or "", cfg) if (cfg is not None and getattr(cfg, "attr_triple", False)) else ""
    stamp = turn_stamp(turn, now_dt, (label or "") + _extra, short=short_stamp)
    half = max(120, max_chars // 2)
    uc = user_chars or half
    ac = assist_chars or half
    user = dense_sentences(turn.get("user") or "", question, max_chars=uc)
    out = "%s\n用户：%s" % (stamp, user)
    assist = dense_sentences(turn.get("assistant") or "", question, max_chars=ac)
    if assist:
        out += "\n小满：%s" % assist
    return out


ATOM_BOOST_NUM = 2.0
ATOM_BOOST_COMMIT = 1.6
ATOM_BOOST_NEG = 1.2
ATOM_BOOST_COND = 0.9
ATOM_BOOST_PERSON = 0.5


def atom_sentences(text, question="", extra_tokens=()):
    """`fact_memory_v2`: split one record into whole ORIGINAL sentences, scored by fact density.

    Every atom is a sentence the record actually contained, in its original wording.  Nothing is
    rewritten, merged or inferred -- the point is that an atom can be re-packed next to atoms from
    OTHER turns (each still carrying its own source turn), which is what a per-turn block cannot do.
    """
    text = normalize(text or "")
    if not text:
        return []
    sents = [s for s in split_sentences(text, max_len=120) if s.strip()]
    q_words = {t for t in tokenize(question or "") if not t.startswith("#") and len(t) == 2}
    q_words |= set(extra_tokens or ())
    out = []
    for i, s in enumerate(sents):
        st = set(tokenize(s))
        hard = len({t for t in st if t[:3] in HARD_TAG})
        sc = ATOM_BOOST_NUM * min(4, hard)
        if DENSE_COMMIT.search(s):
            sc += ATOM_BOOST_COMMIT
        if DENSE_NEG.search(s):
            sc += ATOM_BOOST_NEG
        if DENSE_COND.search(s):
            sc += ATOM_BOOST_COND
        if DENSE_PERSON.search(s):
            sc += ATOM_BOOST_PERSON
        sc += 0.6 * len(q_words & {t for t in st if not t.startswith("#") and len(t) == 2})
        out.append((sc, i, s))
    return out


def render_atom_lines(atoms, stamp_by_turn, budget):
    """Pack atoms into the budget, dearest-first, each line tagged with its own source turn.

    Returns [(turn_idx, line), ...] in packed order.  A line is `[第N轮 …] <original sentence>`; when
    several atoms come from consecutive sentences of the same turn they keep their order, so a
    reader can still tell "these two sentences are one continuous record" from the shared stamp.
    """
    out, used, seen = [], 0, set()
    for _sc, tidx, sent, stamp in atoms:
        line = "%s %s" % (stamp, sent) if stamp else sent
        if (tidx, sent) in seen:
            continue
        if used + len(line) + 1 > budget:
            continue
        seen.add((tidx, sent))
        out.append((tidx, line))
        used += len(line) + 1
    return out


def fact_sentences(text, question, keep=3, max_chars=170):
    """Pick the sentences a judge would check: the ones carrying hard values (numbers, dates,
    amounts) that the question asks about, plus their neighbours and the opening line.

    A record is billed per character, so the choice is what to spend them on.  The previous
    "first N characters" rule silently dropped the amount/date when the fact sat in the middle of a
    long letter; on the long-letter board that is exactly where it sits.
    """
    text = normalize(text or "")
    if len(text) <= max_chars:
        return text
    sents = split_sentences(text, max_len=110)
    if len(sents) <= 1:
        return text[: max(0, max_chars - 1)] + ELLIPSIS
    q = set(tokenize(question or ""))
    q_hard = {t for t in q if t[:3] in HARD_TAG}
    q_words = {t for t in q if not t.startswith("#") and len(t) == 2}
    scored = []
    for i, s in enumerate(sents):
        st = set(tokenize(s))
        hard_s = {t for t in st if t[:3] in HARD_TAG}
        hard_hit = len(hard_s & q_hard)
        content_hit = len({t for t in st if not t.startswith("#") and len(t) == 2} & q_words)
        # a sentence with a hard value is worth keeping even when the question did not name it:
        # the rubric is almost always about a value ("八斤半" / "9月30日" / "一百二")
        scored.append((2.0 * hard_hit + 1.0 * content_hit + 0.45 * min(3, len(hard_s)) + 0.2 / (1 + i), i))
    order = [i for _s, i in sorted(scored, key=lambda x: (-x[0], x[1]))]
    pick, used = [], 0
    if 0 not in order:
        pick.append(0)
        used += len(sents[0])
    for i in order:
        if i in pick:
            continue
        if used + len(sents[i]) > max_chars and pick:
            continue
        pick.append(i)
        used += len(sents[i])
        if len(pick) >= keep:
            break
    out, prev = [], None
    for i in sorted(pick):
        if prev is not None and i != prev + 1:
            out.append(ELLIPSIS)
        out.append(sents[i])
        prev = i
    res = "".join(out)
    return res if len(res) <= max_chars else res[: max(0, max_chars - 1)] + ELLIPSIS


def render_fact(turn, now_dt, question="", label="", user_chars=170, assist_chars=60,
                keep_sentences=3, short_stamp=True, cfg=None):
    """One stamped record per pick, but trimmed to the *fact-bearing* sentences instead of a prefix."""
    _extra = annotation(turn.get("user") or "", cfg) if (cfg is not None and getattr(cfg, "attr_triple", False)) else ""
    stamp = turn_stamp(turn, now_dt, (label or "") + _extra, short=short_stamp)
    user = fact_sentences(turn.get("user") or "", question, keep_sentences, max_chars=user_chars)
    out = "%s\n用户：%s" % (stamp, user)
    if assist_chars:
        assist = fact_sentences(turn.get("assistant") or "", question, 1, max_chars=assist_chars)
        if assist:
            out += "\n小满：%s" % assist
    return out



class MemoryText:
    """Assembles the prompt: contract head + labelled history blocks + today's anchors."""

    def __init__(self, cfg):
        self.cfg = cfg

    def blank(self):
        return ""

    def build(self, contract, sections, budget):
        """sections: list of (title, [block strings], priority).  Drops low priority blocks first."""
        head = contract.strip()
        parts = [head] if head else []
        used = len(head)
        for title, blocks, _prio in sections:
            if not blocks:
                continue
            parts.append("【%s】" % title)
            used += len(title) + 2
            for b in blocks:
                if used + len(b) + 2 > budget and _prio > 1:
                    continue
                parts.append(b)
                used += len(b) + 2
        return "\n\n".join(parts), used
