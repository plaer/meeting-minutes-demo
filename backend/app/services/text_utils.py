"""文本工具：归一化、偏移换算、分句、时间表述解析。

两个必须讲清的点：

1. **偏移单位**。Python 的字符串下标是「码点」，JS 的 `slice` 是「UTF-16 码元」。
   含 emoji（如 🙂，占 2 个码元）时两者会错位，所以入库与出参一律先转成
   UTF-16 偏移，前端不做二次换算。
2. **归一化**。全角标点、空格、大小写差异会让「原文精确定位」失败，所以
   匹配前先做 NFKC + 标点折叠，并把归一化后的下标映射回原文，避免高亮偏位。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

_PUNCT_FOLD = {
    "，": ",", "。": ".", "；": ";", "：": ":", "！": "!", "？": "?",
    "（": "(", "）": ")", "【": "[", "】": "]", "《": "<", "》": ">",
    "“": '"', "”": '"', "‘": "'", "’": "'", "、": ",", "—": "-", "–": "-",
    "～": "~", "…": ".", "\u3000": " ",
}


def _fold_char(ch: str) -> str:
    normalized = unicodedata.normalize("NFKC", ch)
    folded = "".join(_PUNCT_FOLD.get(c, c) for c in normalized)
    return folded.lower() if folded.isascii() else folded


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """归一化文本，并返回「归一化下标 → 原文下标」的映射。"""
    chars: list[str] = []
    mapping: list[int] = []
    for index, ch in enumerate(text):
        for folded in _fold_char(ch):
            if folded.isspace():
                continue
            chars.append(folded)
            mapping.append(index)
    return "".join(chars), mapping


def normalize(text: str) -> str:
    return normalize_with_map(text)[0]


def utf16_offset(text: str, codepoint_offset: int) -> int:
    """把码点偏移换成 UTF-16 码元偏移，供前端直接 slice。"""
    offset = max(0, min(codepoint_offset, len(text)))
    return len(text[:offset].encode("utf-16-le")) // 2


def slice_by_offsets(text: str, start: int, end: int) -> str:
    """按码点偏移安全切片（越界时收敛到边界）。"""
    start = max(0, min(start, len(text)))
    end = max(start, min(end, len(text)))
    return text[start:end]


@dataclass
class Sentence:
    text: str
    start: int  # 码点
    end: int


_SENTENCE_SPLIT = re.compile(r"[。！？!?；;\n\r]+")


def split_sentences(text: str, max_len: int = 160) -> list[Sentence]:
    """按句末标点与换行切句，保留每句在原文里的码点区间。

    超长句按 `max_len` 再切一刀，避免一条证据横跨整段导致高亮难看；
    极短的碎片（<3 字，如单独的「好」）并入上一句。
    """
    sentences: list[Sentence] = []
    cursor = 0
    for match in _SENTENCE_SPLIT.finditer(text):
        piece = text[cursor : match.start()]
        _emit(sentences, piece, cursor, max_len)
        cursor = match.end()
    if cursor < len(text):
        _emit(sentences, text[cursor:], cursor, max_len)
    return sentences


def _emit(out: list[Sentence], piece: str, base: int, max_len: int) -> None:
    stripped_len = len(piece.strip())
    if stripped_len == 0:
        return
    lead = len(piece) - len(piece.lstrip())
    content = piece.strip()
    start = base + lead
    if stripped_len < 3 and out:
        prev = out[-1]
        out[-1] = Sentence(text=prev.text + piece, start=prev.start, end=start + len(content))
        return
    while len(content) > max_len:
        out.append(Sentence(text=content[:max_len], start=start, end=start + max_len))
        start += max_len
        content = content[max_len:]
    out.append(Sentence(text=content, start=start, end=start + len(content)))


_CJK = re.compile(r"[\u4e00-\u9fff]")


def estimate_tokens(text: str) -> int:
    """粗估 token：中文按 1 字 1 token，其余按 4 字符 1 token。"""
    cjk = len(_CJK.findall(text))
    return int(cjk + (len(text) - cjk) / 4)


def truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit] + f"…（已截断，共 {len(text)} 字）"


# ---------------------------------------------------------------- 时间表述

_CN_DIGIT = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9, "十": 10, "零": 0, "〇": 0}
_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "七": 6}


def _cn_number(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    if token in _CN_DIGIT:
        return _CN_DIGIT[token]
    if token.startswith("十") and len(token) == 2:
        return 10 + _CN_DIGIT.get(token[1], 0)
    if len(token) == 2 and token[0] == "二" and token[1] == "十":
        return 20
    return None


@dataclass
class DueParse:
    iso_date: str
    expression: str
    estimated: bool


# 这些说法指向「某个模糊的未来」，能定位到原文，但不能当具体截止日
_VAGUE_TIME = re.compile(
    r"(一会儿|待会儿|回头|之后|以后|尽快|尽早|有空|稍后|晚点|到时候|到时|看情况|再说|另行|暂定|"
    r"前一天|头一天|前两天|过几天)"
)


def is_vague_time(expression: str) -> bool:
    """是否只是模糊时间表述（如「一会儿」「回头」「下周」），不能算明确截止时间。

    注意：带具体星期几（「下周三」）不算模糊，那种能推算出 ISO 日期；
    只给周次（「下周」「本周内」）或指代另一个事件（「答辩前一天」）才算。
    """
    text = (expression or "").strip()
    if not text:
        return False
    if re.search(r"(周|星期|礼拜)[一二三四五六日天七]", text):
        return False
    if _VAGUE_TIME.search(text):
        return True
    return bool(re.fullmatch(r"(下周|下星期|下礼拜|本周|这周|本星期|下周内|本周内|这周内)", text))


def parse_due(expression: str, base: date) -> DueParse | None:
    """把截止时间表述解析成 ISO 日期。

    - 绝对日期（2026-11-30 / 11月30日 / 11-30）→ 直接解析；
    - 相对日期（下周三 / 本周五 / 三天后 / 月底）→ 按会议日期推算，`estimated=True`。
    """
    raw = expression.strip()
    if not raw:
        return None

    match = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", raw)
    if match:
        return _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)), raw, False)

    match = re.search(r"(\d{1,2})[-/月](\d{1,2})", raw)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        year = base.year + (1 if month < base.month else 0)
        return _safe_date(year, month, day, raw, False)

    offset_days = {
        "今天": 0, "今日": 0, "明天": 1, "明日": 1, "后天": 2, "大后天": 3, "昨天": -1,
    }
    for word, delta in offset_days.items():
        if word in raw:
            return DueParse((base + timedelta(days=delta)).isoformat(), raw, True)

    match = re.search(r"([一二三四五六七八九十0-9]+)\s*(天|日|周|个工作日)\s*(后|之后|以后|内)?", raw)
    if match and match.group(3):
        amount = _cn_number(match.group(1))
        if amount is not None:
            days = amount * 7 if match.group(2) == "周" else amount
            return DueParse((base + timedelta(days=days)).isoformat(), raw, True)

    # 「本周五 / 这周五」= 本周；「下周三」= 下一周；「下下周三」= 再下一周。
    # 早先这里写成 `1 + 下 的个数`，导致所有「下周 X」都多算一周，是必修的坑。
    match = re.search(r"(下+)?(?:个)?(?:周|星期|礼拜)([一二三四五六日天七])", raw)
    if match:
        prefix = match.group(1) or ""
        target = _WEEKDAY[match.group(2)]
        weeks = prefix.count("下")
        monday = base - timedelta(days=base.weekday())
        target_date = monday + timedelta(days=7 * weeks + target)
        # 「本周 X」但 X 已经过了：顺延到下周，并标推算，避免给出一个过去的截止日
        if weeks == 0 and target_date < base:
            target_date += timedelta(days=7)
        return DueParse(target_date.isoformat(), raw, True)

    if "月底" in raw or "月末" in raw:
        next_month = (base.replace(day=1) + timedelta(days=32)).replace(day=1)
        return DueParse((next_month - timedelta(days=1)).isoformat(), raw, True)

    match = re.search(r"(下个?月)([一二三四五六七八九十0-9]+)[日号]", raw)
    if match:
        month = base.month + 1 if base.month < 12 else 1
        year = base.year if base.month < 12 else base.year + 1
        day = _cn_number(match.group(2))
        if day:
            return _safe_date(year, month, day, raw, True)
        return None

    match = re.search(r"(\d{1,2})[点:：](\d{2})", raw)
    if match:
        return DueParse(base.isoformat(), raw, True)

    return None


def _safe_date(year: int, month: int, day: int, raw: str, estimated: bool) -> DueParse | None:
    try:
        return DueParse(date(year, month, day).isoformat(), raw, estimated)
    except ValueError:
        return None
