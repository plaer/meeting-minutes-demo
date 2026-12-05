"""录音入口：上传 / 转写 / 校对 / 确认。

一次上传的生命周期：
1. 落盘临时文件 → 校验 WAVE 格式 → ASR；
2. 用转写文本建会议（此时文字状态 `draft`，原录音和初始转写都保留）；
3. 人工修改走 `update_transcript`（状态 `corrected`）；
4. 点确认走 `confirm_transcript`（状态 `confirmed`），之后才允许抽取。

识别失败不删音频：把 `transcript_status` 记为 `failed`，重试时复用同一份录音。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.models.audio import AudioAsset, TranscriptStatus
from app.models.logs import AuditLog
from app.models.meeting import MeetingDocument
from app.schemas.meeting import MeetingCreate
from app.services import asr_service, document_service, minutes_service

logger = logging.getLogger("app.audio")

_MIN_CONFIRM_CHARS = 50


_AUDIO_PENDING_TEXT = "（录音已上传，机器转写失败，请在校对页重试或手动补录文字）"


def create_with_audio(
    db: Session,
    *,
    title: str,
    held_at: datetime,
    participants: list[str],
    filename: str,
    content: bytes,
) -> dict:
    """上传一份 WAV：先建会议并保留录音，再转写；转写失败只标记 failed，可重试。"""
    _check_size(content)
    suffix = Path(filename).suffix.lower()
    if suffix != ".wav":
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            "目前只支持 WAV 录音",
            detail="浏览器内录制会自动转成 WAV；外部音频请先转成 16k 单声道 WAV",
        )

    digest = hashlib.sha256(content).hexdigest()
    temp = settings.audio_path / f"tmp-{digest[:12]}-{uuid.uuid4().hex[:8]}.wav"
    temp.parent.mkdir(parents=True, exist_ok=True)
    temp.write_bytes(content)
    try:
        # 格式校验在建会之前：坏文件不留下半个会议
        asr_service.validate_wav(temp)
        duration = asr_service._wav_duration(temp)

        meeting = minutes_service.create_meeting(
            db,
            MeetingCreate(
                title=title,
                held_at=held_at,
                participants=participants,
                transcript=_AUDIO_PENDING_TEXT,
            ),
        )
        meeting_id = meeting["id"]

        stored_name = f"{meeting_id}-{digest[:8]}.wav"
        target = settings.audio_path / stored_name
        target.write_bytes(content)

        asset = AudioAsset(
            meeting_id=meeting_id,
            filename=filename,
            stored_name=stored_name,
            mime="audio/wav",
            size_bytes=len(content),
            sha256=digest,
            duration_sec=duration,
            provider=(settings.asr_provider or "").lower(),
            model=(
                settings.dashscope_asr_model
                if (settings.asr_provider or "").lower() == "dashscope"
                else settings.asr_model
            ),
            initial_transcript="",
            segments="[]",
            transcript_status=TranscriptStatus.FAILED,
            asr_error="",
        )
        db.add(asset)
        db.flush()

        try:
            result = asr_service.transcribe(temp, original_name=filename)
        except Exception as exc:  # noqa: BLE001  ASR 失败不能把录音和会议一起丢掉
            message = exc.message if isinstance(exc, AppError) else f"转写失败：{exc}"
            asset.transcript_status = TranscriptStatus.FAILED
            asset.asr_error = message
            db.add(
                AuditLog(
                    meeting_id=meeting_id,
                    item_id="",
                    action="upload_audio",
                    before_json="{}",
                    after_json=json.dumps(
                        {
                            "filename": filename,
                            "duration_sec": duration,
                            "provider": asset.provider,
                            "status": TranscriptStatus.FAILED,
                            "error": message,
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            db.commit()
            logger.warning("录音已保留但转写失败 %s：%s", meeting_id, message)
            return {"meeting": minutes_service.get_meeting(db, meeting_id), "audio": get_audio(db, meeting_id)}

        if not result.text.strip():
            asset.transcript_status = TranscriptStatus.FAILED
            asset.asr_error = "转写结果为空，请检查录音或重试"
            db.commit()
            return {"meeting": minutes_service.get_meeting(db, meeting_id), "audio": get_audio(db, meeting_id)}

        # 转写成功：占位稿替换成真实初稿
        document_service.replace(db, meeting_id, result.text)
        asset.duration_sec = result.duration_sec
        asset.provider = result.provider
        asset.model = result.model
        asset.initial_transcript = result.text
        asset.segments = json.dumps(result.segments, ensure_ascii=False)
        asset.transcript_status = TranscriptStatus.DRAFT
        asset.asr_error = result.warning
        db.add(
            AuditLog(
                meeting_id=meeting_id,
                item_id="",
                action="upload_audio",
                before_json="{}",
                after_json=json.dumps(
                    {
                        "filename": filename,
                        "duration_sec": result.duration_sec,
                        "provider": result.provider,
                        "chars": len(result.text),
                    },
                    ensure_ascii=False,
                ),
            )
        )
        db.commit()
        logger.info("录音建会 %s：%s（%.1fs，%d 字）", meeting_id, filename, result.duration_sec, len(result.text))
        return {"meeting": minutes_service.get_meeting(db, meeting_id), "audio": get_audio(db, meeting_id)}
    finally:
        temp.unlink(missing_ok=True)


def get_audio(db: Session, meeting_id: str) -> dict | None:
    asset = _require_asset(db, meeting_id, required=False)
    if asset is None:
        return None
    return {
        "meeting_id": asset.meeting_id,
        "filename": asset.filename,
        "url": f"/api/v1/meetings/{meeting_id}/audio/file",
        "mime": asset.mime,
        "size_bytes": asset.size_bytes,
        "duration_sec": asset.duration_sec,
        "provider": asset.provider,
        "model": asset.model,
        "initial_transcript": asset.initial_transcript,
        "segments": _load_segments(asset.segments),
        "transcript_status": asset.transcript_status,
        "asr_error": asset.asr_error,
        "created_at": _fmt(asset.created_at),
    }


def read_file(db: Session, meeting_id: str) -> Path:
    asset = _require_asset(db, meeting_id)
    path = settings.audio_path / asset.stored_name
    if not path.exists():
        raise AppError(
            ErrorCode.ASR_FAILED,
            "录音文件已不在磁盘上",
            detail=f"缺少 {path.name}，只能重新上传",
        )
    return path


def update_transcript(db: Session, meeting_id: str, text: str) -> dict:
    """人工修正转写：只改工作副本，初始转写原样保留。"""
    meeting = minutes_service._require_meeting(db, meeting_id)
    value = text.strip()
    if not value:
        raise AppError(ErrorCode.TEXT_EMPTY, "转写文字不能保存为空")
    if len(value) > settings.max_text_chars:
        raise AppError(
            ErrorCode.TEXT_TOO_LONG,
            f"文字超过 {settings.max_text_chars} 字上限",
            http_status=413,
        )
    document = db.scalar(select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id))
    before = document.content if document else ""
    if before == value:
        return {"meeting_id": meeting_id, "transcript": value, "audio": get_audio(db, meeting_id)}

    document_service.replace(db, meeting_id, value)
    asset = _require_asset(db, meeting_id, required=False)
    # 改过文字就要重新确认：确认过的是「当时那一版」，不是永久通行证
    if asset is not None:
        asset.transcript_status = TranscriptStatus.CORRECTED
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id="",
            action="edit_transcript",
            before_json=json.dumps({"chars": len(before)}, ensure_ascii=False),
            after_json=json.dumps({"chars": len(value)}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("校对转写 %s：%d → %d 字", meeting_id, len(before), len(value))
    return {
        "meeting_id": meeting_id,
        "transcript": value,
        "audio": get_audio(db, meeting_id),
    }


def confirm_transcript(db: Session, meeting_id: str) -> dict:
    """确认文字：确认后才允许抽取；未确认的会议抽取接口会给 40902。"""
    minutes_service._require_meeting(db, meeting_id)
    document = db.scalar(select(MeetingDocument).where(MeetingDocument.meeting_id == meeting_id))
    text = (document.content if document else "").strip()
    if len(text) < _MIN_CONFIRM_CHARS:
        raise AppError(
            ErrorCode.TEXT_TOO_SHORT,
            f"确认前请至少补到 {_MIN_CONFIRM_CHARS} 字（当前 {len(text)} 字）",
            detail="文字太短时抽取结果不可靠，请对照录音补全",
        )
    asset = _require_asset(db, meeting_id, required=False)
    if asset is None:
        return {"meeting_id": meeting_id, "transcript_status": "none", "transcript": text}

    asset.transcript_status = TranscriptStatus.CONFIRMED
    db.add(
        AuditLog(
            meeting_id=meeting_id,
            item_id="",
            action="confirm_transcript",
            before_json=json.dumps({"chars": len(text)}, ensure_ascii=False),
            after_json=json.dumps({"transcript_status": TranscriptStatus.CONFIRMED}, ensure_ascii=False),
        )
    )
    db.commit()
    logger.info("确认转写 %s（%d 字）", meeting_id, len(text))
    return {"meeting_id": meeting_id, "transcript_status": TranscriptStatus.CONFIRMED, "transcript": text}


def retry_transcribe(db: Session, meeting_id: str) -> dict:
    """转写失败后重试：复用原录音，不要求用户重新上传。"""
    minutes_service._require_meeting(db, meeting_id)
    asset = _require_asset(db, meeting_id)
    path = settings.audio_path / asset.stored_name
    if not path.exists():
        raise AppError(ErrorCode.ASR_FAILED, "录音文件已不在磁盘上，需要重新上传")
    try:
        result = asr_service.transcribe(path, original_name=asset.filename)
    except AppError as exc:
        asset.transcript_status = TranscriptStatus.FAILED
        asset.asr_error = exc.message
        db.commit()
        raise
    if not result.text.strip():
        asset.transcript_status = TranscriptStatus.FAILED
        asset.asr_error = "转写结果为空，请检查录音或稍后重试"
        db.commit()
        raise AppError(ErrorCode.ASR_FAILED, asset.asr_error)

    # 重试得到的是新初稿，必须同时覆盖工作副本；否则校对页看到的还是旧文字，
    # 用户会以为重试没生效。初始转写也更新为本次结果，便于对照。
    document_service.replace(db, meeting_id, result.text)
    asset.initial_transcript = result.text
    asset.segments = json.dumps(result.segments, ensure_ascii=False)
    asset.provider = result.provider
    asset.model = result.model
    asset.transcript_status = TranscriptStatus.DRAFT
    asset.asr_error = result.warning
    db.commit()
    return get_audio(db, meeting_id)


def _require_asset(db: Session, meeting_id: str, *, required: bool = True) -> AudioAsset | None:
    asset = db.scalar(select(AudioAsset).where(AudioAsset.meeting_id == meeting_id))
    if asset is None and required:
        raise AppError(
            ErrorCode.ASR_FAILED,
            f"会议 {meeting_id} 没有关联录音",
            http_status=404,
        )
    return asset


def _check_size(content: bytes) -> None:
    if not content:
        raise AppError(ErrorCode.AUDIO_FORMAT, "上传的录音是空文件")
    if len(content) > settings.asr_max_bytes:
        raise AppError(
            ErrorCode.AUDIO_FORMAT,
            f"录音超过 {settings.asr_max_bytes // (1024 * 1024)}MB 上限",
            detail="请先切出需要整理的片段再上传",
        )


def _load_segments(raw: str) -> list[dict]:
    try:
        value = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, dict) and item.get("text"):
            result.append(
                {
                    "text": str(item.get("text", "")),
                    "confidence": float(item.get("confidence") or 0.0),
                }
            )
    return result


def _fmt(value: datetime | None) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M") if value else ""
