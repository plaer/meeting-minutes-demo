"""导出：Markdown / JSON / Word / Excel。

Markdown 和 JSON 走文本；Word / Excel 是真二进制文件，用 base64 放在
`content` 里返回，由前端还原成 Blob 下载。同一份内容不落临时文件，
后端只顺手在 exports/ 留一份方便演示核对。
"""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime
from pathlib import Path

from app.core.config import settings


_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')


def _safe_name(title: str) -> str:
    return _UNSAFE.sub("-", title).strip("-")[:60] or "会议纪要"


def _format_evidence(item: dict) -> str:
    quote = (item.get("evidence") or {}).get("quote") or ""
    return f"\n   > 原文：{quote}" if quote else ""


def _cell(value: str) -> str:
    """Markdown 表格单元格：竖线会截断列，换行会截断行，必须先转义。"""
    return (value or "").replace("|", "｜").replace("\r\n", "<br>").replace("\n", "<br>")


def _format_owner(item: dict) -> str:
    owner = item.get("owner") or ""
    status = item.get("owner_status") or ""
    if not owner:
        return f"（{status or '未提及'}）"
    return f"{owner}（{status}）" if status and status != "明确" else owner


def _format_due(item: dict) -> str:
    due = item.get("due") or ""
    status = item.get("due_status") or ""
    if not due:
        return f"（{status or '未提及'}）"
    notes = []
    if item.get("due_estimated") and item.get("due_date"):
        notes.append(f"推算 {item['due_date']}")
    if status and status != "明确":
        notes.append(status)          # 「一会儿」「下周」这类必须让读导出文件的人也看见
    return f"{due}（{'，'.join(notes)}）" if notes else due


def _format_confidence(item: dict) -> str:
    value = item.get("confidence")
    if value is None:
        return "-"
    return f"{int(round(float(value) * 100))}%"


def _format_review(item: dict) -> str:
    return "已复核" if item.get("review_status") == "reviewed" else "待复核"


