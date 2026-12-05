"""v1 路由聚合：新增模块只在这里挂一行。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import meetings, minutes, projects, system

api_router = APIRouter()
api_router.include_router(system.router)
api_router.include_router(meetings.router)
api_router.include_router(minutes.router)
api_router.include_router(projects.router)

__all__ = ["api_router"]
