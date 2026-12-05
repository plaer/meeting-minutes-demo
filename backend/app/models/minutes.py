"""纪要域 ORM：纪要头 + 条目（结论 / 待确认 / 行动项共用一张表）。

条目用 `item_type` 区分三类：
- `decision`   已确定结论
- `open_issue` 待确认议题
- `action`     行动项（`owner` / `due` 带三态，`done` 管完成态）

`evidence_*` 存的是**原文引用 + 偏移**，偏移统一按 UTF-16 码元计算，前端
可以直接拿来 `slice`，见 `services/text_utils.py` 的说明。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, utcnow


class ItemType:
    DECISION = "decision"
    OPEN_ISSUE = "open_issue"
    ACTION = "action"


class FieldStatus:
    """三态：原文明确 / 原文未提及 / 需人工确认。"""

    CONFIRMED = "明确"
    ABSENT = "未提及"
    PENDING = "待确认"


class TraceStatus:
    EXACT = "exact"
    NORMALIZED = "normalized"
    FUZZY = "fuzzy"
    UNRESOLVED = "unresolved"


class Minutes(Base):
    __tablename__ = "minutes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(
        ForeignKey("meeting.id", ondelete="CASCADE"), unique=True, index=True
    )
    summary: Mapped[str] = mapped_column(Text, default="")
    revision_no: Mapped[int] = mapped_column(Integer, default=0)
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    model_name: Mapped[str] = mapped_column(String(64), default="")
    extract_status: Mapped[str] = mapped_column(String(16), default="none")  # none/ok/partial/failed
    warnings: Mapped[str] = mapped_column(Text, default="[]")  # JSON 数组
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    items: Mapped[list["MinutesItem"]] = relationship(
        back_populates="minutes", cascade="all, delete-orphan", order_by="MinutesItem.position"
    )


class MinutesItem(Base):
    __tablename__ = "minutes_item"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    meeting_id: Mapped[str] = mapped_column(
        ForeignKey("meeting.id", ondelete="CASCADE"), index=True
    )
    minutes_id: Mapped[int] = mapped_column(
        ForeignKey("minutes.id", ondelete="CASCADE"), index=True
    )
    item_type: Mapped[str] = mapped_column(String(16), index=True)
    text: Mapped[str] = mapped_column(Text, default="")

    # 行动项三要素：owner / due 各自带状态，禁止脑补的落点就在这两个字段
    owner: Mapped[str] = mapped_column(String(50), default="")
    owner_status: Mapped[str] = mapped_column(String(16), default=FieldStatus.ABSENT)
    due: Mapped[str] = mapped_column(String(50), default="")
    due_date: Mapped[str] = mapped_column(String(16), default="")  # 推算出的 ISO 日期
    due_status: Mapped[str] = mapped_column(String(16), default=FieldStatus.ABSENT)
    due_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    done: Mapped[bool] = mapped_column(Boolean, default=False)

    # 溯源
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    evidence_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace_status: Mapped[str] = mapped_column(String(16), default=TraceStatus.UNRESOLVED)

    note: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    minutes: Mapped[Minutes] = relationship(back_populates="items")
