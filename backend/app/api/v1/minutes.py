"""纪要路由：读取、条目修正、行动项勾选。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.common import ok
from app.schemas.minutes import ItemPatch, SummaryPatch, TodoPatch
from app.services import minutes_service

router = APIRouter(prefix="/meetings", tags=["minutes"])


@router.get("/{meeting_id}/minutes", summary="会议纪要")
def get_minutes(meeting_id: str, db: Session = Depends(get_db)):
    return ok(minutes_service.get_minutes(db, meeting_id))


@router.patch("/{meeting_id}/minutes/items/{item_id}", summary="人工修正条目")
def patch_item(meeting_id: str, item_id: str, payload: ItemPatch, db: Session = Depends(get_db)):
    return ok(minutes_service.update_item(db, meeting_id, item_id, payload))


@router.patch("/{meeting_id}/minutes/summary", summary="人工改写摘要")
def patch_summary(
    meeting_id: str, payload: SummaryPatch, db: Session = Depends(get_db)
):
    return ok(minutes_service.update_summary(db, meeting_id, payload))


@router.post("/{meeting_id}/minutes/items/{item_id}/promote", summary="待确认议题确认成结论")
def promote_issue(
    meeting_id: str,
    item_id: str,
    revision_no: int | None = Query(None, description="客户端持有的版本号，不一致则 409"),
    db: Session = Depends(get_db),
):
    return ok(minutes_service.promote_issue(db, meeting_id, item_id, revision_no))


@router.delete("/{meeting_id}/minutes/items/{item_id}", summary="删除条目（可撤销）")
def delete_item(
    meeting_id: str,
    item_id: str,
    revision_no: int | None = Query(None, description="客户端持有的版本号，不一致则 409"),
    db: Session = Depends(get_db),
):
    return ok(minutes_service.delete_item(db, meeting_id, item_id, revision_no))


@router.post("/{meeting_id}/minutes/items/{item_id}/undo", summary="撤销最近一次删除")
def undo_delete_item(meeting_id: str, item_id: str, db: Session = Depends(get_db)):
    return ok(minutes_service.undo_delete_item(db, meeting_id, item_id))


@router.patch("/{meeting_id}/minutes/actions/{item_id}", summary="勾选行动项完成态")
def patch_action(meeting_id: str, item_id: str, payload: TodoPatch, db: Session = Depends(get_db)):
    return ok(minutes_service.toggle_action(db, meeting_id, item_id, payload.done, payload.revision_no))


@router.patch("/{meeting_id}/minutes/todos/{todo_id}", summary="兼容旧前端：勾选待办")
def patch_todo(meeting_id: str, todo_id: str, payload: TodoPatch, db: Session = Depends(get_db)):
    return ok(minutes_service.toggle_action(db, meeting_id, todo_id, payload.done, payload.revision_no))
