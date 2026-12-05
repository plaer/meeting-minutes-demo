"""系统路由：健康检查、时间、模型连通性自检。"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter

from app.core.config import settings
from app.core.context import get_trace_id
from app.core.errors import AppError
from app.schemas.common import ok

router = APIRouter(tags=["system"])


def _utc_offset(now: datetime) -> str:
    total = int((now.utcoffset() or timedelta()).total_seconds())
    sign = "-" if total < 0 else "+"
    hours, minutes = divmod(abs(total) // 60, 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


@router.get("/time", summary="当前服务器时间")
def current_time() -> dict:
    now = datetime.now().astimezone()
    return ok(
        {
            "iso": now.isoformat(timespec="seconds"),
            "date": now.date().isoformat(),
            "time": now.strftime("%H:%M:%S"),
            "timestamp": int(now.timestamp()),
            "timezone": _utc_offset(now),
        }
    )


@router.get("/llm/status", summary="模型连通性自检")
def llm_status() -> dict:
    """只报告配置，不发起真实调用（避免每次刷页面都烧 token）。"""
    return ok(
        {
            "provider": settings.llm_provider,
            "model": settings.llm_model,
            "base_url": settings.llm_base_url,
            "has_key": bool(settings.llm_api_key),
            "json_mode": not settings.llm_use_json_schema,
            "chunk_tokens": settings.chunk_tokens,
            "fuzzy_threshold": settings.fuzzy_threshold,
            "decision_guard": settings.decision_guard,
            "trace_id": get_trace_id(),
        }
    )


__all__ = ["router", "AppError"]
