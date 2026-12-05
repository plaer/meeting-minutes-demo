"""统一业务错误：错误码、异常族与 FastAPI 异常处理器。

设计约定：
- 业务异常只抛 `AppError` 子类，路由层不写 try/except；
- 每个错误码带固定 HTTP 状态，前端拦截器只认 `code`；
- `detail` 只放可展示给用户的补救建议，不放堆栈。
"""

from __future__ import annotations

import logging
from enum import IntEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.context import get_trace_id

logger = logging.getLogger("app.error")


class ErrorCode(IntEnum):
    OK = 0

    # 入参类
    BAD_REQUEST = 40001          # 参数校验失败
    TEXT_EMPTY = 40002           # 原文为空
    TEXT_TOO_SHORT = 40003       # 原文过短，无法抽取
    TEXT_TOO_LONG = 40004       # 原文超长
    AUDIO_FORMAT = 40005         # 录音格式不支持（T2 仅收 16k 单声道 WAV）

    # 资源类
    MEETING_NOT_FOUND = 40401
    MINUTES_NOT_FOUND = 40402
    ITEM_NOT_FOUND = 40403
    PROJECT_NOT_FOUND = 40404
    PROPOSAL_NOT_FOUND = 40405

    # 并发 / 状态类
    REVISION_CONFLICT = 40901    # 纪要已被别处修改
    TRANSCRIPT_UNCONFIRMED = 40902  # 文字还没确认，不允许进入分析

    # 模型 / 语音类
    LLM_UNAVAILABLE = 50201      # 模型服务不可用 / 超时 / 鉴权失败
    LLM_BAD_OUTPUT = 50202       # 模型输出无法解析
    ASR_FAILED = 50203           # 语音转写失败

    # 兜底
    INTERNAL = 50000


_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.BAD_REQUEST: 400,
    ErrorCode.TEXT_EMPTY: 400,
    ErrorCode.TEXT_TOO_SHORT: 400,
    ErrorCode.TEXT_TOO_LONG: 413,
    ErrorCode.AUDIO_FORMAT: 400,
    ErrorCode.MEETING_NOT_FOUND: 404,
    ErrorCode.MINUTES_NOT_FOUND: 404,
    ErrorCode.ITEM_NOT_FOUND: 404,
    ErrorCode.PROJECT_NOT_FOUND: 404,
    ErrorCode.PROPOSAL_NOT_FOUND: 404,
    ErrorCode.REVISION_CONFLICT: 409,
    ErrorCode.TRANSCRIPT_UNCONFIRMED: 409,
    ErrorCode.LLM_UNAVAILABLE: 502,
    ErrorCode.LLM_BAD_OUTPUT: 502,
    ErrorCode.ASR_FAILED: 502,
    ErrorCode.INTERNAL: 500,
}


class AppError(Exception):
    """业务异常基类：`message` 面向用户，`detail` 面向排查。"""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        detail: str = "",
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.http_status = http_status or _HTTP_STATUS.get(code, 400)

    def to_body(self) -> dict[str, Any]:
        return {
            "code": int(self.code),
            "message": self.message,
            "data": {"detail": self.detail} if self.detail else None,
            "trace_id": get_trace_id(),
        }


def _body(code: int, message: str, data: Any = None) -> dict[str, Any]:
    return {"code": code, "message": message, "data": data, "trace_id": get_trace_id()}


def install_error_handlers(app: FastAPI) -> None:
    """注册全局异常处理，保证任何路径返回的都是统一包体。"""

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        logger.warning("AppError %s: %s | %s", exc.code.name, exc.message, exc.detail)
        return JSONResponse(status_code=exc.http_status, content=exc.to_body())

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 只挑第一条，中文提示比 pydantic 原文好懂得多
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        reason = first.get("msg", "参数不合法")
        message = f"参数校验失败：{loc or 'body'} {reason}"
        return JSONResponse(
            status_code=400, content=_body(int(ErrorCode.BAD_REQUEST), message)
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("未捕获异常：%s", exc)
        return JSONResponse(
            status_code=500,
            content=_body(int(ErrorCode.INTERNAL), "服务内部错误，请查看 logs/backend.log"),
        )
