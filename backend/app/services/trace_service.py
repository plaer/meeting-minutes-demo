"""溯源：把模型给出的「原文引用」定位回原文区间。

三级匹配，逐级放宽，**每一级都记录命中的方式**，前端据此展示不同颜色的
溯源徽标；三级都失败就明确标 `unresolved`，绝不假装定位成功。

1. `exact`      原文里逐字能找到（最常见，也是我们最希望的）
2. `normalized` 忽略空格、全半角、标点差异后能找到
3. `fuzzy`      相似度 ≥ 阈值（默认 0.85），容忍模型轻微改写
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.core.config import settings
from app.models.minutes import TraceStatus
from app.services import text_utils

logger = logging.getLogger("app.trace")


@dataclass
class TraceHit:
    quote: str
    start: int  # 码点偏移
    end: int
    status: str
    score: float

    def utf16_range(self, content: str) -> tuple[int, int]:
        return (
            text_utils.utf16_offset(content, self.start),
            text_utils.utf16_offset(content, self.end),
        )


def _clean_quote(quote: str) -> str:
    return quote.strip().strip("“”\"'「」『』").strip()


def locate(quote: str, content: str, threshold: float | None = None) -> TraceHit | None:
    """在原文中定位引用片段；返回码点区间。"""
    threshold = settings.fuzzy_threshold if threshold is None else threshold
    cleaned = _clean_quote(quote)
    if not cleaned or not content:
        return None

    index = content.find(cleaned)
    if index >= 0:
        return TraceHit(cleaned, index, index + len(cleaned), TraceStatus.EXACT, 1.0)

    norm_content, mapping = text_utils.normalize_with_map(content)
    norm_quote = text_utils.normalize(cleaned)
    if not norm_quote:
        return None

    norm_index = norm_content.find(norm_quote)
    if norm_index >= 0:
        start = mapping[norm_index]
        end = mapping[norm_index + len(norm_quote) - 1] + 1
        return TraceHit(cleaned, start, end, TraceStatus.NORMALIZED, 1.0)

    # 模糊：先用最长公共子串定锚点，再在锚点附近取若干候选窗口比相似度
    matcher = SequenceMatcher(None, norm_quote, norm_content, autojunk=False)
    block = matcher.find_longest_match(0, len(norm_quote), 0, len(norm_content))
    if block.size == 0:
        return None

    anchor = block.b - block.a
    best: tuple[float, int, int] | None = None
    for ratio_len in (1.0, 1.15, 1.3, 0.85):
        length = max(1, int(len(norm_quote) * ratio_len))
        for shift in (0, -block.a, int(length * 0.15), -int(length * 0.15)):
            start = anchor + shift
            start = max(0, min(start, len(norm_content) - 1))
            window = norm_content[start : start + length]
            score = SequenceMatcher(None, norm_quote, window, autojunk=False).ratio()
            if best is None or score > best[0]:
                best = (score, start, start + len(window))

    if best is None or best[0] < threshold:
        logger.info("溯源未命中：%s（最佳相似度 %.2f）", cleaned[:30], best[0] if best else 0)
        return None

    score, start, end = best
    start_cp = mapping[start]
    end_cp = mapping[min(end, len(mapping) - 1)] + 1
    return TraceHit(cleaned, start_cp, end_cp, TraceStatus.FUZZY, round(score, 4))


def apply(content: str, quote: str) -> dict:
    """给条目用的便捷封装：返回可直接写库的一组字段。"""
    hit = locate(quote, content)
    if hit is None:
        return {
            "evidence_quote": _clean_quote(quote),
            "evidence_start": None,
            "evidence_end": None,
            "trace_status": TraceStatus.UNRESOLVED,
        }
    start, end = hit.utf16_range(content)
    return {
        "evidence_quote": hit.quote,
        "evidence_start": start,
        "evidence_end": end,
        "trace_status": hit.status,
    }
