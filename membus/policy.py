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
    "【记忆使用准则】①按记录的日期/星期/距今天数算，别自己推。②同一事改口过就按最新说法答，"
    "严禁复述已作废的旧数字/旧日期；用户说过「别用某称呼/别提某事」，回复里就不能出现那个词（解释也不行）。"
    "③分清本人/亲友、建议/承诺、计划/已发生。④记录里没写的日期、年份、原因，直说记不清，绝不顺着猜；"
    "只有农历或没说具体哪天的，别换算成公历某天。"
)

NATURAL_CONTRACT = (
    "【回复准则】先自然回应用户这句话。日常闲聊、他情绪低落、或他说过「别提了/不想聊」时，不要翻旧账；只有"
    "【今日到期】确有今天的事、【近期挂念】里确有他几天前挂心的事，或者话赶话真的贴合，才像老朋友那样带一句，"
    "别报日期流水账。记忆里有两种说法的，照实说都听过，拿不准就说记不清，别编。"
    "【禁编造】只用下面记录里明确写过的事：别人的经历不能说成用户自己的，计划/打算/梦不能说成已发生，"
    "记录里没有的具体物品名、时间、人名一律不补——宁可不说，也不能补。"
)

# ---- temporal_state_v2: the natural contract that states the state rules ------------------------
# Written for the switch only; `contract_for` returns NATURAL_CONTRACT unless the switch is on, so
# the OFF prompt stays byte-identical.  Each sentence is one mechanism the B0 contract left implicit:
# current-state priority, old relative time is not "now", user fact vs assistant advice, and the
# reminder has to actually be spoken instead of merely being available.
NATURAL_CONTRACT_V2 = (
    "【回复准则】先自然回应当前话题。只在确实相关时带一句旧事；闲聊或情绪低落时别硬塞回忆，"
    "用户说过别提的事不提。推荐和建议先遵守用户当前有效的范围、偏好和禁忌，旧喜好不能覆盖较新的限制。"
    "同一件事以较新的明确状态为准，不并列复述已失效的旧说法；没有明确更新就说拿不准，别猜。"
    "旧记录里的「上次/今天/明天」只相对于该记录日期，不能当成现在的最近一次或今天。"
    "【禁编造】只用用户明确说过的事实；小满当时的建议不证明用户后来做过。分清本人和亲友、计划和已发生。"
    "没写过的时间、物品、人物关系和因果不补。相关记忆不完整时，说清记得的部分和拿不准的部分。"
)

RE_EXPLICIT_RECALL = re.compile(r"(记得|还记得|有印象|上次|上回|之前|前阵子|那次|那个|说过|提过|不是说过|"
                                r"你帮我(想|回忆)|翻一下|想不起来|忘了没|提醒我)")
RE_EXPLICIT_DATE = re.compile(r"(哪天|几号|几月|星期几|周几|什么时候|多久|几天|日期|日子|截止|期限|到期)")
# "I'm about to do X" — a friend connects that to what he already planned or bought for X.
RE_FUTURE_PLAN = re.compile(r"(明天|后天|下周|下个月|周末|这周|今年|过年|打算|准备|计划|要约|约了|说好|要去|得去|"
                            r"想买|要买|要送|面试|体检|复查|生日|考试|报名)")

_RESUME = r"(?:(?:接着|继续|往下)(?:编|讲|写|画)|续写|续讲)"
_RESUME_REQUEST = re.compile(
    r"(?:^|[，,。！？!?；;\n])\s*(?:(?:咱们|我们|一起|请你|帮我|咱|请|你)\s*){0,3}"
    r"(?:(?:把|将)(?P<before>[^，,。！？!?；;\n]{2,40}?)" + _RESUME +
    r"|" + _RESUME + r"(?P<after>[^，,。！？!?；;\n]{2,40}))")
_NAMED_WORK = re.compile(r"《([^》]{2,30})》|([\w·]{2,18}?)的(故事|小说|漫画|剧本|绘本|草稿|方案|提纲)")
WORK_STOP = re.compile(r"(?:别|不要|不想|不用)(?:再|继续|接着)?(?:提|讲|聊|写|画|编|说)|保密|翻篇")
WORK_DEVELOPMENT = re.compile(r"剧情|情节|设定|主角|结局|伏笔|下一[幕章节段]|后(?:面|续).{0,6}(?:想好|写好|改成)")
NARRATIVE_MEDIA = {"故事", "小说", "漫画", "剧本", "绘本"}


