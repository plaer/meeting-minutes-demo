"""跨会议项目组织：分析 → 提案 → 人工确认 → 写入当前情况与变化记录。

三条硬规则对应赛题的三个验收点：
1. **不硬归类**：归属不明就留 `unresolved`，等人指定项目或新建；
2. **不擅自取舍**：两条材料冲突时 `conflict`，双方来源都保留，等会上定论；
3. **不重复写入**：提案按「会议 + 内容」去重，同一份会议重复分析不会多出一条任务/变化。
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorCode
from app.models.audio import AudioAsset, TranscriptStatus
from app.models.logs import AuditLog
from app.models.meeting import Meeting, MeetingDocument
from app.models.minutes import ItemType, Minutes, MinutesItem
from app.models.project import (
    FactStatus,
    Project,
    ProjectChange,
    ProjectFact,
    ProjectMeeting,
    ProjectProposal,
    ProjectTask,
    ProposalKind,
    ProposalStatus,
)
from app.schemas.project import ProposalAnalysis, ProposalDecision
from app.services import minutes_service, text_utils
from app.services.llm import PROJECT_PROMPT_VERSION, prompts
from app.services.llm.client import LLMClient

logger = logging.getLogger("app.project")

_CATEGORIES = {"时间与场地", "名额与报名", "已完成", "继续推进", "风险", "其他"}


# ---------------------------------------------------------------- 分析

def analyze(db: Session, meeting_id: str) -> dict:
    """把一场会议的条目对照现有项目，生成待确认的写入提案。

    入口先做两件事：确认文字仍是「已确认」状态，以及与抽取共享同一把会议锁。
    否则两个请求可能同时跑模型，最后在唯一约束或任务写入上撞 500。
    """
    minutes_service._require_meeting(db, meeting_id)
    asset = db.scalar(select(AudioAsset).where(AudioAsset.meeting_id == meeting_id))
    if asset is not None and asset.transcript_status != TranscriptStatus.CONFIRMED:
        raise AppError(
            ErrorCode.TRANSCRIPT_UNCONFIRMED,
            "转写文字还没有确认，不能整理项目更新",
            detail="先在校对页确认文字；改过文字后需要重新确认",
            http_status=409,
        )
    lock = minutes_service._lock_for(meeting_id)
    if not lock.acquire(blocking=False):
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "这场会议正在生成纪要或整理项目更新，请稍后再试",
            http_status=409,
        )
    try:
        return _analyze_locked(db, meeting_id)
    finally:
        lock.release()


def _analyze_locked(db: Session, meeting_id: str) -> dict:
    """`analyze` 的实际实现；调用方持有会议锁。"""
    meeting = minutes_service._require_meeting(db, meeting_id)
    if meeting.deleted:
        raise AppError(ErrorCode.MEETING_NOT_FOUND, f"会议 {meeting_id} 不存在", http_status=404)
    items = db.scalars(
        select(MinutesItem).where(MinutesItem.meeting_id == meeting_id).order_by(MinutesItem.position)
    ).all()
    if not items:
        raise AppError(
            ErrorCode.MINUTES_NOT_FOUND,
            "这场会议还没有可整理的条目，请先生成纪要",
            http_status=404,
        )

    payload = _payload(meeting, items, _projects_snapshot(db), _transcript(db, meeting_id))
    message = prompts.PROJECT_USER_PROMPT.format(payload=json.dumps(payload, ensure_ascii=False, indent=2))
    messages = [
        {"role": "system", "content": prompts.PROJECT_SYSTEM_PROMPT},
        {"role": "user", "content": message},
    ]
    # 模型调用前结束当前读事务：SQLite WAL 下，另一个项目/会议写入并提交后，
    # 旧读快照再升级写会报 database is locked；这里先让快照在写阶段重新开始。
    db.commit()
    client = LLMClient()
    fixture_content = json.dumps(
        {"meeting": meeting_id, "items": payload["items"]},
        ensure_ascii=False,
        sort_keys=True,
    )
    reply = client.chat_messages(messages, fixture_content=fixture_content)
    if settings_fixture_autosave() and reply.meta.get("model") != "mock":
        from app.services import fixtures

        fixtures.save(
            fixture_content,
            reply.data,
            meta={
                "prompt_version": PROJECT_PROMPT_VERSION,
                "model": reply.meta.get("model", ""),
                "meeting": meeting_id,
            },
        )
    try:
        parsed = ProposalAnalysis.model_validate(reply.data)
    except Exception as exc:
        raise AppError(
            ErrorCode.LLM_BAD_OUTPUT,
            "项目分析结果结构不合法",
            detail=str(exc)[:200],
        ) from exc

    created = 0
    skipped = 0
    dropped = 0
    projects = {project.name.strip(): project for project in db.scalars(select(Project)).all()}

    for proposal in parsed.proposals[: settings_limit()]:
        quote = proposal.evidence_quote
        if not _quote_supported(quote, payload):
            dropped += 1
            continue
        if proposal.kind in {ProposalKind.FACT, ProposalKind.CONFLICT, ProposalKind.TASK} and not proposal.project:
            proposal.kind = ProposalKind.UNRESOLVED
        if proposal.kind in {ProposalKind.FACT, ProposalKind.CONFLICT} and not (proposal.value or "").strip():
            # 结果处理阶段就把空事实拦掉：它写入不了「当前情况」，只会变成一条点不动的待确认。
            dropped += 1
            continue
        if proposal.kind == ProposalKind.NEW_PROJECT and not (proposal.project or "").strip():
            # 没有项目名的新建提案无法落地，降级为待人工归属，不硬造一个空项目。
            proposal.kind = ProposalKind.UNRESOLVED
        if proposal.kind == ProposalKind.TASK and not proposal.source_item_id:
            dropped += 1
            continue

        project = projects.get((proposal.project or "").strip())
        project_id = project.id if project else ""
        if proposal.kind == ProposalKind.UNRESOLVED:
            project_id = ""
            proposal.project = None
        if proposal.kind == ProposalKind.NEW_PROJECT:
            project_id = ""

        key = _dedupe_key(meeting_id, proposal, project_id)
        exists = db.scalar(
            select(func.count()).select_from(ProjectProposal).where(
                ProjectProposal.meeting_id == meeting_id, ProjectProposal.dedupe_key == key
            )
        ) or 0
        if exists:
            skipped += 1
            continue

        db.add(
            ProjectProposal(
                meeting_id=meeting_id,
                project_id=project_id,
                project_name=(proposal.project or "").strip(),
                kind=proposal.kind,
                category=proposal.category if proposal.category in _CATEGORIES else "其他",
                label=proposal.label[:80],
                value=proposal.value,
                old_value=(proposal.old_value or "")[:2000],
                evidence_quote=quote,
                source_item_id=proposal.source_item_id,
                note=proposal.note,
                dedupe_key=key,
            )
        )
        created += 1

    db.commit()
    logger.info("项目分析 %s：新增 %d，跳过 %d，丢弃 %d", meeting_id, created, skipped, dropped)
    return {
        "meeting_id": meeting_id,
        "created": created,
        "skipped": skipped,
        "dropped": dropped,
        "prompt_version": PROJECT_PROMPT_VERSION,
        "proposals": list_proposals(db, meeting_id=meeting_id),
    }


def settings_limit() -> int:
    from app.core.config import settings

    return settings.project_max_proposals


def settings_fixture_autosave() -> bool:
    from app.core.config import settings

    return settings.llm_fixture_autosave


def _payload(meeting: Meeting, items: list[MinutesItem], projects: list[dict], transcript: str) -> dict:
    return {
        "meeting": {
            "id": meeting.id,
            "title": meeting.title,
            "date": meeting.meeting_date.isoformat(),
        },
        "projects": projects,
        "transcript": transcript,
        "items": [
            {
                "id": item.id,
                "type": item.item_type,
                "text": item.text,
                "owner": item.owner,
                "due": item.due,
                "evidence": item.evidence_quote,
            }
            for item in items
        ],
    }


def _transcript(db: Session, meeting_id: str) -> str:
    document = db.scalar(select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id))
    if document is None:
        return ""
    # 长会只取前 12000 字：T2 的事实来自「会上说到的状态」，不追求整篇复读
    return (document.content or "")[:12000]


def _projects_snapshot(db: Session) -> list[dict]:
    projects = db.scalars(select(Project).where(Project.status == "active").order_by(Project.id)).all()
    facts = db.scalars(
        select(ProjectFact)
        .where(ProjectFact.status.in_([FactStatus.ACTIVE, FactStatus.CONFLICT]))
        .order_by(ProjectFact.id)
    ).all()
    changes = db.scalars(select(ProjectChange).order_by(ProjectChange.id.desc())).all()
    tasks = db.scalars(select(ProjectTask).where(ProjectTask.done == 0).order_by(ProjectTask.id)).all()
    grouped: dict[str, list[dict]] = {}
    for fact in facts:
        grouped.setdefault(fact.project_id, []).append(
            {"label": fact.label, "value": fact.value, "status": fact.status}
        )
    change_groups: dict[str, list[dict]] = {}
    for change in changes:
        if len(change_groups.setdefault(change.project_id, [])) >= 4:
            continue
        change_groups[change.project_id].append(
            {
                "label": change.label,
                "old": change.old_value,
                "new": change.new_value,
                "meeting": change.meeting_id,
            }
        )
    task_groups: dict[str, list[str]] = {}
    for task in tasks:
        task_groups.setdefault(task.project_id, []).append(task.text)
    return [
        {
            "id": project.id,
            "name": project.name,
            "goal": project.goal,
            "facts": grouped.get(project.id, []),
            "recent_changes": change_groups.get(project.id, []),
            "open_tasks": task_groups.get(project.id, [])[:5],
        }
        for project in projects
    ]


def _quote_supported(quote: str, payload: dict) -> bool:
    value = text_utils.normalize(quote)
    if not value:
        return False
    # 极短泛化短语（「可以」「没问题」）在原文里几乎必然出现，
    # 不能拿它冒充“有原文依据”；只有带数字/数量词的短句才放行（如「80人」）。
    if len(value) < 4 and not any(
        ch.isdigit() or ch in "零一二三四五六七八九十百千万" for ch in value
    ):
        return False
    for item in payload["items"]:
        source = text_utils.normalize(item.get("evidence") or item.get("text") or "")
        if value and value in source:
            return True
    transcript = text_utils.normalize(payload.get("transcript") or "")
    if value and value in transcript:
        return True
    return False


def _dedupe_key(meeting_id: str, proposal, project_id: str) -> str:
    raw = "|".join(
        [
            meeting_id,
            proposal.kind,
            project_id or proposal.project or "",
            proposal.label,
            text_utils.normalize(proposal.value)[:60],
            proposal.source_item_id,
        ]
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- 提案读取

def list_proposals(
    db: Session, *, meeting_id: str = "", project_id: str = "", pending_only: bool = False
) -> list[dict]:
    query = select(ProjectProposal)
    if meeting_id:
        query = query.where(ProjectProposal.meeting_id == meeting_id)
    if project_id:
        query = query.where(ProjectProposal.project_id == project_id)
    if pending_only:
        query = query.where(ProjectProposal.status == ProposalStatus.PENDING)
    rows = db.scalars(query.order_by(ProjectProposal.status, ProjectProposal.id.desc())).all()
    if not rows:
        return []

    # 只补这些提案真正引用到的会议 / 项目 / 纪要 / 录音
    meeting_ids = {row.meeting_id for row in rows}
    project_ids = {row.project_id for row in rows if row.project_id}
    title_map = {
        row.id: row.title
        for row in db.scalars(select(Meeting).where(Meeting.id.in_(meeting_ids))).all()
    }
    project_map = (
        {
            row.id: row.name
            for row in db.scalars(select(Project).where(Project.id.in_(project_ids))).all()
        }
        if project_ids
        else {}
    )
    minutes_map = {
        row.meeting_id: row.updated_at
        for row in db.scalars(select(Minutes).where(Minutes.meeting_id.in_(meeting_ids))).all()
    }
    audio_map = {
        row.meeting_id: row
        for row in db.scalars(
            select(AudioAsset).where(AudioAsset.meeting_id.in_(meeting_ids))
        ).all()
    }
    result = []
    for row in rows:
        stale = _is_stale(row, minutes_map.get(row.meeting_id), audio_map.get(row.meeting_id))
        if pending_only and stale:
            # 项目页的「待确认」只展示还能写入的提案；失效的直接隐藏，
            # 否则用户点接受才发现旧稿已经对不上。
            continue
        result.append(
            {
                "id": row.id,
                "meeting_id": row.meeting_id,
                "meeting_title": title_map.get(row.meeting_id, row.meeting_id),
                "project_id": row.project_id,
                "project_name": project_map.get(row.project_id) or row.project_name,
                "kind": row.kind,
                "category": row.category,
                "label": row.label,
                "value": row.value,
                "old_value": row.old_value,
                "evidence_quote": row.evidence_quote,
                "source_item_id": row.source_item_id,
                "note": row.note,
                "status": row.status,
                "stale": stale,
                "created_at": _fmt(row.created_at),
            }
        )
    return result


def _is_stale(row: ProjectProposal, minutes_updated: datetime | None, asset) -> bool:
    if row.status != ProposalStatus.PENDING:
        return False
    if asset is not None and asset.transcript_status != TranscriptStatus.CONFIRMED:
        return True
    reference = minutes_updated
    if asset is not None and asset.updated_at:
        if reference is None or _utc(asset.updated_at) > _utc(reference):
            reference = asset.updated_at
    return bool(
        reference is not None
        and row.created_at is not None
        and _utc(row.created_at) < _utc(reference)
    )


# ---------------------------------------------------------------- 确认写入

def decide(
    db: Session, proposal_id: int, *, accept: bool, payload: ProposalDecision | None = None
) -> dict:
    proposal = db.get(ProjectProposal, proposal_id)
    if proposal is None:
        raise AppError(ErrorCode.PROPOSAL_NOT_FOUND, f"提案 {proposal_id} 不存在", http_status=404)
    if proposal.status != ProposalStatus.PENDING:
        raise AppError(
            ErrorCode.REVISION_CONFLICT,
            "这条更新已经处理过，刷新后再操作",
            detail=f"当前状态 {proposal.status}",
            http_status=409,
        )
    if not accept:
        proposal.status = ProposalStatus.REJECTED
        proposal.decided_at = datetime.now().astimezone()
        db.add(
            AuditLog(
                meeting_id=proposal.meeting_id,
                item_id=str(proposal.id),
                action="reject_proposal",
                before_json=json.dumps({"status": ProposalStatus.PENDING}, ensure_ascii=False),
                after_json=json.dumps({"status": ProposalStatus.REJECTED}, ensure_ascii=False),
            )
        )
        db.commit()
        return {"proposal": _proposal_out(db, proposal), "written": False}

    _ensure_proposal_fresh(db, proposal)

    value_override = payload.value if payload else None
    if value_override:
        # 人工在确认框里改了内容：以人的版本为准，但来源会议与原文依据不变
        proposal.value = value_override
        note = "人工调整内容"
        if note not in (proposal.note or ""):
            proposal.note = "；".join(part for part in (proposal.note, note) if part)
    target = _resolve_project(db, proposal, payload)
    written = _write(db, proposal, target, value_override=value_override)
    proposal.status = ProposalStatus.ACCEPTED
    proposal.project_id = target.id
    proposal.decided_at = datetime.now().astimezone()
    db.add(
        AuditLog(
            meeting_id=proposal.meeting_id,
            item_id=str(proposal.id),
            action="accept_proposal",
            before_json=json.dumps(
                {"status": ProposalStatus.PENDING, "kind": proposal.kind}, ensure_ascii=False
            ),
            after_json=json.dumps(
                {
                    "project_id": target.id,
                    "written": written,
                    "value": proposal.value,
                    "human_value_override": bool(value_override),
                },
                ensure_ascii=False,
            ),
        )
    )
    db.commit()
    logger.info("接受提案 %s → %s（%s）", proposal.id, target.id, written)
    return {
        "proposal": _proposal_out(db, proposal),
        "project": get_project(db, target.id),
        "written": written,
    }


def _ensure_proposal_fresh(db: Session, proposal: ProjectProposal) -> None:
    """旧提案必须挡在写入之前：纪要改过、转写改过，它引用的原文/条目就可能已失效。"""
    minutes_service._require_meeting(db, proposal.meeting_id)
    asset = db.scalar(select(AudioAsset).where(AudioAsset.meeting_id == proposal.meeting_id))
    minutes = db.scalar(select(Minutes).where(Minutes.meeting_id == proposal.meeting_id))

    reason = ""
    if asset is not None and asset.transcript_status != TranscriptStatus.CONFIRMED:
        reason = "转写文字已不是确认状态，请重新校对并确认"
    else:
        reference = minutes.updated_at if minutes else None
        if asset is not None and asset.updated_at:
            if reference is None or _utc(asset.updated_at) > _utc(reference):
                reference = asset.updated_at
        if (
            reference is not None
            and proposal.created_at is not None
            and _utc(proposal.created_at) < _utc(reference)
        ):
            reason = "提案生成后纪要或转写又改过，原文依据可能已经对不上"

    if not reason:
        return

    proposal.status = ProposalStatus.STALE
    proposal.decided_at = datetime.now().astimezone()
    db.add(
        AuditLog(
            meeting_id=proposal.meeting_id,
            item_id=str(proposal.id),
            action="stale_proposal",
            before_json=json.dumps({"status": ProposalStatus.PENDING}, ensure_ascii=False),
            after_json=json.dumps({"status": ProposalStatus.STALE, "reason": reason}, ensure_ascii=False),
        )
    )
    db.commit()
    raise AppError(
        ErrorCode.REVISION_CONFLICT,
        f"这条提案已失效：{reason}。请重新整理项目更新",
        detail="旧提案不会按新稿自动改写，避免把过期信息写进项目",
        http_status=409,
    )


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _resolve_project(db: Session, proposal: ProjectProposal, payload: ProposalDecision | None) -> Project:
    if proposal.kind == ProposalKind.NEW_PROJECT:
        name = (payload.new_project_name if payload and payload.new_project_name else proposal.project_name).strip()
        if not name:
            raise AppError(ErrorCode.BAD_REQUEST, "新项目还没有名称，无法建立")
        existing = db.scalar(select(Project).where(Project.name == name))
        if existing is not None:
            return existing
        project = _create_project(
            db,
            name=name,
            goal=_strip_project_prefix(name, proposal.value) or proposal.label,
            scope=proposal.note,
        )
        _link(db, project.id, proposal.meeting_id)
        db.add(
            ProjectChange(
                project_id=project.id,
                kind="project_create",
                label="项目建立",
                old_value="",
                new_value=f"{name}：{_strip_project_prefix(name, proposal.value)}".strip("："),
                reason="由会议条目确认新建",
                meeting_id=proposal.meeting_id,
            )
        )
        return project

    candidates = []
    if payload and payload.project_id:
        selected = db.get(Project, payload.project_id)
        if selected is None:
            # 显式指定了一个不存在的项目时不能静默回退到模型猜的归属：
            # 那会把内容写进另一个项目，且审计里看不出人选错了。
            raise AppError(
                ErrorCode.PROJECT_NOT_FOUND,
                f"项目 {payload.project_id} 不存在，请重新选择归属",
                http_status=404,
            )
        candidates.append(selected)
    if proposal.project_id:
        candidates.append(db.get(Project, proposal.project_id))
    if proposal.project_name:
        candidates.append(db.scalar(select(Project).where(Project.name == proposal.project_name)))
    project = next((item for item in candidates if item is not None), None)
    if project is not None:
        return project

    if payload and payload.new_project_name:
        name = payload.new_project_name.strip()
        existing = db.scalar(select(Project).where(Project.name == name))
        if existing is not None:
            return existing
        project = _create_project(db, name=name, goal="", scope="")
        _link(db, project.id, proposal.meeting_id)
        db.add(
            ProjectChange(
                project_id=project.id,
                kind="project_create",
                label="项目建立",
                new_value=f"{name}：{_strip_project_prefix(name, proposal.value)}".strip("："),
                reason="人工指定归属时新建",
                meeting_id=proposal.meeting_id,
            )
        )
        return project
    raise AppError(
        ErrorCode.BAD_REQUEST,
        "这条信息的归属还没确定，请先选择项目或新建项目",
    )


def _write(
    db: Session,
    proposal: ProjectProposal,
    project: Project,
    *,
    value_override: str | None = None,
) -> str:
    _link(db, project.id, proposal.meeting_id)
    if proposal.kind == ProposalKind.NEW_PROJECT:
        return "project"
    if proposal.kind == ProposalKind.TASK:
        return _write_task(db, proposal, project, value_override=value_override)
    return _write_fact(db, proposal, project)


def _write_task(
    db: Session,
    proposal: ProjectProposal,
    project: Project,
    *,
    value_override: str | None = None,
) -> str:
    item = db.get(MinutesItem, proposal.source_item_id) if proposal.source_item_id else None
    if item is None or item.item_type != ItemType.ACTION:
        # 来源条目被删了：保留提案文字，不让「接受」变成脏数据
        text = value_override or proposal.value or proposal.label
        if not text:
            raise AppError(ErrorCode.BAD_REQUEST, "这条任务没有内容，无法写入")
        item = None
    else:
        text = value_override or item.text

    exists = db.scalar(
        select(func.count()).select_from(ProjectTask).where(
            ProjectTask.project_id == project.id,
            ProjectTask.meeting_id == proposal.meeting_id,
            ProjectTask.item_id == proposal.source_item_id,
        )
    ) or 0
    if exists:
        return "exists"

    db.add(
        ProjectTask(
            project_id=project.id,
            meeting_id=proposal.meeting_id,
            item_id=proposal.source_item_id,
            text=text,
            owner=item.owner if item else "",
            owner_status=item.owner_status if item else "未提及",
            due=item.due if item else "",
            due_status=item.due_status if item else "未提及",
            evidence_quote=proposal.evidence_quote,
        )
    )
    db.add(
        ProjectChange(
            project_id=project.id,
            kind="task_add",
            label="新增任务",
            new_value=text,
            reason=proposal.note or "会议条目确认",
            meeting_id=proposal.meeting_id,
        )
    )
    return "task"


def _write_fact(db: Session, proposal: ProjectProposal, project: Project) -> str:
    label = proposal.label or "其他"
    value = proposal.value or ""
    if not value:
        raise AppError(ErrorCode.BAD_REQUEST, "这条信息没有内容，无法写入")

    active = db.scalars(
        select(ProjectFact).where(
            ProjectFact.project_id == project.id,
            ProjectFact.label == label,
            ProjectFact.status == FactStatus.ACTIVE,
        )
    ).all()

    if proposal.kind == ProposalKind.CONFLICT:
        db.add(
            ProjectFact(
                project_id=project.id,
                category=proposal.category,
                label=label,
                value=value,
                source_meeting_id=proposal.meeting_id,
                evidence_quote=proposal.evidence_quote,
                status=FactStatus.CONFLICT,
                note=proposal.note or "与既有信息不一致，双方来源均保留",
            )
        )
        old = "；".join(fact.value for fact in active)
        db.add(
            ProjectChange(
                project_id=project.id,
                kind="conflict",
                label=label,
                old_value=old,
                new_value=value,
                reason="说法不一致，保留双方来源，等待确认",
                meeting_id=proposal.meeting_id,
            )
        )
        return "conflict"

    same = next((fact for fact in active if text_utils.normalize(fact.value) == text_utils.normalize(value)), None)
    if same is not None:
        return "exists"

    old_values = []
    for fact in active:
        fact.status = FactStatus.SUPERSEDED
        old_values.append(fact.value)

    db.add(
        ProjectFact(
            project_id=project.id,
            category=proposal.category,
            label=label,
            value=value,
            source_meeting_id=proposal.meeting_id,
            evidence_quote=proposal.evidence_quote,
            status=FactStatus.ACTIVE,
            note=proposal.note,
        )
    )
    db.add(
        ProjectChange(
            project_id=project.id,
            kind="fact_update",
            label=label,
            old_value="；".join(old_values) or proposal.old_value,
            new_value=value,
            reason=proposal.note or "会议确认更新",
            meeting_id=proposal.meeting_id,
        )
    )
    return "fact"


# ---------------------------------------------------------------- 项目读取

def list_projects(db: Session) -> list[dict]:
    projects = db.scalars(select(Project).where(Project.status == "active").order_by(Project.id)).all()
    facts = db.scalars(
        select(ProjectFact)
        .where(ProjectFact.status.in_([FactStatus.ACTIVE, FactStatus.CONFLICT]))
        .order_by(ProjectFact.id)
    ).all()
    # 任务 / 变化在列表页只用来显示计数：交给 SQL 分组，不再把整表正文读进内存
    task_counts = dict(
        db.execute(
            select(ProjectTask.project_id, func.count(ProjectTask.id)).group_by(ProjectTask.project_id)
        ).all()
    )
    change_counts = dict(
        db.execute(
            select(ProjectChange.project_id, func.count(ProjectChange.id)).group_by(
                ProjectChange.project_id
            )
        ).all()
    )
    links = db.scalars(select(ProjectMeeting)).all()
    pending = db.scalars(
        select(ProjectProposal).where(ProjectProposal.status == ProposalStatus.PENDING)
    ).all()
    pending_meeting_ids = {row.meeting_id for row in pending}
    minutes_map = (
        {
            row.meeting_id: row.updated_at
            for row in db.scalars(
                select(Minutes).where(Minutes.meeting_id.in_(pending_meeting_ids))
            ).all()
        }
        if pending_meeting_ids
        else {}
    )
    audio_map = {
        row.meeting_id: row
        for row in db.scalars(
            select(AudioAsset).where(AudioAsset.meeting_id.in_(pending_meeting_ids))
        ).all()
    } if pending_meeting_ids else {}
    pending = [
        row for row in pending
        if not _is_stale(row, minutes_map.get(row.meeting_id), audio_map.get(row.meeting_id))
    ]
    fact_groups: dict[str, list[ProjectFact]] = {}
    for fact in facts:
        fact_groups.setdefault(fact.project_id, []).append(fact)
    counts: dict[str, dict[str, int]] = {}
    for project in projects:
        counts[project.id] = {"facts": 0, "tasks": 0, "changes": 0, "meetings": 0, "pending": 0}
    for fact in facts:
        counts.setdefault(fact.project_id, {})["facts"] = counts.get(fact.project_id, {}).get("facts", 0) + 1
    for project_id, count in task_counts.items():
        if project_id in counts:
            counts[project_id]["tasks"] = count
    for project_id, count in change_counts.items():
        if project_id in counts:
            counts[project_id]["changes"] = count
    meeting_ids: dict[str, set[str]] = {project.id: set() for project in projects}
    for link in links:
        if link.project_id in meeting_ids:
            meeting_ids[link.project_id].add(link.meeting_id)
    for proposal in pending:
        if proposal.project_id in meeting_ids:
            meeting_ids[proposal.project_id].add(proposal.meeting_id)
    for project_id, ids in meeting_ids.items():
        counts[project_id]["meetings"] = len(ids)
    for proposal in pending:
        if proposal.project_id in counts:
            counts[proposal.project_id]["pending"] += 1

    result = []
    for project in projects:
        items = fact_groups.get(project.id, [])
        result.append(
            {
                "id": project.id,
                "name": project.name,
                "goal": project.goal,
                "status": project.status,
                "highlights": [
                    {"label": fact.label, "value": fact.value, "status": fact.status}
                    for fact in items[:4]
                ],
                "counts": counts.get(project.id, {}),
                "updated_at": _fmt(project.updated_at),
            }
        )
    return result


def get_project(db: Session, project_id: str) -> dict:
    project = db.get(Project, project_id)
    if project is None:
        raise AppError(ErrorCode.PROJECT_NOT_FOUND, f"项目 {project_id} 不存在", http_status=404)
    facts = db.scalars(
        select(ProjectFact).where(ProjectFact.project_id == project_id).order_by(ProjectFact.id)
    ).all()
    tasks = db.scalars(
        select(ProjectTask).where(ProjectTask.project_id == project_id).order_by(ProjectTask.id)
    ).all()
    changes = db.scalars(
        select(ProjectChange)
        .where(ProjectChange.project_id == project_id)
        .order_by(ProjectChange.id.desc())
    ).all()
    links = db.scalars(select(ProjectMeeting).where(ProjectMeeting.project_id == project_id)).all()
    pending_proposals = list_proposals(db, project_id=project_id, pending_only=True)
    pending_count: dict[str, int] = {}
    for proposal in pending_proposals:
        pending_count[proposal["meeting_id"]] = pending_count.get(proposal["meeting_id"], 0) + 1
    linked_ids = {link.meeting_id for link in links}
    source_ids = linked_ids | set(pending_count)
    meetings = []
    if source_ids:
        meetings = db.scalars(
            select(Meeting).where(Meeting.id.in_(source_ids), Meeting.deleted.is_(False))
        ).all()

    # 标题只补齐到本项目真正引用到的会议，不再整表读一遍
    title_ids = (
        source_ids
        | {fact.source_meeting_id for fact in facts if fact.source_meeting_id}
        | {task.meeting_id for task in tasks if task.meeting_id}
        | {change.meeting_id for change in changes if change.meeting_id}
    )
    title_map = (
        {
            row.id: row.title
            for row in db.scalars(select(Meeting).where(Meeting.id.in_(title_ids))).all()
        }
        if title_ids
        else {}
    )
    return {
        "id": project.id,
        "name": project.name,
        "goal": project.goal,
        "scope": project.scope,
        "status": project.status,
        "facts": [
            {
                "id": fact.id,
                "category": fact.category,
                "label": fact.label,
                "value": fact.value,
                "status": fact.status,
                "source_meeting_id": fact.source_meeting_id,
                "source_meeting_title": title_map.get(fact.source_meeting_id, ""),
                "evidence_quote": fact.evidence_quote,
                "note": fact.note,
                "updated_at": _fmt(fact.updated_at),
            }
            for fact in facts
        ],
        "tasks": [
            {
                "id": task.id,
                "text": task.text,
                "owner": task.owner,
                "owner_status": task.owner_status,
                "due": task.due,
                "due_status": task.due_status,
                "done": bool(task.done),
                "meeting_id": task.meeting_id,
                "meeting_title": title_map.get(task.meeting_id, ""),
                "evidence_quote": task.evidence_quote,
            }
            for task in tasks
        ],
        "changes": [
            {
                "id": change.id,
                "kind": change.kind,
                "label": change.label,
                "old_value": change.old_value,
                "new_value": change.new_value,
                "reason": change.reason,
                "meeting_id": change.meeting_id,
                "meeting_title": title_map.get(change.meeting_id, ""),
                "created_at": _fmt(change.created_at),
            }
            for change in changes
        ],
        "meetings": [
            {
                "id": row.id,
                "title": row.title,
                "date": row.meeting_date.isoformat(),
                "pending_count": pending_count.get(row.id, 0),
            }
            for row in sorted(meetings, key=lambda item: item.meeting_date)
        ],
        "pending_proposals": pending_proposals,
        "updated_at": _fmt(project.updated_at),
    }


def meeting_bundle(db: Session, meeting_id: str) -> dict:
    """会议详情页用：这场会议关联的项目 + 它的待写入提案 + 可选项。"""
    minutes_service._require_meeting(db, meeting_id)
    links = db.scalars(select(ProjectMeeting).where(ProjectMeeting.meeting_id == meeting_id)).all()
    projects = [get_project(db, link.project_id) for link in links]
    return {
        "projects": [{"id": item["id"], "name": item["name"]} for item in projects],
        "proposals": list_proposals(db, meeting_id=meeting_id),
        "all_projects": [{"id": row.id, "name": row.name} for row in db.scalars(select(Project)).all()],
    }


# ---------------------------------------------------------------- 内部工具

def _link(db: Session, project_id: str, meeting_id: str) -> None:
    exists = db.scalar(
        select(func.count()).select_from(ProjectMeeting).where(
            ProjectMeeting.project_id == project_id, ProjectMeeting.meeting_id == meeting_id
        )
    ) or 0
    if not exists:
        db.add(ProjectMeeting(project_id=project_id, meeting_id=meeting_id))
        # 同一事务里可能被再调一次（新建项目后立刻写内容），先 flush 让后一次查得到
        db.flush()


def _strip_project_prefix(name: str, value: str) -> str:
    text = (value or "").strip()
    prefix = f"{name}："
    return text[len(prefix):].strip() if text.startswith(prefix) else text


_PROJECT_ID_ATTEMPTS = 6


def _create_project(db: Session, *, name: str, goal: str, scope: str) -> Project:
    """插入项目；主键冲突时在 savepoint 内重算编号重试。

    `max(编号)+1` 在并发请求下可能算出同一个 p-xx。直接依赖主键约束，
    冲突只回滚这一条插入，不连累外层已改的提案/审计；最多重试 6 次。
    """
    last_error: IntegrityError | None = None
    for _ in range(_PROJECT_ID_ATTEMPTS):
        project = Project(id=_next_project_id(db), name=name, goal=goal, scope=scope)
        try:
            with db.begin_nested():
                db.add(project)
                db.flush()
        except IntegrityError as exc:
            last_error = exc
            continue
        return project
    if last_error is not None:
        logger.warning("项目编号连续冲突，最后一条错误：%s", last_error)
    raise AppError(
        ErrorCode.REVISION_CONFLICT,
        "项目编号连续冲突，暂时无法新建项目，请稍后重试",
        detail="项目编号在并发下连续冲突",
        http_status=409,
    )


def _next_project_id(db: Session) -> str:
    existing = db.scalars(select(Project.id)).all()
    numbers = [int(value.split("-")[1]) for value in existing if value.startswith("p-") and value[2:].isdigit()]
    return f"p-{max(numbers) + 1:02d}" if numbers else "p-01"


def _proposal_out(db: Session, proposal: ProjectProposal) -> dict:
    meeting = db.get(Meeting, proposal.meeting_id)
    project = db.get(Project, proposal.project_id) if proposal.project_id else None
    return {
        "id": proposal.id,
        "meeting_id": proposal.meeting_id,
        "meeting_title": meeting.title if meeting else "",
        "project_id": proposal.project_id,
        "project_name": project.name if project else proposal.project_name,
        "kind": proposal.kind,
        "label": proposal.label,
        "value": proposal.value,
        "old_value": proposal.old_value,
        "status": proposal.status,
        "note": proposal.note,
    }


def _fmt(value: datetime | None) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M") if value else ""
