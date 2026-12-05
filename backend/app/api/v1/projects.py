"""项目路由：项目列表 / 详情、会议→项目提案、提案接受与拒绝。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.common import ok
from app.schemas.project import ProposalDecision
from app.services import project_service

router = APIRouter(tags=["projects"])


@router.get("/projects", summary="项目列表")
def list_projects(db: Session = Depends(get_db)):
    return ok(project_service.list_projects(db))


@router.get("/projects/{project_id}", summary="项目详情：当前情况、任务、发展过程")
def get_project(project_id: str, db: Session = Depends(get_db)):
    return ok(project_service.get_project(db, project_id))


@router.get("/meetings/{meeting_id}/projects", summary="这场会议关联的项目与提案")
def meeting_projects(meeting_id: str, db: Session = Depends(get_db)):
    return ok(project_service.meeting_bundle(db, meeting_id))


@router.post("/meetings/{meeting_id}/project-proposals", summary="分析会议条目，生成待确认的项目更新")
def analyze(meeting_id: str, db: Session = Depends(get_db)):
    return ok(project_service.analyze(db, meeting_id))


@router.get("/meetings/{meeting_id}/project-proposals", summary="查看这场会议的项目提案")
def proposals(
    meeting_id: str,
    pending_only: bool = Query(False, description="只看还没处理的"),
    db: Session = Depends(get_db),
):
    return ok(
        project_service.list_proposals(db, meeting_id=meeting_id, pending_only=pending_only)
    )


@router.post("/project-proposals/{proposal_id}/accept", summary="确认写入项目")
def accept(
    proposal_id: int,
    payload: ProposalDecision | None = None,
    db: Session = Depends(get_db),
):
    return ok(project_service.decide(db, proposal_id, accept=True, payload=payload))


@router.post("/project-proposals/{proposal_id}/reject", summary="不写入，保留为历史")
def reject(proposal_id: int, db: Session = Depends(get_db)):
    return ok(project_service.decide(db, proposal_id, accept=False))
