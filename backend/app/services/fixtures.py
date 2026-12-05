"""离线夹具：把真实模型的响应按原文哈希存下来。

用途有两个，都很实际：
- 单元测试不烧 token、结果可复现（官方要求"稳定、可复现"）；
- 答辩现场断网时，把 `LLM_PROVIDER` 切成 mock 也能完整演示。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.core.config import settings


def content_key(content: str) -> str:
    normalized = "\n".join(line.strip() for line in content.strip().splitlines())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def path_for(content: str) -> Path:
    return settings.fixture_path / f"{content_key(content)}.json"


def load(content: str) -> dict | None:
    path = path_for(content)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save(content: str, data: dict, *, meta: dict | None = None) -> Path:
    path = path_for(content)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"meta": meta or {}, "result": data}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_result(content: str) -> dict | None:
    payload = load(content)
    return payload.get("result") if payload else None
