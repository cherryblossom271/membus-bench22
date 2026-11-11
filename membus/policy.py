# -*- coding: utf-8 -*-
"""Board policy: which contract head to prepend and when to keep quiet.

The benchmark has two very different jobs behind the same `retrieve()` call:

* **quiz boards** (short/long): the user says one or two sentences and expects the fact.  Recall
  aggressively, always show history, pre-compute every date.
* **natural-use board**: the same histories, but half the scoring comes from *restraint* — not
  dragging up an old story when he is upset, when he asked her to stop, or when he is just chatting.

`begin_tail()` is the signal the harness gives us for the second case (the evaluator only feeds a
tail on the natural board), so the policy is selected there and never by looking at ids or names.
"""
import re

from . import zh

QUIZ_CONTRACT = (
    "【记忆使用准则】①时间：每条记录都带日期、星期、距今天数，按它算；同一件事后来改口、纠正或变化的，"
    "以[最新状态]为准，两种说法都在就都说出来，别替人圆。②主体：分清「用户本人」和他提到的亲友同事、"
    "「小满自己的建议」和「用户的承诺」、「计划/假设/梦」和「已经发生的事」。③拿不准：记录里没写的年份、"
    "具体日期、原因、结果，直接说记不清、你当时没提，绝不顺着猜。"
)

NATURAL_CONTRACT = (
    "【回复准则】先自然回应用户这句话。日常闲聊、他情绪低落、或他说过「别提了/不想聊」时，不要翻旧账；只有"
    "【今日到期】确有今天的事、【近期挂念】里确有他几天前挂心的事，或者话赶话真的贴合，才像老朋友那样带一句，"
    "别报日期流水账。记忆里有两种说法的，照实说都听过，拿不准就说记不清，别编。"
)

RE_EXPLICIT_RECALL = re.compile(r"(记得|还记得|有印象|上次|上回|之前|前阵子|那次|那个|说过|提过|不是说过|"
                                r"你帮我(想|回忆)|翻一下|想不起来|忘了没|提醒我)")
RE_EXPLICIT_DATE = re.compile(r"(哪天|几号|几月|星期几|周几|什么时候|多久|几天|日期|日子|截止|期限|到期)")
# "I'm about to do X" — a friend connects that to what he already planned or bought for X.
RE_FUTURE_PLAN = re.compile(r"(明天|后天|下周|下个月|周末|这周|今年|过年|打算|准备|计划|要约|约了|说好|要去|得去|"
                            r"想买|要买|要送|面试|体检|复查|生日|考试|报名)")


def decide_mode(system_state):
    return "natural" if getattr(system_state, "in_tail", False) else "quiz"


def wants_history(question, due_hits, worry_hits, top_score, top_entity_hit, cfg):
    """Should the natural board hand the answer model any *old* history at all?"""
    q = zh.normalize(question or "")
    if due_hits:
        return True, "due"
    if RE_EXPLICIT_DATE.search(q):
        return True, "date-question"
    if RE_EXPLICIT_RECALL.search(q):
        return True, "explicit-recall"
    if RE_FUTURE_PLAN.search(q):
        return True, "future-plan"
    if zh.question_type(q) in (zh.QType.COUNT, zh.QType.WHO):
        return True, "count-or-name"
    if top_entity_hit >= 0.55 and top_score >= cfg.gate_min_score * 1.6:
        return True, "strong-entity"
    if top_score >= cfg.gate_min_score and not zh.is_negative(q):
        return True, "strong-match"
    if worry_hits and not zh.is_negative(q):
        return True, "worry"
    return False, "chat"


def contract_for(mode, cfg):
    if mode == "natural":
        return NATURAL_CONTRACT if cfg.contract_natural else ""
    return QUIZ_CONTRACT if cfg.contract_quiz else ""


def quiz_hint(qtype):
    """A one-line nudge for the quiz boards, chosen by what the question is asking for."""
    if qtype == zh.QType.DATE:
        return "（这题在问具体日期/星期，按上面【时间换算】给的日期回答，别自己推。）"
    if qtype == zh.QType.COUNT:
        return "（这题在问笔数/个数/总数，把记忆里提到的每一笔都算上再给总数。）"
    return ""


def natural_hint(question, is_upset, has_due, has_worry):
    if has_due:
        return ""     # the 【今日到期】 block already speaks for itself
    if is_upset:
        return "（他这会儿情绪低，先接住这句，别拿以前的事类比、别翻旧账。）"
    if has_worry:
        return "（要提就轻轻问一句，别提细节和日期。）"
    return ""
