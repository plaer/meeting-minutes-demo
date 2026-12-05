"""摘要质量控制：事实校验、缺项补齐、分块合并。

模型给的摘要通常读着顺，但有两个真实问题：
1. **会编**：把原文没有的数字、日期、人名写进摘要（摘要没有 evidence 字段，
   没人能一条条核对，最容易漏过去）；
2. **不全**：长会议分块抽取时只留了「最长的一段摘要」，其余段落的结论根本没进摘要。

这一层不重新调模型（不额外烧 token），只做确定性处理：
- 数字 / 日期在原文或条目里找不到 → 删掉含它的那一句，并给出告警；
- 摘要漏掉某条已定结论 → 补一句「另：…」，长度不够就明确告知没有补；
- 多段摘要按顺序裁成一句句，去重后拼到字数上限，而不是丢掉整段。
"""

from __future__ import annotations

import difflib
import logging
import re

from app.services import text_utils

logger = logging.getLogger("app.summary")

MIN_SUMMARY_CHARS = 150
MAX_SUMMARY_CHARS = 480
MIN_COVER_RATIO = 0.15  # 结论正文与摘要的最长公共片段占结论长度的比例


def char_budget(content: str, item_count: int = 0) -> int:
    """按原文长度和条目数量给摘要留字数，而不是所有会议都卡 150 字。

    600 字以内按短会处理，固定 150 字；之后原文每多 8 个字加 1 字。
    条目特别多时再补一点，避免「结论都抽出来了，摘要却塞不下」。
    """
    chars = len(re.sub(r"\s+", "", content or ""))
    budget = MIN_SUMMARY_CHARS + max(0, chars - 600) // 8
    if item_count > 8:
        budget += min(60, (item_count - 8) * 5)
    return max(MIN_SUMMARY_CHARS, min(MAX_SUMMARY_CHARS, budget))

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_DATE_RE = re.compile(r"\d+\s*月\s*\d+\s*[日号]|\d+\s*/\s*\d+|周[一二三四五六日天]")

# 中文数量词：摘要写「一个人」、原文写「1 个人」时不该判成编造
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_UNIT_CHARS = "个位条项人份次天周年月元万千百%家场页轮版倍"
_CN_COUNT_RE = re.compile(rf"([一二两三四五六七八九十]{{1,3}})(?=[{_UNIT_CHARS}])")


def compose(
    model_summary: str,
    items: list[dict],
    *,
    content: str,
    participants: list[str],
    limit: int | None = None,
) -> tuple[str, list[str]]:
    """把模型摘要变成「可用摘要」：先校验，再补漏，最后兜底。"""
    warnings: list[str] = []
    budget = limit or char_budget(content, len(items))
    summary = _clean(model_summary)
    if not summary:
        return _trim(_fallback(items), budget), ["模型没有给出摘要，已按结论 / 议题 / 行动项自动生成"]

    allowed = _allowed_tokens(items, content, participants)
    clauses = _split_clauses(summary)
    kept: list[str] = []
    dropped: list[str] = []
    for clause in clauses:
        bad = [token for token in _fact_tokens(clause) if token not in allowed]
        if bad:
            dropped.append(clause)
            continue
        kept.append(clause)

    if dropped:
        bad_tokens = {
            token
            for clause in dropped
            for token in _fact_tokens(clause)
            if token not in allowed
        }
        sample = "、".join(sorted(bad_tokens))[:40]
        head = dropped[0][:24]
        warnings.append(f"摘要里有 {len(dropped)} 句在原文中找不到依据（涉及 {sample}），已删除：「{head}」")

    if not kept:
        return _trim(_fallback(items), budget), warnings + ["摘要全部句子都缺原文依据，已改为按条目生成"]

    summary = _join(kept)

    # 结论覆盖：摘要没提到的结论补一句，避免「摘要只讲了一半」
    decisions = [item for item in items if item.get("item_type") == "decision"]
    appended = 0
    for decision in decisions:
        text = (decision.get("text") or "").strip()
        if not text or _covered(text, summary):
            continue
        room = budget - len(summary) - 4  # 「；另：」占 4 字
        if room <= 10:
            warnings.append(f"摘要已达 {budget} 字上限，还有 {len(decisions) - appended} 条结论未写进摘要")
            break
        snippet = text if len(text) <= min(50, room) else text[: min(50, room) - 1] + "…"
        candidate = f"{summary}；另：{snippet}"
        if len(candidate) > budget:
            warnings.append(f"摘要已达 {budget} 字上限，还有 {len(decisions) - appended} 条结论未写进摘要")
            break
        summary = candidate
        appended += 1

    # 完整性兜底：整句被删后可能只剩结论，待确认 / 行动项数量补回来
    summary = _ensure_item_coverage(summary, items, warnings, budget)

    summary = _trim(summary, budget)
    return summary, warnings


def merge_chunk_summaries(parts: list[str], *, budget: int | None = None) -> str:
    """多段摘要合并：按顺序保留每段的不同要点，而不是只取最长的一段。"""
    budget = budget or MIN_SUMMARY_CHARS
    clauses: list[str] = []
    seen: set[str] = set()
    for part in parts:
        for clause in _split_clauses(part or ""):
            key = text_utils.normalize(clause)[:12]
            if not key or key in seen:
                continue
            seen.add(key)
            clauses.append(clause)
    if not clauses:
        return ""
    merged = ""
    for clause in clauses:
        candidate = clause if not merged else f"{merged}；{clause}"
        if len(candidate) > budget:
            break
        merged = candidate
    return merged


