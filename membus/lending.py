"""Extract source-backed outgoing loan principals from the visible user turns."""
import re
from dataclasses import dataclass
from decimal import Decimal

from .calendar_cn import parse_dt
from .zh import normalize


_NUM = r"(?:\d+(?:\.\d{1,2})?|[零〇一二两三四五六七八九十百千]+)"
_AMOUNT = rf"(?P<amount>{_NUM})(?![\d.]|,\d{{3}})(?:块钱|元钱|块|元)?"
_PERSON = r"(?P<person>[\u4e00-\u9fff]{1,5}?|[A-Za-z]{2,20})"
_OUT = re.compile(rf"(?:^|[,。!！?？;；\n]|今天|昨天|前天)(?:我)(?:又|再|另外)?借给(?:了)?{_PERSON}{_AMOUNT}")
_BORROWED_FROM_USER = re.compile(rf"(?:向|找|跟|问)我借(?:走了|了){_AMOUNT}")
_PRONOUN = re.compile(rf"我(?:又|另外)?借了(?:他|她){_AMOUNT}")
_ASK = re.compile(r"(?:向|找|跟|问)我借")
_TRANSFER = re.compile(r"我(?:已经|就|当时)?(?:把钱)?(?:转过去|转给[他她]|打过去|转账)(?:了)")
_SHORT = re.compile(rf"(?:还差|差|缺){_AMOUNT}")
_OBJECT_UNIT = re.compile(r"(?:钱)?(?:的)?(?:本|册|斤|公斤|页|张|天|人|盒|米|件|台|个|套|万|百万元|块(?:板|砖)|砖|软木|石头|毛|角)")
_NAME_HEAD = re.compile(
    r"(?:^|[,。!！?？;；\n])\s*(?:今天|昨天|前天|还有|对了)?"
    rf"{_PERSON}(?=这(?:个)?(?:月|周)|今天|刚(?:刚)?(?:发|来|说)|来|要|在|向我借|找我借|跟我借|问我借)")
_NON_PERSON = {"我", "她", "他", "你", "有人", "别人", "对方", "同事", "朋友", "钱", "我妈说", "然后"}
_UNCERTAIN = re.compile(r"如果|假如|假设|要是|打算|计划|准备借|可以借|想借|会借|梦见|梦到|没(?:有)?借|不(?:再|会)?借|没转|未转|借给过吗|没有转|元左右|块左右|大概|大约|还没转|美元|港元|欧元|日元|美金|港币|外币")
_CORRECTION = re.compile(r"记错|说错|写错|更正|其实是|改成|不是.{0,15}是")
_TIME_FILTER = re.compile(r"(?:上|本|这)(?:个月|月|周|星期|季度|年)|去年|今年|昨天|前天|今天|本季|这季度|最近\d|近[一二三四五六七八九\d]|[一二三四五六七八九十\d]+[月年周]|\d+[-/]\d+|截止|截至|以来|之前|之后")
_AGG = re.compile(r"一共|总共|合计|累计|加起来|总额|最小|最大|第[一二三四五六七八九十\d]+笔|哪几笔|几笔|几回")
_OUT_QUESTION = re.compile(r"我.{0,8}借(?:出去|给别人|钱给人)|借出去")
_OTHER_SCOPE = re.compile(r"垫|我欠|欠别人|向别人借|我借进|归还|还清|未还|没还|已还|还欠|未收|收回|利息|余额|两边|净额|还剩")


def principal_query(question):
    q = normalize(question)
    return bool(_OUT_QUESTION.search(q) and _AGG.search(q) and
                not _OTHER_SCOPE.search(q) and not _TIME_FILTER.search(q) and
                not re.search(r"书|几本|东西|几件|页数|换算|币|美元|利率|给(?:他|她)的|借给(?!别人|他人|谁|人家)|借出去.{0,3}(?:给|的.{1,3}那)", q))


