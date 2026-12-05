"""抽取编排：调用 → 校验 → 归并 → 溯源 → 三态兜底。

入口只有一个 `run()`，返回 `ExtractionOutcome`；写库、加锁、日志由
`minutes_service` 负责，这一层只做「把原文变成合法的条目」。
"""

from __future__ import annotations

import difflib
import logging
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.models.minutes import FieldStatus, ItemType, TraceStatus
from app.schemas.llm import ExtractionResult, LLMDecision, LLMIssue, LLMAction
from app.services import postprocess, summary_service, text_utils, trace_service
from app.services.llm import PROMPT_VERSION
from app.services.llm.client import LLMClient, LLMReply

logger = logging.getLogger("app.extractor")


@dataclass
class ExtractionOutcome:
    summary: str
    items: list[dict]
    warnings: list[str] = field(default_factory=list)
    status: str = "ok"
    prompt_version: str = PROMPT_VERSION
    model: str = ""
    replies: list[LLMReply] = field(default_factory=list)

    @property
    def usage(self) -> dict:
        return {
            "prompt_tokens": sum(reply.prompt_tokens for reply in self.replies),
            "completion_tokens": sum(reply.completion_tokens for reply in self.replies),
            "total_tokens": sum(reply.total_tokens for reply in self.replies),
            "calls": len(self.replies),
        }


def run(*, meeting_id: str, title: str, meeting_date: str, participants: list[str],
        content: str, meeting_day) -> ExtractionOutcome:
    """对一份原文做完整抽取。`meeting_day` 是 `datetime.date`，用于推算相对时间。"""
    client = LLMClient()
    replies: list[LLMReply] = []
    warnings: list[str] = []
    merged = ExtractionResult()
    chunk_summaries: list[str] = []
    chunks = _plan_chunks(content)
    prompt_summary_limit = summary_service.char_budget(content)

    for index, (chunk_text, chunk_meta) in enumerate(chunks, start=1):
        try:
            reply = client.chat_json(
                title=title,
                meeting_date=meeting_date,
                participants=participants,
                content=chunk_text,
                chunk=(index, len(chunks)) if len(chunks) > 1 else None,
                summary_limit=prompt_summary_limit,
            )
        except Exception as exc:  # AppError 也走这里，统一转成「本段失败」
            if len(chunks) == 1:
                raise
            warnings.append(f"第 {index}/{len(chunks)} 段抽取失败：{exc}")
            continue

        if settings.llm_fixture_autosave and reply.meta.get("model") != "mock":
            from app.services import fixtures

            fixtures.save(
                chunk_text,
                reply.data,
                meta={"prompt_version": PROMPT_VERSION, "model": reply.meta.get("model", "")},
            )

        try:
            result = ExtractionResult.model_validate(reply.data)
        except Exception as exc:  # 结构不合法，带着错误再请求一次
            logger.warning("结构校验失败（第 %d 段）：%s，尝试修复重试", index, exc)
            repair = client.chat_json(
                title=title,
                meeting_date=meeting_date,
                participants=participants,
                content=chunk_text,
                chunk=(index, len(chunks)) if len(chunks) > 1 else None,
                repair=True,
                summary_limit=prompt_summary_limit,
            )
            result = ExtractionResult.model_validate(repair.data)
            reply = repair
            warnings.append(f"第 {index} 段输出结构不合法，已自动修复重试")

        replies.append(reply)
        chunk_summaries.append(result.summary)
        _merge_into(merged, result)

    if not replies:
        # 所有分块都失败时绝不能返回「0 条 partial」：那会把上一版纪要覆盖成空。
        raise AppError(
            ErrorCode.LLM_UNAVAILABLE,
            "整场会议的模型抽取都失败了，旧纪要已保留，请稍后重试",
            detail="；".join(warnings[-3:]) or "模型调用全部失败",
            http_status=502,
        )

    items, post_warnings = _build_items(
        merged=merged,
        meeting_id=meeting_id,
        content=content,
        participants=participants,
        meeting_day=meeting_day,
    )
    warnings.extend(post_warnings)

    # 摘要单独过一遍质量控制：按原文长度和条目数分配字数，再合并、校验、补漏
    summary_limit = summary_service.char_budget(content, len(items))
    if len(chunk_summaries) > 1:
        model_summary = summary_service.merge_chunk_summaries(chunk_summaries, budget=summary_limit)
    else:
        model_summary = chunk_summaries[0] if chunk_summaries else merged.summary
    summary, summary_warnings = summary_service.compose(
        model_summary,
        items,
        content=content,
        participants=participants,
        limit=summary_limit,
    )
    warnings.extend(summary_warnings)
    status = "ok" if items else "partial"
    if warnings and items:
        status = "partial"

    return ExtractionOutcome(
        summary=summary,
        items=items,
        warnings=warnings,
        status=status,
        model=replies[0].meta.get("model", "") if replies else "",
        replies=replies,
    )


