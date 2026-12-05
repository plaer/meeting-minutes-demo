"""导出格式：三态标注必须跟着值一起出现在 Markdown 里，否则导出文件会「看起来像拍脑袋」。"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.services.export_service import _format_due, _format_owner, build


def test_vague_due_keeps_original_and_marks_pending():
    item = {"due": "一会儿", "due_date": "", "due_status": "待确认", "due_estimated": False}
    assert _format_due(item) == "一会儿（待确认）"


def test_estimated_due_shows_computed_date():
    item = {"due": "下周三之前", "due_date": "2026-11-25", "due_status": "明确", "due_estimated": True}
    assert _format_due(item) == "下周三之前（推算 2026-11-25）"


def test_absent_owner_and_due_are_explicit():
    assert _format_owner({"owner": "", "owner_status": "未提及"}) == "（未提及）"
    assert _format_due({"due": "", "due_status": "未提及"}) == "（未提及）"


MEETING = {
    "title": "测试会议",
    "date": "2026-12-11",
    "start_time": "14:00",
    "location": "教二楼301",
    "participants": [{"name": "张三"}],
}

MINUTES = {
    "summary": "本次会议确认了分享会时间，并拆出三项行动项。",
    "model_name": "deepseek-v4.1-flash-1017",
    "prompt_version": "t1-v8",
    "revision_no": 2,
    "decisions": [
        {"text": "分享会定在 12 月 11 日", "evidence": {"quote": "十二月十一日下午两点"}, "note": ""}
    ],
    "open_issues": [
        {"text": "签到流程由谁负责", "evidence": {"quote": "签到还没排"}, "note": ""}
    ],
    "action_items": [
        {
            "text": "整理登记表和借还流程",
            "owner": "赵沐",
            "owner_status": "明确",
            "due": "12/15 前",
            "due_status": "明确",
            "due_date": "2026-12-15",
            "due_estimated": False,
            "done": False,
            "evidence": {"quote": "赵沐 12 月 15 日前整理"},
            "note": "",
        }
    ],
    "warnings": [],
}


def test_docx_export_is_a_real_word_file(tmp_path, monkeypatch):
    from docx import Document

    monkeypatch.setattr(settings, "export_dir", str(tmp_path))
    result = build(MEETING, MINUTES, "docx")
    assert result["encoding"] == "base64"
    assert result["filename"].endswith(".docx")

    raw = base64.b64decode(result["content"])
    assert raw[:2] == b"PK"
    document = Document(io.BytesIO(raw))
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "测试会议 · 会议纪要" in text
    assert "分享会定在 12 月 11 日" in text
    assert [cell.text for cell in document.tables[0].rows[0].cells][4:6] == ["置信度", "复核"]


def test_xlsx_export_is_a_real_excel_file(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    monkeypatch.setattr(settings, "export_dir", str(tmp_path))
    result = build(MEETING, MINUTES, "xlsx")
    assert result["encoding"] == "base64"
    assert result["filename"].endswith(".xlsx")

    raw = base64.b64decode(result["content"])
    assert raw[:2] == b"PK"
    workbook = load_workbook(io.BytesIO(raw))
    sheet = workbook["会议纪要"]
    values = [cell.value for row in sheet.iter_rows() for cell in row if cell.value]
    assert "测试会议 · 会议纪要" in values
    assert "整理登记表和借还流程" in values
    assert "置信度" in values and "复核" in values
