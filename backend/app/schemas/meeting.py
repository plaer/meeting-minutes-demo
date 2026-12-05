"""会议出入参契约。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class MeetingCreate(BaseModel):
    """手动新建会议：主题 + 时间 + 可选参会人 + 原文。"""

    title: str = Field(..., min_length=1, max_length=100, description="会议主题")
    held_at: datetime = Field(..., description="会议时间（ISO 8601）")
    participants: list[str] = Field(default_factory=list, description="参会人姓名")
    transcript: str = Field(..., min_length=1, description="会议原文")


class Participant(BaseModel):
    name: str
    role: str = "参会人"


class MeetingListItem(BaseModel):
    id: str
    title: str
    topic: str
    date: str
    start_time: str
    duration_min: int
    status: str
    location: str
    doc_name: str
    participants_count: int
    items_count: int


class MeetingDetail(MeetingListItem):
    participants: list[Participant] = Field(default_factory=list)
    transcript: str = ""
    char_count: int = 0
    has_minutes: bool = False
    extract_status: str = "none"
    transcript_status: str = "none"  # none / draft / corrected / confirmed / failed
    audio: dict | None = None


class TranscriptPatch(BaseModel):
    """转写校对：只改工作副本，初始转写留在 audio_asset 里。"""

    text: str = Field(..., min_length=1, max_length=100_000)

    @field_validator("text")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("转写文字不能为空")
        return value
