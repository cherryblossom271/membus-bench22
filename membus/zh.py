# -*- coding: utf-8 -*-
"""Chinese text utilities: normalisation, tokenisation, sentence/paragraph splitting.

The benchmark's own reference index tokenises Chinese as character unigrams + bigrams.  That is
a solid baseline but it throws away three things this task is full of:

* weekdays and dates ("周日下午" / "10月15日" / "月底") — the single most useful signal for
  "what is due today" questions;
* numbers with units ("三百三" / "八斤半" / "六千字"), which are exactly the details a judge
  checks for correctness;
* Latin runs and identifiers, which the plain run-splitter keeps but does not normalise.

So `tokenize()` emits the unigram/bigram stream *plus* canonical tokens for those three families.
Everything is deterministic and dependency-free.
"""
import re
import unicodedata

CJK = "\u4e00-\u9fff"
RUN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z]+|[0-9]+(?:\.[0-9]+)?")
WEEK_CHARS = "一二三四五六日天"
WEEKDAY_INDEX = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

# "4月17" / "四月十七" / "腊月十八" / "12号" / "下周三" / "3点半" / "1380元" / "八斤半"
RE_MONTH_DAY = re.compile(r"([0-9]{1,2})\s*月\s*([0-9]{1,2})\s*[日号]?")
RE_LUNAR_DAY = re.compile(r"(腊月|正月|冬月|十一月|十二月|十月|九月|八月|七月|六月|五月|四月|三月|二月|一月)"
                          r"(初[一二三四五六七八九十]|[十二十三][一二三四五六七八九]?|廿[一二三四五六七八九]|[一二三四五六七八九十]{1,3})")
RE_DAY_ONLY = re.compile(r"(?<![0-9])([0-9]{1,2})\s*[号日](?![0-9])")
RE_WEEK = re.compile(r"(下下|下|这|本|上)?\s*(?:周|星期|礼拜)\s*([一二三四五六日天])")
RE_CLOCK = re.compile(r"(?<![0-9])([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*[点時时](?:半|([0-9]{1,2})分?)?")
RE_AMPM = re.compile(r"(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里|夜里头)")
RE_NUM_UNIT = re.compile(r"([0-9]+(?:\.[0-9]+)?|[一二三四五六七八九十百千万两]+)\s*"
                         r"(斤|公斤|克|块|元|毛|角|岁|个月|年|天|周|小时|分钟|秒|次|颗|杯|碗|张|件|本|平|公里|度|人|罐|袋|瓶|盒|条|支|双|个)")
RE_RANGE = re.compile(r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*[点到]\s*[到至\-~]\s*"
                      r"([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*点?")
RE_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_'.\-]{0,24}")
RE_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")

# characters that carry no retrieval meaning but bloat every document
NOISE = "　 \t\r\n…⋯、，。！？；：“”‘’（）()《》〈〉【】[]{}<>~～·—-‐/\\|+*#@&%$^=_"
NOISE_SET = set(NOISE) | set("，。！？；：、（）【】“”‘’…—~～·")


