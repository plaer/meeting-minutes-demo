"""行动项去重：模型把一件事拆成两条时，合并成一条更完整的。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.minutes import FieldStatus, ItemType, TraceStatus
from app.services.llm.extractor import _dedupe_actions


def _action(text: str, owner: str = "王文浩", position: int = 0) -> dict:
    return {
        "id": f"m-99-a{position + 1:02d}",
        "meeting_id": "m-99",
        "item_type": ItemType.ACTION,
        "text": text,
        "owner": owner,
        "owner_status": FieldStatus.CONFIRMED if owner else FieldStatus.ABSENT,
        "due": "",
        "due_date": "",
        "due_status": FieldStatus.ABSENT,
        "due_estimated": False,
        "done": False,
        "evidence_quote": f"王文浩：{text}",
        "evidence_start": 0,
        "evidence_end": len(text),
        "trace_status": TraceStatus.EXACT,
        "note": "",
        "position": position,
    }


def test_same_owner_similar_text_is_merged():
    """「搭建详情页框架」是「搭建首页和详情页框架」的子集，应合并并保留更全的那条。"""
    items = [
        _action("搭建首页和详情页框架", position=0),
        _action("搭建详情页框架", position=1),
        _action("提供一版接口字段定义", owner="林舟", position=2),
    ]

    merged = _dedupe_actions(items)

    assert len(merged) == 2
    assert merged[0]["text"] == "搭建首页和详情页框架"
    assert [item["position"] for item in merged] == [0, 2]


def test_different_owner_or_different_work_is_kept():
    """换人、或者本来就不是一件事，都不能合并。"""
    items = [
        _action("写演示脚本第一版", owner="林舟", position=0),
        _action("写演示脚本第一版", owner="赵沐", position=1),
        _action("录制演示录屏", owner="林舟", position=2),
    ]

    merged = _dedupe_actions(items)

    assert len(merged) == 3
