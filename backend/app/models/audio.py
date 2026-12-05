"""录音域 ORM：一条会议对应一份音频资产。

T2 的核心约束是「原录音和初始转写永远保留」：`initial_transcript` 写入后
不变，用户改过的文字落在 `meeting_document.content`，转写状态由
`transcript_status` 控制（draft → corrected → confirmed）。只有 confirmed
才允许进入分析，避免把识别错误直接喂给模型。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UTCDateTime, utcnow


class TranscriptStatus:
    DRAFT = "draft"          # 初始转写，未经人工校对
    CORRECTED = "corrected"  # 人工改过，但还没点确认
    CONFIRMED = "confirmed"  # 确认过的文字，可以进入分析
    FAILED = "failed"        # 转写失败，可重试


class AudioAsset(Base):
    __tablename__ = "audio_asset"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meeting_id: Mapped[str] = mapped_column(
        ForeignKey("meeting.id", ondelete="CASCADE"), unique=True, index=True
    )
    filename: Mapped[str] = mapped_column(String(200), default="")
    stored_name: Mapped[str] = mapped_column(String(120), default="")
    mime: Mapped[str] = mapped_column(String(80), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    duration_sec: Mapped[float] = mapped_column(Float, default=0.0)

    provider: Mapped[str] = mapped_column(String(32), default="")
    model: Mapped[str] = mapped_column(String(64), default="")

    initial_transcript: Mapped[str] = mapped_column(Text, default="")
    # 识别片段与置信度：前端据此提示「这几句可能听不清」
    segments: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    transcript_status: Mapped[str] = mapped_column(String(16), default=TranscriptStatus.DRAFT)
    asr_error: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
