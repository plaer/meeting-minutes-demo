"""统一日志配置。

所有日志（业务 + 访问 + 错误）只写 `logs/backend.log` 一个文件；
`run.py --console` 或终端交互式运行时，额外回显到控制台。
"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# backend/app/core/logging.py -> parents[2] = backend/
_BACKEND_DIR = Path(__file__).resolve().parents[2]
LOG_FILE = _BACKEND_DIR.parent / "logs" / "backend.log"

_FORMAT = "%(asctime)s | %(levelname)-5s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_MAX_BYTES = 5 * 1024 * 1024
_BACKUP_COUNT = 3


def _build_formatter() -> logging.Formatter:
    return logging.Formatter(_FORMAT, _DATE_FORMAT)


def setup_logging(console: bool = False, level: int = logging.INFO) -> None:
    """挂上文件处理器（按 5MB 轮转，保留 3 份），必要时再挂一个控制台处理器。

    重复调用是安全的：已存在的同类处理器不会重复添加。
    """
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)

    has_file_handler = any(isinstance(h, RotatingFileHandler) for h in root.handlers)
    if not has_file_handler:
        file_handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=_MAX_BYTES,
            backupCount=_BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(_build_formatter())
        root.addHandler(file_handler)

    has_console_handler = any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
        for h in root.handlers
    )
    if console and not has_console_handler:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(_build_formatter())
        root.addHandler(console_handler)


def uvicorn_log_config() -> dict:
    """给 uvicorn 用的 log_config：同样落到 logs/backend.log。"""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {"format": _FORMAT, "datefmt": _DATE_FORMAT},
            "access": {"format": _FORMAT, "datefmt": _DATE_FORMAT},
        },
        "handlers": {
            "default": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": str(LOG_FILE),
                "maxBytes": _MAX_BYTES,
                "backupCount": _BACKUP_COUNT,
                "encoding": "utf-8",
                "formatter": "default",
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.access": {"handlers": ["default"], "level": "INFO", "propagate": False},
        },
    }
