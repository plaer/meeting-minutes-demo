"""项目域 ORM：把多场会议里同一项工作的信息逐渐组织起来。

四张核心表：
- `project`        一项工作（名称、目标与范围）
- `project_fact`   当前情况的一条事实（label/value，保留来源会议与原文）
- `project_task`   关联到项目的任务（按「会议 + 条目」幂等）
- `project_change` 发展过程（谁在什么会议上把哪项从 A 改成 B）

`project_proposal` 是「拟写入」的中间态：模型整理出的更新必须先由人核对，
确认后才落成 fact / task / change。归属不明的提案允许 `project_id` 为空。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UTCDateTime, utcnow


class ProposalStatus:
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"   # 生成后纪要 / 转写又变了，旧提案不能再写入


class ProposalKind:
    FACT = "fact"                 # 更新 / 补充一条当前情况
    TASK = "task"                 # 新增一条关联任务
    NEW_PROJECT = "new_project"   # 独立的新工作 → 建议新建项目
    CONFLICT = "conflict"         # 与已有信息冲突，双方来源都保留
    UNRESOLVED = "unresolved"     # 归属不明，先留待确认


class FactStatus:
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    CONFLICT = "conflict"


class Project(Base):
    __tablename__ = "project"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    goal: Mapped[str] = mapped_column(Text, default="")
    scope: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ProjectFact(Base):
    __tablename__ = "project_fact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    category: Mapped[str] = mapped_column(String(32), default="其他")
    label: Mapped[str] = mapped_column(String(80), default="")
    value: Mapped[str] = mapped_column(Text, default="")
    source_meeting_id: Mapped[str] = mapped_column(String(16), default="")
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default=FactStatus.ACTIVE)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ProjectTask(Base):
    __tablename__ = "project_task"
    __table_args__ = (UniqueConstraint("project_id", "meeting_id", "item_id", name="uq_project_task_source"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    meeting_id: Mapped[str] = mapped_column(String(16), default="")
    item_id: Mapped[str] = mapped_column(String(32), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    owner: Mapped[str] = mapped_column(String(50), default="")
    owner_status: Mapped[str] = mapped_column(String(16), default="未提及")
    due: Mapped[str] = mapped_column(String(50), default="")
    due_status: Mapped[str] = mapped_column(String(16), default="未提及")
    done: Mapped[int] = mapped_column(Integer, default=0)
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ProjectChange(Base):
    __tablename__ = "project_change"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), default="fact")
    label: Mapped[str] = mapped_column(String(80), default="")
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    meeting_id: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ProjectMeeting(Base):
    __tablename__ = "project_meeting"
    __table_args__ = (UniqueConstraint("project_id", "meeting_id", name="uq_project_meeting"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.id", ondelete="CASCADE"), index=True
    )
    meeting_id: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ProjectProposal(Base):
    __tablename__ = "project_proposal"
    __table_args__ = (UniqueConstraint("meeting_id", "dedupe_key", name="uq_proposal_dedupe"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(String(16), index=True)
    project_id: Mapped[str] = mapped_column(String(16), default="", index=True)
    project_name: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(16), default=ProposalKind.FACT)
    category: Mapped[str] = mapped_column(String(32), default="其他")
    label: Mapped[str] = mapped_column(String(80), default="")
    value: Mapped[str] = mapped_column(Text, default="")
    old_value: Mapped[str] = mapped_column(Text, default="")
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    source_item_id: Mapped[str] = mapped_column(String(32), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default=ProposalStatus.PENDING, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(48), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
