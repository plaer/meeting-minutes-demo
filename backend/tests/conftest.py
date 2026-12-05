"""pytest 公共夹具。

两个硬约束：
1. **在 import app 之前改环境变量**：`settings` 是模块级单例，晚一步就会被 .env 覆盖；
2. **测试库独立**：落在 `tests/.tmp/test.db`，不碰演示用的 `backend/peixun.db`。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

_TMP_DIR = Path(__file__).resolve().parent / ".tmp"
_TMP_DIR.mkdir(parents=True, exist_ok=True)
_DB_FILE = _TMP_DIR / "test.db"
for suffix in ("", "-wal", "-shm"):
    candidate = Path(str(_DB_FILE) + suffix)
    if candidate.exists():
        candidate.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{_DB_FILE.as_posix()}"
os.environ["LLM_PROVIDER"] = "mock"          # 离线夹具，测试不烧 token
os.environ["ASR_PROVIDER"] = "mock"          # 转写用固定样例，不依赖本机语音识别器
os.environ["DB_ECHO"] = "false"

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def client():
    """带 lifespan 的测试客户端：启动时会建表并灌 T1 / T2 演示数据。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def create_meeting(client):
    """按用例样本建一场会议，返回会议 id。"""

    def _create(case: dict) -> str:
        payload = {
            "title": case["title"],
            "held_at": case["held_at"],
            "participants": case["participants"],
            "transcript": case["transcript"],
        }
        response = client.post("/api/v1/meetings", json=payload)
        assert response.status_code == 201, response.text
        return response.json()["data"]["id"]

    return _create


@pytest.fixture(scope="session")
def extract(client, create_meeting):
    """建会议 + 抽取，返回 (会议 id, 纪要 dict)。同一用例只抽一次。"""

    def _extract(case: dict) -> tuple[str, dict]:
        meeting_id = create_meeting(case)
        response = client.post(f"/api/v1/meetings/{meeting_id}/extract", json={"force": True})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["code"] == 0, body
        return meeting_id, body["data"]

    return _extract
