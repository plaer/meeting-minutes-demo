"""分句：把原文切成带偏移的片段，落库供溯源面板定位。

分段只做一次（导入原文时），抽取时不再重切；这样条目偏移与片段偏移始终
基于同一份原文，改提示词也不会让历史高亮漂移。
"""

from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.meeting import MeetingSegment
from app.services import text_utils


def rebuild(db: Session, meeting_id: str, content: str) -> int:
    """重建某场会议的分句，返回片段数。"""
    db.execute(delete(MeetingSegment).where(MeetingSegment.meeting_id == meeting_id))
    segments = text_utils.split_sentences(content)
    for seq, sentence in enumerate(segments):
        db.add(
            MeetingSegment(
                meeting_id=meeting_id,
                seq=seq,
                start_offset=sentence.start,
                end_offset=sentence.end,
                text=sentence.text,
            )
        )
    return len(segments)
