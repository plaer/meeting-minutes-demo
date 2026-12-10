"""纪要编排：会议 CRUD、抽取、人工修正、导出。

事务边界在这一层：一个业务动作一次提交，失败回滚后抛 `AppError`。
模型调用放在事务之外（可能几十秒），避免长事务把 SQLite 写锁占死。
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models.audio import AudioAsset, TranscriptStatus
from app.models.logs import AuditLog, LLMCallLog
from app.models.meeting import Meeting, MeetingDocument, MeetingSegment
from app.models.minutes import FieldStatus, ItemType, Minutes, MinutesItem, TraceStatus
from app.schemas.meeting import MeetingCreate
from app.schemas.minutes import ItemPatch
from app.services import document_service, export_service, text_utils
from app.services.llm import extractor

logger = logging.getLogger("app.minutes")

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(meeting_id: str) -> threading.Lock:
    """同一场会议串行抽取：防连点两次生成两份重复条目。"""
    with _LOCKS_GUARD:
        if meeting_id not in _LOCKS:
            _LOCKS[meeting_id] = threading.Lock()
        return _LOCKS[meeting_id]


# ---------------------------------------------------------------- 会议

def list_meetings(
    db: Session, *, keyword: str = "", status: str = "", page_no: int = 1,
    page_size: int = 20, include_failed: bool = False,
) -> tuple[list[dict], int]:
    query = select(Meeting).where(Meeting.deleted.is_(False))
    if not include_failed:
        # 录音转写失败的占位会议默认不进主列表，但数据与音频都保留；
        # 前端「待处理」开关会带 include_failed=true 再查出来重试。
        query = query.where(
            Meeting.id.notin_(
                select(AudioAsset.meeting_id).where(
                    AudioAsset.transcript_status == TranscriptStatus.FAILED
                )
            )
        )
    if status:
        # 已有纪要条目的会议就是「已完成」，哪怕 status 字段还停在 draft
        # （演示库里的种子会议是直接灌库的，不经过生成流程）
        with_items = select(MinutesItem.meeting_id).distinct()
        if status == "completed":
            query = query.where(
                or_(Meeting.status == "completed", Meeting.id.in_(with_items))
            )
        elif status == "draft":
            query = query.where(
                Meeting.status == "draft", Meeting.id.notin_(with_items)
            )
        else:
            query = query.where(Meeting.status == status)
    if keyword.strip():
        key = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                Meeting.title.ilike(key),
                Meeting.topic.ilike(key),
                Meeting.doc_name.ilike(key),
                Meeting.participants.ilike(key),
            )
        )

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Meeting.meeting_date.desc(), Meeting.start_time.desc())
        .offset((page_no - 1) * page_size)
        .limit(page_size)
    ).all()

    # 只查当前页这几场会的条数与录音状态，不把整库聚合结果搬进内存
    page_ids = [row.id for row in rows]
    counts = _item_counts(db, page_ids)
    audio_statuses = _audio_statuses(db, page_ids)
    return [
        _list_item(row, counts.get(row.id, 0), audio_statuses.get(row.id, "none"))
        for row in rows
    ], total


def count_failed_audio_meetings(db: Session) -> int:
    return db.scalar(
        select(func.count(AudioAsset.id))
        .join(Meeting, Meeting.id == AudioAsset.meeting_id)
        .where(
            Meeting.deleted.is_(False),
            AudioAsset.transcript_status == TranscriptStatus.FAILED,
        )
    ) or 0


def meeting_stats(db: Session) -> dict:
    """首页四格统计：直接聚合，不为了算总数把整个会议库翻一遍。

    口径与列表默认视图保持一致：软删除的会、转写失败的占位会都不计入。
    """
    hidden_failed = select(AudioAsset.meeting_id).where(
        AudioAsset.transcript_status == TranscriptStatus.FAILED
    )
    rows = db.execute(
        select(Meeting.duration_min, Meeting.participants).where(
            Meeting.deleted.is_(False),
            Meeting.id.notin_(hidden_failed),
        )
    ).all()
    items = db.scalar(
        select(func.count(MinutesItem.id))
        .join(Meeting, Meeting.id == MinutesItem.meeting_id)
        .where(
            Meeting.deleted.is_(False),
            Meeting.id.notin_(hidden_failed),
        )
    ) or 0
    return {
        "meetings": len(rows),
        "items": items,
        "minutes": sum(duration or 0 for duration, _ in rows),
        "people": sum(_count_participants(participants) for _, participants in rows),
    }


def _count_participants(raw: str | None) -> int:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return 0
    if not isinstance(value, list):
        return 0
    return sum(1 for person in value if isinstance(person, dict) and person.get("name"))


def _audio_statuses(db: Session, meeting_ids: list[str]) -> dict[str, str]:
    if not meeting_ids:
        return {}
    rows = db.execute(
        select(AudioAsset.meeting_id, AudioAsset.transcript_status).where(
            AudioAsset.meeting_id.in_(meeting_ids)
        )
    ).all()
    return {meeting_id: status for meeting_id, status in rows}


def _item_counts(db: Session, meeting_ids: list[str]) -> dict[str, int]:
    if not meeting_ids:
        return {}
    rows = db.execute(
        select(MinutesItem.meeting_id, func.count(MinutesItem.id))
        .where(MinutesItem.meeting_id.in_(meeting_ids))
        .group_by(MinutesItem.meeting_id)
    ).all()
    return {meeting_id: count for meeting_id, count in rows}


def _derived_status(meeting: Meeting, items_count: int) -> str:
    """有纪要条目就算「已完成」，避免字段没跟上时列表与详情说法不一致。"""
    if meeting.status == "draft" and items_count > 0:
        return "completed"
    return meeting.status


def _list_item(meeting: Meeting, items_count: int, audio_status: str = "none") -> dict:
    participants = _load_participants(meeting)
    return {
        "id": meeting.id,
        "title": meeting.title,
        "topic": meeting.topic,
        "date": meeting.meeting_date.isoformat(),
        "start_time": meeting.start_time,
        "duration_min": meeting.duration_min,
        "status": _derived_status(meeting, items_count),
        "location": meeting.location,
        "doc_name": meeting.doc_name,
        "participants_count": len(participants),
        "items_count": items_count,
        "audio_status": audio_status,
    }


def get_meeting(db: Session, meeting_id: str) -> dict:
    meeting = _require_meeting(db, meeting_id)
    document = db.scalar(
        select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id)
    )
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    data = _list_item(meeting, db.scalar(
        select(func.count(MinutesItem.id)).where(MinutesItem.meeting_id == meeting_id)
    ) or 0)
    data["participants"] = _load_participants(meeting)
    data["transcript"] = document.content if document else ""
    data["char_count"] = document.char_count if document else 0
    audio = db.scalar(select(AudioAsset).where(AudioAsset.meeting_id == meeting_id))
    data["audio"] = None
    if audio is not None:
        data["audio"] = {
            "filename": audio.filename,
            "duration_sec": audio.duration_sec,
            "provider": audio.provider,
            "transcript_status": audio.transcript_status,
            "url": f"/api/v1/meetings/{meeting_id}/audio/file",
        }
    data["transcript_status"] = audio.transcript_status if audio else "none"
    data["audio_status"] = data["transcript_status"]
    data["has_minutes"] = bool(minutes and minutes.extract_status in {"ok", "partial"})
    data["extract_status"] = minutes.extract_status if minutes else "none"
    return data


def create_meeting(db: Session, payload: MeetingCreate) -> dict:
    text = payload.transcript.strip()
    if not text:
        raise AppError(ErrorCode.TEXT_EMPTY, "会议原文不能为空", detail="请粘贴转写文本后再提交")

    title = payload.title.strip() or "未命名会议"
    meeting_id = _next_meeting_id(db)
    held = payload.held_at
    # API 客户端可能传带时区的 ISO（如前端 toISOString 的 UTC）；统一换成本机
    # 所在时区再取日期和时刻，否则 19:30 的会会被存成 11:30、跨零点还会错一天。
    if held.tzinfo is not None and held.utcoffset() is not None:
        held = held.astimezone()
    meeting = Meeting(
        id=meeting_id,
        title=title,
        topic="手动录入",
        meeting_date=held.date(),
        start_time=held.strftime("%H:%M"),
        duration_min=0,
        status="draft",
        location="手动录入",
        doc_name=f"{title}-原文.txt",
        participants=json.dumps(
            [{"name": name.strip(), "role": "参会人"} for name in payload.participants if name.strip()],
            ensure_ascii=False,
        ),
    )
    db.add(meeting)
    db.flush()

    document_service.attach(db, meeting_id, text)
    db.add(Minutes(meeting_id=meeting_id, revision_no=0, extract_status="none"))
    db.commit()

    logger.info("新建会议 %s（%d 字）", meeting_id, len(text))
    return get_meeting(db, meeting_id)


def _next_meeting_id(db: Session) -> str:
    existing = db.scalars(select(Meeting.id)).all()
    numbers = []
    for value in existing:
        parts = value.split("-")
        if len(parts) == 2 and parts[1].isdigit():
            numbers.append(int(parts[1]))
    return f"m-{max(numbers) + 1:02d}" if numbers else "m-01"


def _load_participants(meeting: Meeting) -> list[dict]:
    try:
        value = json.loads(meeting.participants or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(value, list):
        return []
    return [
        {"name": str(person.get("name", "")), "role": str(person.get("role", "参会人"))}
        for person in value
        if isinstance(person, dict) and person.get("name")
    ]


def _require_meeting(db: Session, meeting_id: str) -> Meeting:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.deleted:
        raise AppError(ErrorCode.MEETING_NOT_FOUND, f"会议 {meeting_id} 不存在", http_status=404)
    return meeting


# ---------------------------------------------------------------- 抽取

def extract(db: Session, meeting_id: str, *, force: bool = True) -> dict:
    meeting = _require_meeting(db, meeting_id)
    document = db.scalar(select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id))
    if document is None or not document.content.strip():
        raise AppError(ErrorCode.TEXT_EMPTY, "该会议还没有原文，无法生成纪要")

    content = document.content
    audio = db.scalar(select(AudioAsset).where(AudioAsset.meeting_id == meeting_id))
    if audio is not None and audio.transcript_status != TranscriptStatus.CONFIRMED:
        raise AppError(
            ErrorCode.TRANSCRIPT_UNCONFIRMED,
            "转写文字还没有确认，先核对再分析",
            detail="识别可能有误；请在录音页校对并点「确认文字」，再生成纪要",
            http_status=409,
        )
    if len(content) < 50:
        raise AppError(
            ErrorCode.TEXT_TOO_SHORT,
            f"原文仅 {len(content)} 字，短于 50 字无法可靠抽取",
            detail="请补充更完整的会议转写文本",
        )
    if len(content) > 100_000:
        raise AppError(
            ErrorCode.TEXT_TOO_LONG,
            f"原文 {len(content)} 字，超过 10 万字上限",
            detail="请拆分会议或只抽取其中一段",
        )

    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    if minutes and minutes.extract_status in {"ok", "partial"} and not force:
        return get_minutes(db, meeting_id)

    lock = _lock_for(meeting_id)
    if not lock.acquire(blocking=False):
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "该会议正在生成纪要，请等当前任务结束",
            http_status=409,
        )
    try:
        participants = [person["name"] for person in _load_participants(meeting)]
        # 模型调用可能几十秒；先释放当前读事务，避免并发的另一场会议提交后
        # 这里再用旧快照写库，撞上 SQLite database is locked。
        db.commit()
        outcome = extractor.run(
            meeting_id=meeting_id,
            title=meeting.title,
            meeting_date=meeting.meeting_date.isoformat(),
            participants=participants,
            content=content,
            meeting_day=meeting.meeting_date,
        )
        _persist(db, meeting, minutes, outcome)
    finally:
        lock.release()

    return get_minutes(db, meeting_id)


def _persist(db: Session, meeting: Meeting, minutes: Minutes | None, outcome) -> None:
    """把抽取结果落库：旧条目整批替换，版本号 +1，留一条审计。"""
    if minutes is None:
        minutes = Minutes(meeting_id=meeting.id)
        db.add(minutes)
        db.flush()

    before_count = db.scalar(
        select(func.count(MinutesItem.id)).where(MinutesItem.meeting_id == meeting.id)
    ) or 0

    db.execute(delete(MinutesItem).where(MinutesItem.meeting_id == meeting.id))

    for data in outcome.items:
        db.add(MinutesItem(minutes_id=minutes.id, **data))

    minutes.summary = outcome.summary
    minutes.extract_status = outcome.status
    minutes.prompt_version = outcome.prompt_version
    minutes.model_name = outcome.model
    minutes.warnings = json.dumps(outcome.warnings, ensure_ascii=False)
    minutes.revision_no = (minutes.revision_no or 0) + 1
    meeting.status = "completed"

    db.add(
        AuditLog(
            meeting_id=meeting.id,
            item_id="",
            action="extract",
            before_json=json.dumps({"items": before_count}, ensure_ascii=False),
            after_json=json.dumps({"items": len(outcome.items), "usage": outcome.usage}, ensure_ascii=False),
        )
    )
    for index, reply in enumerate(outcome.replies):
        db.add(
            LLMCallLog(
                meeting_id=meeting.id,
                trace_id="",
                model=reply.meta.get("model", ""),
                prompt_version=outcome.prompt_version,
                chunk_index=index,
                chunk_total=len(outcome.replies),
                duration_ms=reply.duration_ms,
                prompt_tokens=reply.prompt_tokens,
                completion_tokens=reply.completion_tokens,
                total_tokens=reply.total_tokens,
                status="ok",
            )
        )
    db.commit()
    logger.info(
        "会议 %s 抽取完成：%d 条，状态 %s，token %s",
        meeting.id, len(outcome.items), outcome.status, outcome.usage,
    )


# ---------------------------------------------------------------- 纪要读取

def get_minutes(db: Session, meeting_id: str) -> dict:
    meeting = _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    if minutes is None:
        # 读接口不补行：GET 不应产生写入，否则会改变 minutes.updated_at，
        # 让「提案是否早于最后一次纪要修改」的 freshness 判断失真。
        return {
            "meeting_id": meeting_id,
            "summary": "",
            "revision_no": 0,
            "extract_status": "none",
            "prompt_version": "",
            "model_name": "",
            "warnings": [],
            "decisions": [],
            "open_issues": [],
            "action_items": [],
            "updated_at": "",
        }

    items = db.scalars(
        select(MinutesItem).where(MinutesItem.meeting_id == meeting_id).order_by(MinutesItem.position)
    ).all()
    reviewed_ids = set(
        db.scalars(
            select(AuditLog.item_id).where(
                AuditLog.meeting_id == meeting_id,
                AuditLog.action.in_(_REVIEW_ACTIONS),
            )
        ).all()
    )

    grouped: dict[str, list[dict]] = {
        ItemType.DECISION: [],
        ItemType.OPEN_ISSUE: [],
        ItemType.ACTION: [],
    }
    for item in items:
        grouped.setdefault(item.item_type, []).append(
            _item_out(item, reviewed=item.id in reviewed_ids)
        )

    return {
        "meeting_id": meeting_id,
        "summary": minutes.summary,
        "revision_no": minutes.revision_no,
        "extract_status": minutes.extract_status,
        "prompt_version": minutes.prompt_version,
        "model_name": minutes.model_name,
        "warnings": _load_warnings(minutes.warnings),
        "decisions": grouped.get(ItemType.DECISION, []),
        "open_issues": grouped.get(ItemType.OPEN_ISSUE, []),
        "action_items": grouped.get(ItemType.ACTION, []),
        "updated_at": _fmt(minutes.updated_at),
    }


def _load_warnings(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _fmt(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


_REVIEW_ACTIONS = {"edit_item", "toggle_done", "promote_issue", "undo_delete"}
_TRACE_CONFIDENCE = {
    TraceStatus.EXACT: 0.95,
    TraceStatus.NORMALIZED: 0.90,
    TraceStatus.FUZZY: 0.72,
    TraceStatus.UNRESOLVED: 0.35,
}


def _confidence(item: MinutesItem) -> float:
    """条目可信度：原文匹配越实、负责人/截止越明确，分越高。

    这是可解释的派生分，不是模型自报的 softmax。答辩时能说清楚每一项
    为什么扣分，比一个无法验证的「0.87」更有用。
    """
    score = _TRACE_CONFIDENCE.get(item.trace_status, 0.35)
    if item.item_type == ItemType.ACTION:
        if item.owner_status == FieldStatus.ABSENT:
            score -= 0.12
        elif item.owner_status == FieldStatus.PENDING:
            score -= 0.06
        if item.due_status == FieldStatus.ABSENT:
            score -= 0.12
        elif item.due_status == FieldStatus.PENDING:
            score -= 0.06
        if item.due_estimated:
            score -= 0.02
    return round(max(0.20, min(0.99, score)), 2)


def _item_out(item: MinutesItem, *, reviewed: bool = False) -> dict:
    return {
        "id": item.id,
        "type": item.item_type,
        "text": item.text,
        "owner": item.owner,
        "owner_status": item.owner_status,
        "due": item.due,
        "due_date": item.due_date,
        "due_status": item.due_status,
        "due_estimated": item.due_estimated,
        "done": item.done,
        "confidence": _confidence(item),
        "review_status": "reviewed" if reviewed else "pending",
        "note": item.note,
        "evidence": {
            "quote": item.evidence_quote,
            "start": item.evidence_start,
            "end": item.evidence_end,
            "status": item.trace_status,
        },
    }


# ---------------------------------------------------------------- 人工修正

def update_item(db: Session, meeting_id: str, item_id: str, payload: ItemPatch) -> dict:
    meeting = _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    item = db.get(MinutesItem, item_id)
    if item is None or item.meeting_id != meeting_id:
        raise AppError(ErrorCode.ITEM_NOT_FOUND, f"条目 {item_id} 不存在", http_status=404)
    if minutes and payload.revision_no is not None and payload.revision_no != minutes.revision_no:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "纪要已被更新（可能是别处重新生成），请刷新后再改",
            detail=f"本地 v{payload.revision_no} / 当前 v{minutes.revision_no}",
            http_status=409,
        )

    before = {
        "text": item.text, "owner": item.owner, "owner_status": item.owner_status,
        "due": item.due, "due_date": item.due_date, "due_status": item.due_status,
        "due_estimated": item.due_estimated, "note": item.note, "done": item.done,
    }

    # 内容不允许改成空：留白只针对负责人 / 截止时间这类「原文没给」的字段，
    # 条目正文被清空会让导出和溯源都失去意义。
    if payload.text is not None:
        text = payload.text.strip()
        if not text:
            raise AppError(ErrorCode.BAD_REQUEST, "条目内容不能为空", detail="如需移除请用删除")
        item.text = text

    if payload.owner is not None:
        owner = payload.owner.strip()
        if owner in _ABSENT_WORDS:
            owner = ""
        if not owner:
            item.owner = ""
            item.owner_status = FieldStatus.ABSENT
            _set_auto_note(item, "负责人为人工填写", enabled=False, payload_note=payload.note)
            _set_auto_note(item, "负责人待人工确认", enabled=False, payload_note=payload.note)
        elif owner in _PENDING_WORDS:
            item.owner = ""
            item.owner_status = FieldStatus.PENDING
            _set_auto_note(item, "负责人为人工填写", enabled=False, payload_note=payload.note)
            _set_auto_note(item, "负责人待人工确认", enabled=True, payload_note=payload.note)
        else:
            item.owner = owner
            item.owner_status = FieldStatus.CONFIRMED
            _set_auto_note(item, "负责人待人工确认", enabled=False, payload_note=payload.note)
            if not item.note:
                _set_auto_note(item, "负责人为人工填写", enabled=True, payload_note=payload.note)

    if payload.due is not None:
        due = payload.due.strip()
        if due in _ABSENT_WORDS:
            due = ""
        if not due:
            item.due = ""
            item.due_date = ""
            item.due_status = FieldStatus.ABSENT
            item.due_estimated = False
            _set_auto_note(item, "截止时间待人工确认", enabled=False, payload_note=payload.note)
        elif due in _PENDING_WORDS:
            item.due = ""
            item.due_date = ""
            item.due_status = FieldStatus.PENDING
            item.due_estimated = False
            _set_auto_note(item, "截止时间待人工确认", enabled=True, payload_note=payload.note)
        else:
            parsed = text_utils.parse_due(due, meeting.meeting_date or date.today())
            item.due = due
            if parsed:
                item.due_date = parsed.iso_date
                item.due_status = FieldStatus.CONFIRMED
                item.due_estimated = parsed.estimated
                _set_auto_note(item, "截止时间待人工确认", enabled=False, payload_note=payload.note)
            else:
                # 「下周」「回头」「评审后」能定位到原文，但换不出具体日期：
                # 只能标待确认，绝不能因为人填过一次就假装是明确截止时间。
                item.due_date = ""
                item.due_status = FieldStatus.PENDING
                item.due_estimated = False
                _set_auto_note(item, "截止时间待人工确认", enabled=True, payload_note=payload.note)

    if payload.note is not None:
        item.note = payload.note
    if payload.done is not None:
        item.done = payload.done

    after = {
        "text": item.text, "owner": item.owner, "owner_status": item.owner_status,
        "due": item.due, "due_date": item.due_date, "due_status": item.due_status,
        "due_estimated": item.due_estimated, "note": item.note, "done": item.done,
    }
    if before == after:
        return get_minutes(db, meeting_id)

    if minutes:
        minutes.revision_no = (minutes.revision_no or 0) + 1

    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id=item_id,
            action="edit_item",
            before_json=json.dumps(before, ensure_ascii=False),
            after_json=json.dumps(after, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("人工修正 %s/%s", meeting_id, item_id)
    return get_minutes(db, meeting_id)


_ABSENT_WORDS = {"", "未提及", "无", "没有"}
_PENDING_WORDS = {"待确认", "待定", "未知", "TBD", "tbd", "待补", "还没定", "未定"}


def _set_auto_note(item: MinutesItem, phrase: str, *, enabled: bool, payload_note: str | None) -> None:
    """维护系统自动追加的备注，不覆盖用户手写的 note。"""
    if payload_note is not None:
        return
    clauses = [part.strip() for part in (item.note or "").split("；") if part.strip()]
    clauses = [part for part in clauses if part != phrase]
    if enabled:
        clauses.append(phrase)
    item.note = "；".join(clauses)


def toggle_action(
    db: Session,
    meeting_id: str,
    item_id: str,
    done: bool | None,
    revision_no: int | None = None,
) -> dict:
    _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    item = db.get(MinutesItem, item_id)
    if item is None or item.meeting_id != meeting_id or item.item_type != ItemType.ACTION:
        raise AppError(ErrorCode.ITEM_NOT_FOUND, f"行动项 {item_id} 不存在", http_status=404)
    if minutes and revision_no is not None and revision_no != minutes.revision_no:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "纪要已被更新（可能是别处重新生成），请刷新后再勾选",
            detail=f"本地 v{revision_no} / 当前 v{minutes.revision_no}",
            http_status=409,
        )

    before = item.done
    item.done = (not item.done) if done is None else done
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id=item_id,
            action="toggle_done",
            before_json=json.dumps({"done": before}, ensure_ascii=False),
            after_json=json.dumps({"done": item.done}, ensure_ascii=False),
        )
    )
    db.commit()
    return {
        "id": item.id,
        "done": item.done,
        "owner": item.owner,
        "task": item.text,
        "due": item.due,
    }


# ---------------------------------------------------------------- 删除与恢复

_SNAPSHOT_FIELDS = (
    "item_type", "text", "owner", "owner_status", "due", "due_date", "due_status",
    "due_estimated", "done", "evidence_quote", "evidence_start", "evidence_end",
    "trace_status", "note", "position",
)


def _snapshot(item: MinutesItem) -> dict:
    """删除前把整条序列化进审计：既是留痕，也是「撤销删除」的唯一数据源。"""
    return {name: getattr(item, name) for name in _SNAPSHOT_FIELDS}


def delete_item(
    db: Session, meeting_id: str, item_id: str, revision_no: int | None = None
) -> dict:
    """删除单条（二次确认在前端做，这里只保证「可审计 + 可撤销 + 版本号一致」）。"""
    _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    item = db.get(MinutesItem, item_id)
    if item is None or item.meeting_id != meeting_id:
        raise AppError(ErrorCode.ITEM_NOT_FOUND, f"条目 {item_id} 不存在", http_status=404)
    if minutes and revision_no is not None and revision_no != minutes.revision_no:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "纪要已被更新（可能是别处重新生成），请刷新后再删",
            detail=f"本地 v{revision_no} / 当前 v{minutes.revision_no}",
            http_status=409,
        )

    snapshot = _snapshot(item)
    db.delete(item)
    if minutes:
        minutes.revision_no = (minutes.revision_no or 0) + 1
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id=item_id,
            action="delete_item",
            before_json=json.dumps(snapshot, ensure_ascii=False),
            after_json=json.dumps({"revision_no": minutes.revision_no}, ensure_ascii=False)
            if minutes
            else "{}",
        )
    )
    db.commit()
    logger.info("删除条目 %s/%s", meeting_id, item_id)
    return get_minutes(db, meeting_id)


def undo_delete_item(db: Session, meeting_id: str, item_id: str) -> dict:
    """撤销最近一次删除：从审计快照原样恢复，编号与内容都不变。"""
    _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    if minutes is None:
        raise AppError(ErrorCode.MINUTES_NOT_FOUND, "还没有纪要", http_status=404)
    if db.get(MinutesItem, item_id) is not None:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            f"条目 {item_id} 已存在，可能已被重新生成或已恢复",
            http_status=409,
        )

    # 只允许撤销「最近一次操作就是这次删除」：如果删除后又改了别的条目、
    # 重新生成或又删了一条，旧快照已经不属于当前版本，恢复会把旧数据
    # 塞回新纪要里。前端顶部只展示最近一次删除，这里再做服务端兜底。
    latest = db.scalars(
        select(AuditLog)
        .where(AuditLog.meeting_id == meeting_id)
        .order_by(AuditLog.id.desc())
        .limit(1)
    ).first()
    if latest is None or latest.action != "delete_item" or latest.item_id != item_id:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "只能撤销最近一次删除；删除后已经有其他修改，请刷新页面",
            http_status=409,
        )

    row = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.meeting_id == meeting_id,
            AuditLog.item_id == item_id,
            AuditLog.action == "delete_item",
        )
        .order_by(AuditLog.id.desc())
        .limit(1)
    ).first()
    if row is None:
        raise AppError(ErrorCode.ITEM_NOT_FOUND, "没有找到这条删除记录，无法恢复", http_status=404)

    try:
        after = json.loads(row.after_json or "{}")
    except json.JSONDecodeError:
        after = {}
    if after.get("revision_no") not in (None, minutes.revision_no):
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "删除后纪要又有更新，旧删除记录已失效，请刷新页面",
            detail=f"删除时 v{after.get('revision_no')} / 当前 v{minutes.revision_no}",
            http_status=409,
        )

    try:
        snapshot = json.loads(row.before_json or "{}")
    except json.JSONDecodeError:
        snapshot = {}
    if not snapshot.get("text"):
        raise AppError(ErrorCode.ITEM_NOT_FOUND, "删除记录里没有可恢复的内容", http_status=404)

    restored = MinutesItem(
        id=item_id,
        meeting_id=meeting_id,
        minutes_id=minutes.id,
        **{name: snapshot[name] for name in _SNAPSHOT_FIELDS if name in snapshot},
    )
    db.add(restored)
    minutes.revision_no = (minutes.revision_no or 0) + 1
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id=item_id,
            action="undo_delete",
            before_json="{}",
            after_json=json.dumps(snapshot, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("恢复条目 %s/%s", meeting_id, item_id)
    return get_minutes(db, meeting_id)


# ---------------------------------------------------------------- 会议删除 / 摘要 / 议题确认

def delete_meeting(db: Session, meeting_id: str, expect_title: str) -> dict:
    """软删除会议。

    要求客户端提交「与标题完全一致」的确认串：前端已经有二次确认弹窗，
    服务端再挡一层，避免脚本或误调用把会议直接删掉。
    """
    meeting = _require_meeting(db, meeting_id)
    if expect_title.strip() != meeting.title.strip():
        raise AppError(
            ErrorCode.BAD_REQUEST,
            "会议标题与确认内容不一致，已取消删除",
            detail="确认串需要与会议标题完全一致",
        )

    meeting.deleted = True
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id="",
            action="delete_meeting",
            before_json=json.dumps({"title": meeting.title, "status": meeting.status}, ensure_ascii=False),
            after_json=json.dumps({"deleted": True}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("软删除会议 %s", meeting_id)
    return {"id": meeting_id, "title": meeting.title, "deleted": True}


def restore_meeting(db: Session, meeting_id: str) -> dict:
    """恢复软删除的会议：数据一直在库里，恢复只是把 deleted 翻回来。"""
    meeting = db.scalar(select(Meeting).where(Meeting.id == meeting_id))
    if meeting is None:
        raise AppError(ErrorCode.MEETING_NOT_FOUND, f"会议 {meeting_id} 不存在", http_status=404)
    if not meeting.deleted:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "这场会议没有被删除，无需恢复",
            http_status=409,
        )

    meeting.deleted = False
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id="",
            action="restore_meeting",
            before_json=json.dumps({"deleted": True}, ensure_ascii=False),
            after_json=json.dumps({"title": meeting.title}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("恢复会议 %s", meeting_id)
    return get_meeting(db, meeting_id)


def update_summary(db: Session, meeting_id: str, payload) -> dict:
    """人工改写摘要：摘要同样要可改、可审计，但不允许改空。"""
    _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    if minutes is None:
        raise AppError(ErrorCode.MINUTES_NOT_FOUND, "还没有纪要，请先生成", http_status=404)
    if payload.revision_no is not None and payload.revision_no != minutes.revision_no:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "纪要已被更新（可能是别处重新生成），请刷新后再改",
            detail=f"本地 v{payload.revision_no} / 当前 v{minutes.revision_no}",
            http_status=409,
        )

    before = {"summary": minutes.summary}
    minutes.summary = payload.summary
    minutes.revision_no = (minutes.revision_no or 0) + 1
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id="",
            action="edit_summary",
            before_json=json.dumps(before, ensure_ascii=False),
            after_json=json.dumps({"summary": minutes.summary}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("人工改写摘要 %s", meeting_id)
    return get_minutes(db, meeting_id)


def promote_issue(db: Session, meeting_id: str, item_id: str, revision_no: int | None = None) -> dict:
    """把人工确认过的「待确认议题」升级成「已定结论」。

    编号会从 q01 换成下一个 d0N，并写进审计的 before 里，前端不会出现
    「已定结论」里挂着一个 q 编号的别扭情况。
    """
    _require_meeting(db, meeting_id)
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == meeting_id))
    if minutes is None:
        raise AppError(ErrorCode.MINUTES_NOT_FOUND, "还没有纪要，请先生成", http_status=404)
    if revision_no is not None and revision_no != minutes.revision_no:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "纪要已被更新（可能是别处重新生成），请刷新后再确认",
            detail=f"本地 v{revision_no} / 当前 v{minutes.revision_no}",
            http_status=409,
        )
    item = db.get(MinutesItem, item_id)
    if item is None or item.meeting_id != meeting_id:
        raise AppError(ErrorCode.ITEM_NOT_FOUND, f"条目 {item_id} 不存在", http_status=404)
    if item.item_type != ItemType.OPEN_ISSUE:
        raise AppError(ErrorCode.BAD_REQUEST, "只有待确认议题可以确认成结论", http_status=400)

    decisions = db.scalar(
        select(func.count()).select_from(MinutesItem).where(
            MinutesItem.meeting_id == meeting_id, MinutesItem.item_type == ItemType.DECISION
        )
    ) or 0
    next_no = decisions + 1
    new_id = f"{meeting_id}-d{next_no:02d}"
    while db.get(MinutesItem, new_id) is not None:
        next_no += 1
        new_id = f"{meeting_id}-d{next_no:02d}"

    max_position = db.scalar(
        select(func.max(MinutesItem.position)).where(
            MinutesItem.meeting_id == meeting_id, MinutesItem.item_type == ItemType.DECISION
        )
    )
    old_id = item.id
    note = "人工确认：由待确认议题升级为已定结论"
    snapshot = _snapshot(item)
    snapshot["item_type"] = ItemType.DECISION
    snapshot["position"] = (max_position or 0) + 1
    snapshot["note"] = f"{item.note}；{note}" if item.note else note

    # 换编号等于换主键：删旧行再插新行，避免在主键上原地 UPDATE 造成会话里的标识映射错乱
    db.delete(item)
    db.flush()
    db.add(
        MinutesItem(
            id=new_id,
            meeting_id=meeting_id,
            minutes_id=minutes.id,
            **{name: snapshot[name] for name in _SNAPSHOT_FIELDS},
        )
    )
    minutes.revision_no = (minutes.revision_no or 0) + 1

    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id=new_id,
            action="promote_issue",
            before_json=json.dumps({"id": old_id, "type": ItemType.OPEN_ISSUE}, ensure_ascii=False),
            after_json=json.dumps({"id": new_id, "type": ItemType.DECISION, "note": note}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("议题转结论 %s：%s -> %s", meeting_id, old_id, new_id)
    return get_minutes(db, meeting_id)


# ---------------------------------------------------------------- 导出

def export(db: Session, meeting_id: str, fmt: str = "markdown") -> dict:
    meeting = get_meeting(db, meeting_id)
    minutes = get_minutes(db, meeting_id)
    if not minutes["summary"] and not any(
        minutes[key] for key in ("decisions", "open_issues", "action_items")
    ):
        raise AppError(
            ErrorCode.MINUTES_NOT_FOUND,
            "还没有可导出的纪要，请先生成",
            http_status=404,
        )
    return export_service.build(meeting, minutes, fmt)
