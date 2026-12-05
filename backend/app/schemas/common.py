"""统一响应包体与分页工具。

所有接口返回 `{code, message, data, trace_id}`；业务错误走 `fail()`，
由前端拦截器统一拆包与抛错。
"""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse

from app.core.context import get_trace_id


def ok(data: Any) -> dict:
    """成功响应。"""
    return {"code": 0, "message": "ok", "data": data, "trace_id": get_trace_id()}


def page(items: list, total: int, page_no: int, page_size: int) -> dict:
    """分页响应。"""
    return {
        "items": items,
        "total": total,
        "page": page_no,
        "page_size": page_size,
    }


def fail(code: int, message: str, http_status: int = 400) -> JSONResponse:
    """业务错误：HTTP 状态码 + 统一包体，前者给工具链，后者给前端。"""
    return JSONResponse(
        status_code=http_status,
        content={"code": code, "message": message, "data": None, "trace_id": get_trace_id()},
    )