def to_markdown(meeting: dict, minutes: dict) -> str:
    lines: list[str] = [
        f"# {meeting['title']} · 会议纪要",
        "",
        f"- 会议时间：{meeting['date']} {meeting.get('start_time') or ''}",
        f"- 地点：{meeting.get('location') or '未记录'}",
        f"- 参会人：{'、'.join(p['name'] for p in meeting.get('participants', [])) or '未记录'}",
        f"- 生成方式：{minutes.get('model_name') or '手动录入'} / {minutes.get('prompt_version') or '-'}",
        f"- 版本：v{minutes.get('revision_no', 0)}",
        "",
        "## 会议摘要",
        "",
        minutes.get("summary") or "（无摘要）",
        "",
        "## 已确定结论",
        "",
    ]

    decisions = minutes.get("decisions") or []
    if decisions:
        for index, item in enumerate(decisions, start=1):
            lines.append(f"{index}. {item['text']}")
            if item.get("evidence", {}).get("quote"):
                lines.append(f"   > 原文：{item['evidence']['quote']}")
            if item.get("note"):
                lines.append(f"   - 备注：{item['note']}")
    else:
        lines.append("（本次会议没有提取到已确定的结论）")

    lines.extend(["", "## 待确认议题", ""])
    issues = minutes.get("open_issues") or []
    if issues:
        for index, item in enumerate(issues, start=1):
            lines.append(f"{index}. {item['text']}")
            if item.get("evidence", {}).get("quote"):
                lines.append(f"   > 原文：{item['evidence']['quote']}")
            if item.get("note"):
                lines.append(f"   - 备注：{item['note']}")
    else:
        lines.append("（无待确认议题）")

    lines.extend(["", "## 行动项", ""])
    actions = minutes.get("action_items") or []
    if actions:
        lines.append("| # | 任务 | 负责人 | 截止时间 | 置信度 | 复核 | 状态 | 原文依据 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for index, item in enumerate(actions, start=1):
            quote = (item.get("evidence", {}) or {}).get("quote", "")
            lines.append(
                f"| {index} | {_cell(item['text'])} | {_cell(_format_owner(item))} | "
                f"{_cell(_format_due(item))} | {_cell(_format_confidence(item))} | "
                f"{_cell(_format_review(item))} | {'已完成' if item.get('done') else '待办'} | "
                f"{_cell(quote)} |"
            )
    else:
        lines.append("（本次会议没有提取到行动项）")

    warnings = minutes.get("warnings") or []
    if warnings:
        lines.extend(["", "## 自动校验提示", ""])
        lines.extend(f"- {warning}" for warning in warnings)

    lines.extend([
        "",
        "---",
        f"导出时间：{datetime.now():%Y-%m-%d %H:%M}",
        "本文件由会议纪要助手生成，负责人 / 截止时间标注「未提及」「待确认」的条目需人工补齐。",
        "",
    ])
    return "\n".join(lines)


def to_json(meeting: dict, minutes: dict) -> str:
    return json.dumps(
        {"meeting": meeting, "minutes": minutes, "exported_at": datetime.now().isoformat()},
        ensure_ascii=False,
        indent=2,
    )


def _meta_lines(meeting: dict, minutes: dict) -> list[str]:
    return [
        f"会议时间：{meeting['date']} {meeting.get('start_time') or ''}".strip(),
        f"地点：{meeting.get('location') or '未记录'}",
        f"参会人：{'、'.join(p['name'] for p in meeting.get('participants', [])) or '未记录'}",
        f"生成方式：{minutes.get('model_name') or '手动录入'} / {minutes.get('prompt_version') or '-'}",
        f"版本：v{minutes.get('revision_no', 0)}",
    ]


def to_docx(meeting: dict, minutes: dict) -> bytes:
    """生成可编辑的 Word 纪要；三态标注和原文依据一起写进去。"""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(10.5)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    doc.add_heading(f"{meeting['title']} · 会议纪要", level=0)
    for line in _meta_lines(meeting, minutes):
        doc.add_paragraph(line)

    doc.add_heading("会议摘要", level=1)
    doc.add_paragraph(minutes.get("summary") or "（无摘要）")

    for title, key in (("已确定结论", "decisions"), ("待确认议题", "open_issues")):
        doc.add_heading(title, level=1)
        items = minutes.get(key) or []
        if not items:
            doc.add_paragraph("（无）")
            continue
        for index, item in enumerate(items, start=1):
            doc.add_paragraph(f"{index}. {item.get('text') or ''}")
            quote = (item.get("evidence") or {}).get("quote") or ""
            if quote:
                paragraph = doc.add_paragraph(f"原文：{quote}")
                paragraph.paragraph_format.left_indent = Pt(18)
            if item.get("note"):
                paragraph = doc.add_paragraph(f"备注：{item['note']}")
                paragraph.paragraph_format.left_indent = Pt(18)

    doc.add_heading("行动项", level=1)
    actions = minutes.get("action_items") or []
    if actions:
        table = doc.add_table(rows=1, cols=8)
        table.style = "Table Grid"
        headers = ["#", "任务", "负责人", "截止时间", "置信度", "复核", "状态", "原文依据"]
        for index, text in enumerate(headers):
            table.rows[0].cells[index].text = text
        for index, item in enumerate(actions, start=1):
            cells = table.add_row().cells
            cells[0].text = str(index)
            cells[1].text = item.get("text") or ""
            cells[2].text = _format_owner(item)
            cells[3].text = _format_due(item)
            cells[4].text = _format_confidence(item)
            cells[5].text = _format_review(item)
            cells[6].text = "已完成" if item.get("done") else "待办"
            cells[7].text = (item.get("evidence") or {}).get("quote") or ""
    else:
        doc.add_paragraph("（本次会议没有提取到行动项）")

    warnings = minutes.get("warnings") or []
    if warnings:
        doc.add_heading("自动校验提示", level=1)
        for warning in warnings:
            doc.add_paragraph(warning, style="List Bullet")

    doc.add_paragraph("")
    doc.add_paragraph(
        f"导出时间：{datetime.now():%Y-%m-%d %H:%M}｜负责人 / 截止时间标注「未提及」「待确认」的条目需人工补齐。"
    )

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def to_xlsx(meeting: dict, minutes: dict) -> bytes:
    """生成 Excel 纪要：摘要、结论、待确认、行动项各一段，行动项可直接筛选。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "会议纪要"
    for index, width in enumerate([6, 46, 16, 20, 9, 9, 9, 50], start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    title_font = Font(name="微软雅黑", bold=True, size=16)
    section_font = Font(name="微软雅黑", bold=True, size=12, color="1F4E79")
    header_fill = PatternFill("solid", fgColor="D9EAF7")
    wrap = Alignment(wrap_text=True, vertical="top")

    sheet.merge_cells("A1:H1")
    sheet["A1"] = f"{meeting['title']} · 会议纪要"
    sheet["A1"].font = title_font
    sheet["A1"].alignment = Alignment(horizontal="left", vertical="center")

    row = 3
    for line in _meta_lines(meeting, minutes):
        sheet.cell(row=row, column=1, value=line)
        row += 1

    def section(name: str):
        nonlocal row
        row += 1
        sheet.cell(row=row, column=1, value=name).font = section_font
        row += 1

    def item_rows(items: list[dict], with_evidence: bool):
        nonlocal row
        for index, item in enumerate(items, start=1):
            sheet.cell(row=row, column=1, value=index)
            sheet.cell(row=row, column=2, value=item.get("text") or "")
            if with_evidence:
                sheet.cell(row=row, column=3, value=(item.get("evidence") or {}).get("quote") or "")
                sheet.cell(row=row, column=4, value=item.get("note") or "")
            for cell in sheet[row]:
                cell.alignment = wrap
            row += 1

    section("会议摘要")
    sheet.cell(row=row, column=1, value=minutes.get("summary") or "（无摘要）")
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
    sheet.cell(row=row, column=1).alignment = wrap
    row += 1

    section("已确定结论")
    decisions = minutes.get("decisions") or []
    if decisions:
        sheet.cell(row=row, column=1, value="#")
        sheet.cell(row=row, column=2, value="结论")
        sheet.cell(row=row, column=3, value="原文依据")
        sheet.cell(row=row, column=4, value="备注")
        for cell in sheet[row]:
            cell.fill = header_fill
            cell.font = Font(name="微软雅黑", bold=True)
        row += 1
        item_rows(decisions, True)
    else:
        sheet.cell(row=row, column=1, value="（本次会议没有提取到已确定的结论）")
        row += 1

    section("待确认议题")
    issues = minutes.get("open_issues") or []
    if issues:
        sheet.cell(row=row, column=1, value="#")
        sheet.cell(row=row, column=2, value="议题")
        sheet.cell(row=row, column=3, value="原文依据")
        sheet.cell(row=row, column=4, value="备注")
        for cell in sheet[row]:
            cell.fill = header_fill
            cell.font = Font(name="微软雅黑", bold=True)
        row += 1
        item_rows(issues, True)
    else:
        sheet.cell(row=row, column=1, value="（无待确认议题）")
        row += 1

    section("行动项")
    actions = minutes.get("action_items") or []
    if actions:
        headers = ["#", "任务", "负责人", "截止时间", "置信度", "复核", "状态", "原文依据"]
        for index, text in enumerate(headers, start=1):
            cell = sheet.cell(row=row, column=index, value=text)
            cell.fill = header_fill
            cell.font = Font(name="微软雅黑", bold=True)
        row += 1
        for index, item in enumerate(actions, start=1):
            values = [
                index,
                item.get("text") or "",
                _format_owner(item),
                _format_due(item),
                _format_confidence(item),
                _format_review(item),
                "已完成" if item.get("done") else "待办",
                (item.get("evidence") or {}).get("quote") or "",
            ]
            for column, value in enumerate(values, start=1):
                cell = sheet.cell(row=row, column=column, value=value)
                cell.alignment = wrap
            row += 1
    else:
        sheet.cell(row=row, column=1, value="（本次会议没有提取到行动项）")
        row += 1

    warnings = minutes.get("warnings") or []
    if warnings:
        section("自动校验提示")
        for warning in warnings:
            sheet.cell(row=row, column=1, value=f"• {warning}")
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
            row += 1

    row += 1
    sheet.cell(
        row=row,
        column=1,
        value=f"导出时间：{datetime.now():%Y-%m-%d %H:%M}｜未提及 / 待确认的条目需人工补齐。",
    )

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build(meeting: dict, minutes: dict, fmt: str) -> dict:
    """返回 `{filename, content_type, content, encoding}`。"""
    encoding = "utf-8"
    if fmt == "json":
        content = to_json(meeting, minutes)
        content_type = "application/json; charset=utf-8"
        suffix = "json"
    elif fmt == "docx":
        content = base64.b64encode(to_docx(meeting, minutes)).decode("ascii")
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        suffix = "docx"
        encoding = "base64"
    elif fmt == "xlsx":
        content = base64.b64encode(to_xlsx(meeting, minutes)).decode("ascii")
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        suffix = "xlsx"
        encoding = "base64"
    else:
        content = to_markdown(meeting, minutes)
        content_type = "text/markdown; charset=utf-8"
        suffix = "md"

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    filename = f"{_safe_name(meeting['title'])}-纪要-{stamp}.{suffix}"

    # 同时落一份到 exports/，演示时可直接打开文件核对
    try:
        export_path: Path = settings.export_path
        export_path.mkdir(parents=True, exist_ok=True)
        target = export_path / filename
        if encoding == "base64":
            target.write_bytes(base64.b64decode(content))
        else:
            target.write_text(content, encoding="utf-8")
    except OSError:
        pass

    return {
        "filename": filename,
        "content_type": content_type,
        "content": content,
        "encoding": encoding,
    }