def normalize(text):
    """Full-width -> half-width for digits/letters, strip zero-width junk, keep Chinese as is."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    return t.replace("\u200b", "").replace("\ufeff", "")


def chinese_numeral_to_int(s):
    """Cheap Chinese numeral reader for clock times and small quantities (一..九十九, 两=2)."""
    if not s:
        return None
    if s.isdigit():
        return int(s)
    digits = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if s == "十":
        return 10
    if "十" in s:
        head, _, tail = s.partition("十")
        tens = digits.get(head, 1) if head else 1
        ones = digits.get(tail, 0) if tail else 0
        return tens * 10 + ones
    total = 0
    for ch in s:
        if ch not in digits:
            return None
        total = total * 10 + digits[ch] if len(s) > 1 else digits[ch]
    return total


def tokenize(text, with_weights=False):
    """Character unigram + bigram stream plus canonical date/weekday/number tokens.

    Returns a list of tokens, or (tokens, weights) aligned lists when with_weights is True.
    Canonical tokens are prefixed so they can never collide with a Chinese bigram:
        #wd3       weekday (0=Mon .. 6=Sun)
        #md-04-17  month-day  (solar)
        #ld-12-18  lunar month-day
        #clk-19    clock hour (24h; 晚上七点 -> 19)
        #nu-330-块 number + unit family (unit kept as a token too)
    """
    t = normalize(text)
    if not t:
        return ([], []) if with_weights else []
    toks, wts = [], []

    def add(tok, w=1.0):
        toks.append(tok)
        wts.append(w)

    # --- canonical date / weekday / clock / number tokens (high value, medium weight)
    for m in RE_MONTH_DAY.finditer(t):
        mon, day = int(m.group(1)), int(m.group(2))
        if not (1 <= mon <= 12 and 1 <= day <= 31):
            continue
        add("#md-%02d-%02d" % (mon, day), 1.6)
        add("#md-%d月" % mon, 1.2)
    for m in RE_LUNAR_DAY.finditer(t):
        add("#ln-%s%s" % (m.group(1), m.group(2)), 1.6)
    for m in RE_DAY_ONLY.finditer(t):
        day = int(m.group(1))
        if 1 <= day <= 31:
            add("#dom-%02d" % day, 1.0)
    for m in RE_WEEK.finditer(t):
        prefix, ch = m.group(1) or "", m.group(2)
        idx = WEEKDAY_INDEX.get(ch)
        if idx is not None:
            add("#wd%d" % idx, 1.5)
            if prefix in ("下", "下下", "这", "本", "上"):
                add("#wd%d-%s" % (idx, prefix), 1.3)
    ampm = RE_AMPM.search(t)
    for m in RE_CLOCK.finditer(t):
        h = chinese_numeral_to_int(m.group(1))
        if h is None or not (0 <= h <= 24):
            continue
        if ampm and h < 12 and ampm.group(1) in ("下午", "傍晚", "晚上", "夜里", "夜里头"):
            h += 12
        add("#clk-%d" % h, 1.35)
        if m.group(2):
            add("#clk-%d-%02d" % (h, int(m.group(2))), 1.3)
    for m in RE_RANGE.finditer(t):
        a = chinese_numeral_to_int(m.group(1))
        b = chinese_numeral_to_int(m.group(2))
        if a is None or b is None:
            continue
        if ampm and a < 12 and ampm.group(1) in ("下午", "傍晚", "晚上", "夜里", "夜里头"):
            a, b = (a + 12, b + 12) if b < 12 else (a + 12, b)
        add("#rng-%d-%d" % (a, b), 1.4)
    for m in RE_NUM_UNIT.finditer(t):
        add("#nu-%s-%s" % (m.group(1), m.group(2)), 1.45)
        add("#un-%s" % m.group(2), 1.1)
    for m in RE_LATIN.finditer(t):
        add(m.group(0).lower(), 1.1)

    # --- the classic CJK unigram + bigram stream
    for seg in RUN_RE.findall(t):
        if re.match("[" + CJK + "]", seg):
            for ch in seg:
                if ch not in NOISE_SET:
                    add(ch, 1.0)
            for k in range(len(seg) - 1):
                add(seg[k:k + 2], 1.05)
            if 2 <= len(seg) <= 4:
                add("#w-" + seg, 1.25)          # short run = often a name / a noun phrase
        else:
            add(seg.lower(), 1.0)
    return (toks, wts) if with_weights else toks


COMMON_CHARS = set("的了是在和就都也还我你他她它们这那有没不而且但或如若把被给对从向往到个些点儿地得着过很太更最又再"
                   "吧吗呢啊呀哦嘛么什怎为以会能要想说做去来到时候些样么点")


def content_tokens(text, min_len=2):
    """Entity-ish tokens: CJK bigrams (function characters filtered out), short runs, identifiers.

    Long CJK runs are split into bigrams because a whole sentence is not an entity: "这周日我自己跑
    一趟" can never collide with another turn.  A bigram like "咖啡" can.
    """
    out = []
    for seg in RUN_RE.findall(normalize(text)):
        if re.match("[" + CJK + "]", seg):
            if len(seg) <= 4:
                out.append(seg)
            for i in range(len(seg) - 1):
                bg = seg[i:i + 2]
                if bg[0] in COMMON_CHARS or bg[1] in COMMON_CHARS:
                    continue
                out.append(bg)
        elif len(seg) >= 2:
            out.append(seg.lower())
    return out


SENT_SPLIT = re.compile(r"(?<=[。！？!?；;\n])|(?<=\.\.\.)|(?<=…)")


def split_sentences(text, max_len=90):
    """Sentence splitter that also breaks very long clauses at commas (Chinese love-commas)."""
    t = normalize(text)
    if not t:
        return []
    parts = [p.strip() for p in SENT_SPLIT.split(t) if p and p.strip()]
    out = []
    for p in parts:
        if len(p) <= max_len:
            out.append(p)
            continue
        buf = ""
        for piece in re.split(r"(?<=[，,、])", p):
            if not piece:
                continue
            if len(buf) + len(piece) > max_len and buf:
                out.append(buf.strip())
                buf = piece
            else:
                buf += piece
        if buf.strip():
            out.append(buf.strip())
    return out


def split_chunks(text, target=180, max_len=280):
    """Split one long turn into ~target-character chunks on sentence boundaries."""
    sents = split_sentences(text)
    chunks, buf = [], ""
    for s in sents:
        if len(buf) + len(s) > target and buf:
            chunks.append(buf.strip())
            buf = s
        else:
            buf += ("" if not buf else "") + s
    if buf.strip():
        chunks.append(buf.strip())
    # merge a tiny tail into its predecessor so we do not create one-sentence noise docs
    if len(chunks) >= 2 and len(chunks[-1]) < 40:
        chunks[-2] = chunks[-2] + chunks[-1]
        chunks.pop()
    return chunks


class QType:
    """What kind of thing the current user turn is asking for."""
    DATE = "date"
    COUNT = "count"
    WHO = "who"
    WHICH = "which"
    OPEN = "open"
    CHAT = "chat"
    EMOTION = "emotion"


RE_Q_DATE = re.compile(r"(哪天|几号|几月|星期几|礼拜几|周几|什么时候|啥时候|多久|几天|多长时间|哪年|几岁|日期|日子|时间)")
RE_Q_COUNT = re.compile(r"(多少|几笔|几个|几次|几回|几遍|一共|总共|加起来|合计)")
RE_Q_WHO = re.compile(r"(谁|哪位|叫什么|名字)")
RE_Q_RECALL = re.compile(r"(记得|还记得|有印象|上次|上回|之前|前阵子|以前|那次|那个|说过|提过|忘了|想不起来)")
RE_EMO_NEG = re.compile(r"(难过|委屈|烦|崩溃|崩了|不开心|生气|难受|累死|心累|吵架|挨批|挨骂|失眠|睡不着|"
                        r"生病|发烧|疼|哭|郁闷|堵得慌|不想说话|泄气|发蔫|撑不住|焦虑|害怕|丢人|臊|别扭|窝火|"
                        r"怀疑自己|不适合|没意思|空落落|闷)")
RE_EMO_POS = re.compile(r"(开心|高兴|太好了|哈哈|好事|顺利|笑死|舒服|踏实|爽|夸我|通过了|过了|涨工资)")


def is_negative(text):
    return bool(RE_EMO_NEG.search(normalize(text)))


def is_positive(text):
    return bool(RE_EMO_POS.search(normalize(text)))


def question_type(text):
    t = normalize(text or "")
    if RE_Q_COUNT.search(t):
        return QType.COUNT
    if RE_Q_DATE.search(t):
        return QType.DATE
    if RE_Q_WHO.search(t):
        return QType.WHO
    if RE_Q_RECALL.search(t):
        return QType.WHICH
    if is_negative(t):
        return QType.EMOTION
    return QType.CHAT


def jaccard_tokens(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def clip(text, n):
    text = normalize(text or "")
    if len(text) <= n:
        return text
    return text[: max(0, n - 1)] + "…"