def amount_value(text):
    if text[0].isdigit():
        return Decimal(text)
    digits = "零一二三四五六七八九"
    text = text.replace("两", "二").replace("〇", "零")
    if re.fullmatch(r"[零一二三四五六七八九]+", text):
        return Decimal(digits.index(text)) if len(text) == 1 else None
    # Monetary colloquial 一百二 = 120, while 一百零二 = 102.
    match = re.fullmatch(r"(?:([一二三四五六七八九])千)?(?:([一二三四五六七八九])百)?(零)?(?:([一二三四五六七八九]?)十)?(零)?([一二三四五六七八九])?", text)
    if not match:
        return None
    thousands, hundreds, zero, tens, zero_tail, units = match.groups()
    value = (digits.index(thousands) * 1000 if thousands else 0) + (digits.index(hundreds) * 100 if hundreds else 0)
    if tens is not None:
        value += (digits.index(tens) if tens else 1) * 10
    if units:
        multiplier = (10 if hundreds else 100) if (hundreds or thousands) and tens is None and not (zero or zero_tail) else 1
        value += digits.index(units) * multiplier
    return Decimal(value)


@dataclass(frozen=True)
class Loan:
    person: str
    amount: Decimal
    turn: int
    day: str
    quote: str


def _source(turn):
    raw = (turn.get("user") or "").strip()
    text = normalize(raw)
    if len(raw) > 160 or _UNCERTAIN.search(text) or "?" in text or _CORRECTION.search(text):
        return None
    if re.search(r"[「『“\"]|(?:^|[,。!！?？;；\n])[^,。!！?？;；\n]{1,7}说[,:]我(?:又|再)?借", text):
        return None
    matches = [m for pattern in (_OUT, _BORROWED_FROM_USER, _PRONOUN) for m in pattern.finditer(text)]
    if len(matches) > 1:
        return None
    match = matches[0] if matches else None
    if match is None and _ASK.search(text) and _TRANSFER.search(text):
        match = _SHORT.search(text)
    if not match or _OBJECT_UNIT.match(text[match.end():]):
        return None
    if re.search(r"明天|后天|下周|下个?月|准备|打算", text[:match.start()]):
        return None
    if re.search(r"(?:明天|后天|下周|下个?月|准备|打算|要|会)(?:我)?(?:再|又)?(?:借给|借|向我借|找我借)", text):
        return None
    if match.group().endswith("块") and re.match(r"[\u4e00-\u9fff]", text[match.end():]) and not text[match.end():].startswith(("说", "交", "应急", "钱", "周转", "买", "用")):
        return None
    person = match.groupdict().get("person")
    if not person:
        names = {m["person"] for m in _NAME_HEAD.finditer(text[:match.end() + 12])}
        if len(names) != 1:
            return None
        person = names.pop()
    if person in _NON_PERSON or person.startswith(("我", "他", "她", "你")):
        return None
    if match.re is _PRONOUN and not re.search(r"(?:还我|欠我)", text[match.end():]):
        return None
    # If the transfer is not explicit, a bare number needs a money context.
    if not match.group().endswith(("块", "元", "钱")) and not re.search(r"钱|款|费|欠|还我|本金|我转", text):
        return None
    value = amount_value(match["amount"])
    when = parse_dt(turn.get("time"))
    if value is None or value <= 0 or when is None:
        return None
    return Loan(person, value, turn["turn"], when.date().isoformat(), raw)


def principal_evidence(turns):
    loans, observed = [], set()
    for t in turns:
        text = normalize(t.get("user") or "")
        # A correction can change an earlier principal. Abstain when its exact
        # transaction cannot be established from this prefix.
        if (_CORRECTION.search(text) and re.search(r"借|本金|那笔|金额|块钱|元钱|[\d十百千万]元", text)
                and ("借" in text or any(x.person in text for x in loans))):
            return "", []
        if "借" not in text:
            continue
        loan = _source(t)
        if not loan:
            continue
        key = (loan.person, loan.amount)
        if key in observed and not re.search(r"又借|再次借|另外(?:又)?借|第二次", text):
            if re.search(r"上次|之前|说过|前次|还记得|那笔|那次", text):
                continue
            return "", []  # identical amounts can describe two different loans
        loans.append(loan)
        observed.add(key)
    if not 2 <= len(loans) <= 6:
        return "", []
    loans.sort(key=lambda loan: (loan.day, loan.turn))
    lines = ["【有用户原话的出借本金】"]
    for x in loans:
        lines.append(f"[第{x.turn}轮] 记录日期 {x.day} · 借给{x.person} {x.amount}元。用户原话「{x.quote}」")
    total = sum(x.amount for x in loans)
    lines.append(f"以上{len(loans)}笔已确认的出借本金小计 {total} 元。")
    return "\n".join(lines), [x.turn for x in loans]