def _ensure_item_coverage(summary: str, items: list[dict], warnings: list[str], limit: int) -> str:
    """摘要被删句后只剩结论时，把议题 / 行动项数量补回来，别让人以为会议没留尾巴。"""
    tail: list[str] = []
    issues = [item for item in items if item.get("item_type") == "open_issue"]
    actions = [item for item in items if item.get("item_type") == "action"]
    if issues and not re.search(r"待确认|待定|未定|议题|待议", summary):
        tail.append(f"待确认 {len(issues)} 项")
    if actions and not re.search(r"行动|待办|下一步|跟进", summary):
        incomplete = sum(
            1
            for item in actions
            if item.get("owner_status") != "明确" or item.get("due_status") != "明确"
        )
        note = f"（{incomplete} 项待补负责人或时间）" if incomplete else ""
        tail.append(f"行动项 {len(actions)} 项{note}")
    if not tail:
        return summary
    candidate = f"{summary}；" + "，".join(tail)
    if len(candidate) > limit:
        warnings.append(f"摘要已达 {limit} 字上限，未能补上「{'，'.join(tail)}」")
        return summary
    return candidate


def _fallback(items: list[dict]) -> str:
    """兜底摘要：只用已经过校验的条目，句句有出处。"""
    decisions = [item["text"].strip() for item in items if item.get("item_type") == "decision" and item.get("text")]
    issues = [item["text"].strip() for item in items if item.get("item_type") == "open_issue" and item.get("text")]
    actions = [item for item in items if item.get("item_type") == "action" and item.get("text")]
    if not items:
        return "本次会议没有抽取到结论、议题或行动项，请结合原文查看。"

    parts: list[str] = []
    if decisions:
        head = "；".join(_short(text, 30) for text in decisions[:2])
        parts.append(f"已确定 {len(decisions)} 项：{head}")
    else:
        parts.append("本次未形成已确定结论")
    if issues:
        parts.append(f"待确认 {len(issues)} 项：{_short(issues[0], 30)}")

    incomplete = sum(
        1
        for item in actions
        if item.get("owner_status") != "明确" or item.get("due_status") != "明确"
    )
    if actions:
        head = _short(actions[0]["text"], 26)
        tail = f"（{incomplete} 项待补负责人或时间）" if incomplete else ""
        parts.append(f"行动项 {len(actions)} 项，先做：{head}{tail}")
    else:
        parts.append("没有需要跟进的行动项")

    return _collapse("。".join(parts)) + "。"


def _allowed_tokens(items: list[dict], content: str, participants: list[str]) -> set[str]:
    """允许出现在摘要里的数字 / 日期：原文里有的，或条目本身就带的。"""
    sources = [content]
    for item in items:
        sources.extend(
            str(item.get(key) or "")
            for key in ("text", "note", "due", "due_date")
        )
    tokens: set[str] = set()
    counts = {str(len([i for i in items if i.get("item_type") == kind])) for kind in ("decision", "open_issue", "action")}
    tokens.update(counts)
    # 「0 项待补」「1 项待补」这类派生计数也是真实统计，不该被判成编造
    incomplete = sum(
        1
        for item in items
        if item.get("item_type") == "action"
        and (item.get("owner_status") != "明确" or item.get("due_status") != "明确")
    )
    tokens.add(str(incomplete))
    if participants:
        tokens.add(str(len(participants)))
    joined = "\n".join(sources)
    tokens.update(_NUMBER_RE.findall(joined))
    tokens.update(_DATE_RE.findall(joined))
    tokens.update(str(_cn_count_to_int(token)) for token in _CN_COUNT_RE.findall(joined))
    return tokens


def _fact_tokens(text: str) -> list[str]:
    tokens = _NUMBER_RE.findall(text)
    tokens.extend(token for token in _DATE_RE.findall(text))
    tokens.extend(str(_cn_count_to_int(token)) for token in _CN_COUNT_RE.findall(text))
    return tokens


def _cn_count_to_int(token: str) -> int:
    """把「三」「十五」「二十」这类数量词换算成阿拉伯数字。"""
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    value = 0
    for char in token:
        value = value * 10 + _CN_DIGITS.get(char, 0)
    return value


def _covered(text: str, summary: str) -> bool:
    left = text_utils.normalize(text)
    right = text_utils.normalize(summary)
    if not left or not right:
        return False
    match = difflib.SequenceMatcher(None, left, right).find_longest_match(0, len(left), 0, len(right))
    return match.size / len(left) >= MIN_COVER_RATIO


def _split_clauses(text: str) -> list[str]:
    raw = re.split(r"[；;。！!\n]+", text or "")
    return [clause.strip(" ，,、\t") for clause in raw if clause.strip(" ，,、\t")]


def _join(clauses: list[str]) -> str:
    return "；".join(clause.rstrip("。；") for clause in clauses)


def _trim(summary: str, limit: int = MIN_SUMMARY_CHARS) -> str:
    summary = summary.strip()
    if len(summary) <= limit:
        return summary
    return summary[: limit - 1].rstrip("；，, ") + "…"


def _clean(text: str) -> str:
    text = _collapse(text)
    return text.strip(" 。；")


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _short(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"
