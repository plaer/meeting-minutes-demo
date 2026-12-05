"""FastAPI 应用入口：装配 CORS、trace_id、异常处理、建表与路由。"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.api.v1.router import api_router
from app.core.context import get_trace_id, reset_trace_id, set_trace_id
from app.core.errors import install_error_handlers
from app.db.base import Base
from app.db.session import SessionLocal, describe_database, engine
from app.services.demo_seed import ensure_t2_demo, seed_if_empty

logger = logging.getLogger("app.access")


class ApiGZipMiddleware(GZipMiddleware):
    """接口响应压缩：JSON 收益大，WAV 回放原样透传。

    音频本身几乎压不动，GZip 还会把文件缓冲一遍，既费 CPU 又影响播放器的
    Range 请求；这里只对 `/audio/file` 放行，其余接口照常压缩。
    """

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("path", "").endswith("/audio/file"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """启动时建表、灌演示数据；表结构以 ORM 为准，SQLite 零配置。"""
    import app.models  # noqa: F401  导入即注册所有表

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seeded = seed_if_empty(db)
        t2_added = ensure_t2_demo(db)
    logger.info(
        "数据库就绪：%s | T1 演示数据 %d 场 | T2 增量 %d",
        describe_database(), seeded, t2_added,
    )
    yield


app = FastAPI(
    title="会议纪要与行动项提取助手",
    version="1.0.0",
    description="T1 赛题：结构化抽取 + 原文溯源 + 人工修正 + 持久化导出",
    lifespan=lifespan,
)

# 开发期前端走 Vite 代理；这里兜住「局域网直连」的场景
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1|(?:\d{1,3}\.){3}\d{1,3})(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-Id"],
)

# 会议原文、纪要、项目详情都是长 JSON，gzip 后体积通常只剩一两成；
# 小于 1KB 的响应不压缩，省掉无意义的头部开销。
app.add_middleware(ApiGZipMiddleware, minimum_size=1024)

install_error_handlers(app)
app.include_router(api_router, prefix="/api/v1")


@app.middleware("http")
async def trace_middleware(request, call_next):
    """生成或透传 trace_id，并把访问日志写进统一日志文件。"""
    trace_id = request.headers.get("X-Trace-Id") or uuid4().hex
    token = set_trace_id(trace_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:  # noqa: BLE001  记录完整堆栈后交给上层
        cost = (time.perf_counter() - started) * 1000
        logger.exception(
            "%s %s -> 500 (%.1fms) trace_id=%s",
            request.method, request.url.path, cost, trace_id,
        )
        raise
    else:
        cost = (time.perf_counter() - started) * 1000
        response.headers["X-Trace-Id"] = trace_id
        logger.info(
            "%s %s -> %d (%.1fms) trace_id=%s",
            request.method, request.url.path, response.status_code, cost, trace_id,
        )
        return response
    finally:
        reset_trace_id(token)


@app.get("/health", tags=["system"], summary="健康检查")
def health() -> dict:
    """存活探针：顺带报告数据库是否可读写。"""
    from sqlalchemy import func, select

    from app.models.meeting import Meeting

    db_ok = True
    meetings = 0
    try:
        with SessionLocal() as db:
            meetings = db.scalar(select(func.count()).select_from(Meeting)) or 0
    except Exception:  # noqa: BLE001  健康检查本身不能抛
        db_ok = False

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "status": "healthy" if db_ok else "degraded",
            "version": app.version,
            "database": describe_database(),
            "db_ok": db_ok,
            "meetings": meetings,
        },
        "trace_id": get_trace_id(),
    }