# ---------------------------------------------------------------- 分块

def _plan_chunks(content: str) -> list[tuple[str, tuple[int, int] | None]]:
    """按 token 预算切块；只有超长文本才会命中。"""
    if text_utils.estimate_tokens(content) <= settings.chunk_tokens:
        return [(content, None)]

    sentences = text_utils.split_sentences(content, max_len=400)
    chunks: list[str] = []
    buffer: list[str] = []
    tokens = 0
    for sentence in sentences:
        cost = text_utils.estimate_tokens(sentence.text)
        if buffer and tokens + cost > settings.chunk_tokens:
            chunks.append("".join(buffer))
            # 用最后一句做重叠，避免跨块的结论被切断
            overlap = buffer[-1] if buffer else ""
            buffer = [overlap] if overlap else []
            tokens = text_utils.estimate_tokens(overlap)
        buffer.append(sentence.text)
        tokens += cost
    if buffer:
        chunks.append("".join(buffer))
    return [(chunk, (index, len(chunks))) for index, chunk in enumerate(chunks, start=1)]


def _merge_into(target: ExtractionResult, source: ExtractionResult) -> None:
    """多段结果归并：条目按归一化文本去重；摘要不在这里挑，交给 summary_service 按段合并。"""
    _merge_list(target.decisions, source.decisions)
    _merge_list(target.open_issues, source.open_issues)
    _merge_list(target.action_items, source.action_items, key=lambda item: item.task)


def _merge_list(target: list, source: list, key=None) -> None:
    seen = {text_utils.normalize(key(item)) if key else text_utils.normalize(item.text) for item in target}
    for item in source:
        token = text_utils.normalize(key(item)) if key else text_utils.normalize(item.text)
        if not token or token in seen:
            continue
        seen.add(token)
        target.append(item)


# ---------------------------------------------------------------- 条目构建

def _build_items(
    *,
    merged: ExtractionResult,
    meeting_id: str,
    content: str,
    participants: list[str],
    meeting_day,
) -> tuple[list[dict], list[str]]:
    warnings: list[str] = []
    items: list[dict] = []
    position = 0
    downgraded = 0
    unresolved = 0

    for decision in merged.decisions:
        if not (decision.text or "").strip():
            continue
        quote = _first_quote(decision)
        trace = trace_service.apply(content, quote)
        if postprocess.should_downgrade_decision(quote):
            downgraded += 1
            item = _item(
                meeting_id=meeting_id,
                item_type=ItemType.OPEN_ISSUE,
                text=decision.text,
                trace=trace,
                position=position,
                note="原文缺少明确决策表述，已调整为待确认议题",
            )
            items.append(item)
            position += 1
            continue
        if trace["trace_status"] == TraceStatus.UNRESOLVED:
            unresolved += 1
        items.append(
            _item(
                meeting_id=meeting_id,
                item_type=ItemType.DECISION,
                text=decision.text,
                trace=trace,
                position=position,
            )
        )
        position += 1

    for issue in merged.open_issues:
        if not (issue.text or "").strip():
            continue
        trace = trace_service.apply(content, _first_quote(issue))
        if trace["trace_status"] == TraceStatus.UNRESOLVED:
            unresolved += 1
        items.append(
            _item(
                meeting_id=meeting_id,
                item_type=ItemType.OPEN_ISSUE,
                text=issue.text,
                trace=trace,
                position=position,
            )
        )
        position += 1

    actions = 0
    for action in merged.action_items:
        if not action.task:
            continue
        actions += 1
        trace = trace_service.apply(content, _first_quote(action))
        if trace["trace_status"] == TraceStatus.UNRESOLVED:
            unresolved += 1
        owner, owner_status, owner_note = postprocess.resolve_owner(
            action.owner or "", content, participants
        )
        due, due_date, due_status, estimated, due_note = postprocess.resolve_due(
            action.due or "", content, meeting_day
        )
        note = "；".join(filter(None, [owner_note, due_note]))
        items.append(
            _item(
                meeting_id=meeting_id,
                item_type=ItemType.ACTION,
                text=action.task,
                trace=trace,
                position=position,
                owner=owner,
                owner_status=owner_status,
                due=due,
                due_date=due_date,
                due_status=due_status,
                due_estimated=estimated,
                note=note,
            )
        )
        position += 1

    if downgraded:
        warnings.append(f"{downgraded} 条模型结论缺少明确决策表述，已调整为待确认议题")
        if len(merged.decisions) - downgraded <= 0:
            warnings.append("本次没有保留任何已确定结论，请人工核对原文")

    if unresolved:
        warnings.append(f"{unresolved} 条内容未能定位到原文，已标注「溯源未定位」")

    items = _dedupe_actions(items)
    _renumber(items, meeting_id)
    return items, warnings


