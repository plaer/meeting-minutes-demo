"""引擎与会话。SQLite 开外键与 WAL，MySQL 走连接池。"""

from __future__ import annotations

import logging
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger("app.db")

_is_sqlite = settings.database_url.startswith("sqlite")

engine: Engine = create_engine(
    settings.resolved_database_url,
    echo=settings.db_echo,
    future=True,
    pool_pre_ping=True,
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


if _is_sqlite:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：请求结束自动关闭会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def describe_database() -> str:
    """启动日志里打印，方便确认连的到底是哪个库。"""
    if _is_sqlite:
        return f"SQLite {settings.db_path}"
    return settings.database_url.split("@")[-1]
