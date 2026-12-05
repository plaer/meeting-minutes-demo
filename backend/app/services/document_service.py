"""原文导入：落库、算哈希与 token、重建分句。"""

from __future__ import annotations

import hashlib

from sqlalchemy.orm import Session

from app.models.meeting import MeetingDocument
from app.services import segment_service, text_utils


def attach(db: Session, meeting_id: str, content: str) -> MeetingDocument:
    """给会议挂上原文；重复导入同一场会议会覆盖并重建分句。"""
    text = content.strip()
    digest = hashlib.sha256(text_utils.normalize(text).encode("utf-8")).hexdigest()
    document = MeetingDocument(
        meeting_id=meeting_id,
        content=text,
        content_hash=digest,
        char_count=len(text),
        token_estimate=text_utils.estimate_tokens(text),
    )
    db.add(document)
    segment_service.rebuild(db, meeting_id, text)
    db.flush()
    return document


def replace(db: Session, meeting_id: str, content: str) -> MeetingDocument:
    """改写已有原文（T2 的转写校对）：原地更新，分句按新文本重建。"""
    from sqlalchemy import select

    text = content.strip()
    digest = hashlib.sha256(text_utils.normalize(text).encode("utf-8")).hexdigest()
    document = db.scalar(
        select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id)
    )
    if document is None:
        return attach(db, meeting_id, text)
    document.content = text
    document.content_hash = digest
    document.char_count = len(text)
    document.token_estimate = text_utils.estimate_tokens(text)
    segment_service.rebuild(db, meeting_id, text)
    db.flush()
    return document