# 同一负责人、措辞相似到这个程度，就认为模型把一件事拆成了两条
_ACTION_MERGE_RATIO = 0.8
_MERGE_FIELDS = (
    "text", "evidence_quote", "evidence_start", "evidence_end", "trace_status",
    "owner", "owner_status", "due", "due_date", "due_status", "due_estimated", "note",
)


def _dedupe_actions(items: list[dict]) -> list[dict]:
    """合并「同一负责人 + 措辞高度接近」的行动项，保留信息更全的那条。

    模型常把一件事写成「搭建首页和详情页框架」和「搭建详情页框架」两条，
    对人来说这是同一份工作；直接展示两条会让纪要显得啰嗦、也难勾选。
    """
    actions = [item for item in items if item["item_type"] == ItemType.ACTION]
    if len(actions) < 2:
        return items

    kept: list[dict] = []
    for action in actions:
        for existing in kept:
            if existing["owner"] != action["owner"]:
                continue
            ratio = difflib.SequenceMatcher(None, existing["text"], action["text"]).ratio()
            if ratio < _ACTION_MERGE_RATIO:
                continue
            longer = action if len(action["text"]) > len(existing["text"]) else existing
            if longer is not existing:
                position = existing["position"]
                merged = {key: longer[key] for key in _MERGE_FIELDS}
                # 长文本不代表信息更全：模型常把「谁负责、什么时候」写在短句里。
                # 长句缺的字段必须从短句继承，否则合并会把负责人 / 截止时间 / 原文依据弄丢。
                for key in ("owner", "due", "due_date"):
                    if not merged.get(key) and existing.get(key):
                        merged[key] = existing[key]
                if not longer.get("owner") and existing.get("owner"):
                    merged["owner_status"] = existing["owner_status"]
                if not longer.get("due") and existing.get("due"):
                    merged["due_status"] = existing["due_status"]
                    merged["due_estimated"] = existing["due_estimated"]
                if not longer.get("evidence_quote") and existing.get("evidence_quote"):
                    merged["evidence_quote"] = existing["evidence_quote"]
                    merged["evidence_start"] = existing["evidence_start"]
                    merged["evidence_end"] = existing["evidence_end"]
                    merged["trace_status"] = existing["trace_status"]
                notes = [part for part in (existing.get("note"), longer.get("note")) if part]
                merged["note"] = "；".join(dict.fromkeys(notes))
                existing.update(merged)
                existing["position"] = position
            break
        else:
            kept.append(action)

    kept_ids = {id(item) for item in kept}
    return [
        item
        for item in items
        if item["item_type"] != ItemType.ACTION or id(item) in kept_ids
    ]


_PREFIX = {ItemType.DECISION: "d", ItemType.OPEN_ISSUE: "q", ItemType.ACTION: "a"}


def _renumber(items: list[dict], meeting_id: str) -> None:
    """按类型分别编号：d01/q01/a01，便于人一眼看出这是第几条结论/议题/任务。"""
    counters = {ItemType.DECISION: 0, ItemType.OPEN_ISSUE: 0, ItemType.ACTION: 0}
    for item in items:
        kind = item["item_type"]
        counters[kind] += 1
        item["id"] = f"{meeting_id}-{_PREFIX[kind]}{counters[kind]:02d}"


def _item(
    *,
    meeting_id: str,
    item_type: str,
    text: str,
    trace: dict,
    position: int,
    owner: str = "",
    owner_status: str = FieldStatus.ABSENT,
    due: str = "",
    due_date: str = "",
    due_status: str = FieldStatus.ABSENT,
    due_estimated: bool = False,
    note: str = "",
    done: bool = False,
) -> dict:
    prefix = {ItemType.DECISION: "d", ItemType.OPEN_ISSUE: "q", ItemType.ACTION: "a"}[item_type]
    return {
        "id": f"{meeting_id}-{prefix}{position + 1:02d}",        "meeting_id": meeting_id,
        "item_type": item_type,
        "text": text.strip(),
        "owner": owner,
        "owner_status": owner_status,
        "due": due,
        "due_date": due_date,
        "due_status": due_status,
        "due_estimated": due_estimated,
        "done": done,
        "evidence_quote": trace["evidence_quote"],
        "evidence_start": trace["evidence_start"],
        "evidence_end": trace["evidence_end"],
        "trace_status": trace["trace_status"],
        "note": note,
        "position": position,
    }


def _first_quote(item: LLMDecision | LLMIssue | LLMAction) -> str:
    for evidence in item.evidence:
        if evidence.quote.strip():
            return evidence.quote
    return ""
