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


def focus_text(text, question, extra_tokens=(), keep=4, max_chars=None):
    """Keep the sentences that overlap the question / entities / dates, ±1 sentence of context."""
    text = normalize(text or "")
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
                keep_sentences=4, assistant_max=260, short_stamp=False):
    stamp = turn_stamp(turn, now_dt, label, short=short_stamp)
    user = normalize(turn.get("user") or "")
    assist = normalize(turn.get("assistant") or "")
    if max_chars and len(user) + len(assist) > max_chars:
        user = focus_text(user, question, extra_tokens, keep_sentences, max_chars=max_chars // 2)
        assist = focus_text(assist, question, extra_tokens, keep_sentences, max_chars=max_chars // 2)
    elif len(user) + len(assist) > focus_long:
        user = focus_text(user, question, extra_tokens, keep_sentences)
        assist = focus_text(assist, question, extra_tokens, keep_sentences)
    if len(assist) > assistant_max:
        assist = assist[: assistant_max - 1] + ELLIPSIS
    return "%s\n用户：%s\n小满：%s" % (stamp, user, assist)


def render_compact(turn, now_dt, question="", label="", user_chars=70, assist_chars=0, extra_tokens=(),
                   keep_sentences=2, short_stamp=True):
    """A one-record-per-fact rendering for *history picks*.

    Measured on the dev split: the needed turn sits at BM25 rank 40-400 for about half the
    questions, while a full 3-line rendering only fits 4-7 records into the character budget.
    Rendering a pick as one stamped user line (the fact lives in the user's own words; the
    assistant's banter does not) fits 3-4x more records for the same characters, which is where
    the recall actually comes from.  The stamp keeps weekday + day-delta (the two things a
    non-thinking answer model cannot compute) and drops the year and the clock.
    """
    stamp = turn_stamp(turn, now_dt, label, short=short_stamp)
    user = focus_text(turn.get("user") or "", question, extra_tokens, keep_sentences, max_chars=user_chars)
    out = "%s\n用户：%s" % (stamp, user)
    if assist_chars:
        assist = focus_text(turn.get("assistant") or "", question, extra_tokens, 1, max_chars=assist_chars)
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