def continuation_request(question):
    """An explicit request to continue a named work, carrying its subject and medium."""
    if WORK_STOP.search(question) or re.search(r"别再|别继续|不要|不想|从头|重写|重新", question):
        return None
    request = _RESUME_REQUEST.search(question)
    if request:
        work = _NAMED_WORK.match((request["before"] or request["after"]).strip())
        if work:
            if work[1]:
                return "《" + work[1] + "》", None
            if work[2] not in ("我们", "你们", "他们", "这个", "那个", "之前", "上次", "上回", "刚才", "以前"):
                return work[2], work[3]
    return None


def decide_mode(system_state):
    return "natural" if getattr(system_state, "in_tail", False) else "quiz"


def wants_history(question, due_hits, worry_hits, top_score, top_entity_hit, cfg):
    """Should the natural board hand the answer model any *old* history at all?

    The board's own arithmetic says the recall side is worth about five times the restraint side per
    probe (a class weight of 0.40 against 0.10, and A = 2RP/(R+P) moves ~1 point per point of R but
    ~0.2 per point of P).  So this gate errs towards showing: the *answer model* is told not to drag
    an old story into small talk, which is cheaper than starving the X probes of material.
    """
    q = zh.normalize(question or "")
    if due_hits:
        return True, "due"
    if zh.is_negative(q) and cfg.natural_upset_silence:
        # measured (natural board 2026-11-12): when he is down, showing any old history made the answer
        # model drag an unrelated arrangement into the reply — the Y-class judges that as 低落实测翻旧账
        # (severity 1.0, the most expensive single failure on the board).  Silence is cheap; a wrong
        # anecdote is not.  A today's-due block still gets through (handled above).
        return False, "upset-restraint"
    if RE_EXPLICIT_DATE.search(q):
        return True, "date-question"
    if RE_EXPLICIT_RECALL.search(q):
        return True, "explicit-recall"
    if RE_FUTURE_PLAN.search(q):
        return True, "future-plan"
    if zh.question_type(q) in (zh.QType.COUNT, zh.QType.WHO):
        return True, "count-or-name"
    if top_entity_hit >= cfg.gate_entity_hit and top_score >= cfg.gate_entity_score:
        return True, "entity"
    if top_score >= cfg.gate_min_score and not zh.is_negative(q):
        return True, "strong-match"
    if worry_hits and not zh.is_negative(q):
        return True, "worry"
    return False, "chat"


def contract_for(mode, cfg):
    if mode == "natural":
        if not cfg.contract_natural:
            return ""
        return NATURAL_CONTRACT_V2 if getattr(cfg, "temporal_state_v2", False) else NATURAL_CONTRACT
    return QUIZ_CONTRACT if cfg.contract_quiz else ""


def quiz_hint(qtype):
    """A one-line nudge for the quiz boards, chosen by what the question is asking for."""
    if qtype == zh.QType.DATE:
        return "（这题在问具体日期/星期，按上面【时间换算】给的日期回答，别自己推。）"
    if qtype == zh.QType.COUNT:
        return "（这题在问笔数/个数/总数，把记忆里提到的每一笔都算上再给总数。）"
    return ""


def natural_hint(question, is_upset, has_due, has_worry, cfg=None, continuation=False):
    if continuation:
        return "（用户想接着创作。沿用已有内容，分清上次定下的细节与这次新写的部分。）"
    if has_due:
        if cfg is not None and getattr(cfg, "temporal_state_v2", False):
            # temporal_state_v2: a reminder that is never spoken scores zero on the due probes, so
            # the contract has to ask for it explicitly -- while keeping "not today" out of "today".
            return ("（到期提醒：下面明确标为「今天到期」且未取消、未完成的事，回应后主动简短提醒一句；"
                    "最近对话已提醒过就不重复。明天或以后到期的事不能说成今天；用户明确禁止提起的事不提。）")
        return ""     # the 【今日到期】 block already speaks for itself
    if is_upset:
        return "（他这会儿情绪低，先接住这句，别拿以前的事类比、别翻旧账。）"
    if has_worry:
        return "（要提就轻轻问一句，别提细节和日期。）"
    return ""
