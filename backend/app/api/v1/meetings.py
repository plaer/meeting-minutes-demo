"""会议路由：列表、详情、新建、录音、转写、生成纪要、导出、审计。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.logs import AuditLog
from app.schemas.common import ok, page
from app.schemas.meeting import MeetingCreate, TranscriptPatch
from app.schemas.minutes import ExtractRequest
from app.services import audio_service, minutes_service

router = APIRouter(prefix="/meetings", tags=["meetings"])


@router.get("", summary="会议列表")
def list_meetings(
    keyword: str = Query("", max_length=50, description="按标题、主题、文档名或参与人模糊匹配"),
    status: str = Query("", description="completed / processing / draft，留空为全部"),
    page_no: int = Query(1, ge=1, alias="page", description="页码，从 1 开始"),
    page_size: int = Query(10, ge=1, le=50, description="每页条数"),
    include_failed: bool = Query(
        False, description="是否包含录音转写失败的占位会议（默认隐藏，数据仍保留）"
    ),
    db: Session = Depends(get_db),
):
    items, total = minutes_service.list_meetings(
        db, keyword=keyword, status=status, page_no=page_no, page_size=page_size,
        include_failed=include_failed,
    )
    payload = page(items, total, page_no, page_size)
    payload["failed_count"] = minutes_service.count_failed_audio_meetings(db)
    return ok(payload)


@router.get("/stats", summary="会议库统计（首页四格）")
def meeting_stats(db: Session = Depends(get_db)):
    """一次 SQL 聚合返回场次 / 条目 / 时长 / 参会人次，替代前端翻页累计。"""
    return ok(minutes_service.meeting_stats(db))


@router.post("/audio", summary="上传录音并转写建会", status_code=201)
async def upload_audio(
    file: UploadFile = File(..., description="16k 单声道 WAV；浏览器录制会自动转成 WAV"),
    title: str = Form(..., max_length=100),
    held_at: datetime = Form(...),
    participants: str = Form("", description="参会人，逗号分隔"),
    db: Session = Depends(get_db),
):
    content = await file.read()
    names = [name.strip() for name in participants.split(",") if name.strip()]
    return ok(
        audio_service.create_with_audio(
            db,
            title=title,
            held_at=held_at,
            participants=names,
            filename=file.filename or "recording.wav",
            content=content,
        )
    )


@router.get("/{meeting_id}/audio", summary="录音与转写信息")
def get_audio(meeting_id: str, db: Session = Depends(get_db)):
    minutes_service._require_meeting(db, meeting_id)
    return ok(audio_service.get_audio(db, meeting_id))


@router.get("/{meeting_id}/audio/file", summary="原始录音（可回放）")
def audio_file(meeting_id: str, db: Session = Depends(get_db)):
    minutes_service._require_meeting(db, meeting_id)
    path = audio_service.read_file(db, meeting_id)
    return FileResponse(path, media_type="audio/wav", filename=path.name)


@router.post("/{meeting_id}/audio/retry", summary="转写失败后重试（复用原录音）")
def retry_audio(meeting_id: str, db: Session = Depends(get_db)):
    return ok(audio_service.retry_transcribe(db, meeting_id))


@router.patch("/{meeting_id}/transcript", summary="校对转写文字（保留初始转写）")
def patch_transcript(meeting_id: str, payload: TranscriptPatch, db: Session = Depends(get_db)):
    return ok(audio_service.update_transcript(db, meeting_id, payload.text))


@router.post("/{meeting_id}/transcript/confirm", summary="确认文字，之后才允许分析")
def confirm_transcript(meeting_id: str, db: Session = Depends(get_db)):
    return ok(audio_service.confirm_transcript(db, meeting_id))


@router.get("/{meeting_id}", summary="会议详情（含原文）")
def get_meeting(meeting_id: str, db: Session = Depends(get_db)):
    return ok(minutes_service.get_meeting(db, meeting_id))


@router.post("", summary="手动新建会议", status_code=201)
def create_meeting(payload: MeetingCreate, db: Session = Depends(get_db)):
    return ok(minutes_service.create_meeting(db, payload))


@router.delete("/{meeting_id}", summary="删除会议（软删除，可恢复）")
def delete_meeting(
    meeting_id: str,
    title: str = Query(..., description="必须与会议标题完全一致，用于防误删"),
    db: Session = Depends(get_db),
):
    return ok(minutes_service.delete_meeting(db, meeting_id, title))


@router.post("/{meeting_id}/restore", summary="恢复误删的会议")
def restore_meeting(meeting_id: str, db: Session = Depends(get_db)):
    return ok(minutes_service.restore_meeting(db, meeting_id))


@router.post("/{meeting_id}/extract", summary="生成 / 重新生成纪要")
def extract(meeting_id: str, payload: ExtractRequest | None = None, db: Session = Depends(get_db)):
    force = True if payload is None else payload.force
    return ok(minutes_service.extract(db, meeting_id, force=force))


@router.get("/{meeting_id}/export", summary="导出纪要（markdown / json / docx / xlsx）")
def export(
    meeting_id: str,
    fmt: str = Query("markdown", alias="format", pattern="^(markdown|json|docx|xlsx)$"),
    db: Session = Depends(get_db),
):
    return ok(minutes_service.export(db, meeting_id, fmt))


@router.get("/{meeting_id}/audit", summary="编辑审计记录")
def audit(meeting_id: str, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.meeting_id == meeting_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).all()
    return ok(
        [
            {
                "id": row.id,
                "action": row.action,
                "item_id": row.item_id,
                "before": row.before_json,
                "after": row.after_json,
                "created_at": row.created_at.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            }
            for row in rows
        ]
    )
