"""摘要质量控制：事实校验、缺项补齐、分块合并、兜底。

摘要没有 evidence 字段，最容易出现「读着顺但原文没说过」；
这组用例锁的是确定性规则，不依赖模型当时怎么发挥。
"""

from __future__ import annotations

from app.services import summary_service


def _item(kind: str, text: str, **extra) -> dict:
    base = {
        "item_type": kind,
        "text": text,
        "owner": "",
        "owner_status": "未提及",
        "due_status": "未提及",
        "due_date": "",
        "note": "",
    }
    base.update(extra)
    return base


def test_summary_budget_scales_with_transcript_length():
    """摘要字数按原文长度浮动：短会 150 字，长会放宽，但仍有上限。"""
    assert summary_service.char_budget("短会" * 100) == summary_service.MIN_SUMMARY_CHARS
    long_budget = summary_service.char_budget("会" * 1600)
    assert summary_service.MIN_SUMMARY_CHARS < long_budget <= 400
    assert summary_service.char_budget("会" * 10000) == summary_service.MAX_SUMMARY_CHARS
    assert summary_service.char_budget("会" * 1600, 20) > long_budget


def test_long_summary_is_not_trimmed_to_150():
    """长会议的摘要不该被 150 字硬截断，能装下更多结论。"""
    content = "会" * 1600
    clauses = ["本次会议确定分享会按原计划推进并保留现有场地安排"] * 8
    summary, _ = summary_service.compose(
        "；".join(clauses),
        [],
        content=content,
        participants=[],
    )
    assert len(summary) > 150
    assert len(summary) <= summary_service.char_budget(content)


def test_factless_clause_is_removed():
    """摘要里编出来的数字 / 日期，在原文和条目里都找不到 → 删掉那一句并告警。"""
    content = "周老师：这周五前把接口清单补完，下周开始接模型。"
    items = [_item("action", "补接口清单", owner="", due="这周五")]
    summary, warnings = summary_service.compose(
        "会议确定周五前补接口清单；预算 50 万元由训练营承担，11月30日到位。",
        items,
        content=content,
        participants=["周老师"],
    )
    # 有依据的那句留下，编造的两句都该被剔除
    assert "接口清单" in summary
    assert "50" not in summary and "预算" not in summary
    assert "11月30日" not in summary
    assert any("找不到依据" in warning for warning in warnings)


def test_summary_missing_decision_gets_appended():
    """摘要漏了某条已定结论 → 补一句「另：…」，保证摘要覆盖全部结论。"""
    content = "周老师：接口回归测试由李思远下周三前完成。林舟：错误码清单本周给。"
    items = [
        _item("decision", "接口回归测试由李思远下周三前完成"),
        _item("decision", "错误码清单本周给"),
    ]
    summary, warnings = summary_service.compose(
        "会议讨论了数据标注规范。",
        items,
        content=content,
        participants=["周老师", "李思远", "林舟"],
    )
    assert "另：" in summary
    assert "接口回归测试" in summary or "错误码清单" in summary
    # 长度上限内补完，不该触发「补不进去」的告警
    assert not any("上限" in warning for warning in warnings)


def test_empty_summary_falls_back_to_items():
    """模型没给摘要时，用条目拼一份，三部分都要在，句句能对回原文。"""
    items = [
        _item("decision", "规范冻结在 V2.1"),
        _item("decision", "本期不开新分支"),
        _item("open_issue", "标注平台版本字段是否新增"),
        _item("action", "写回归测试清单"),
        _item("action", "巡检历史数据"),
    ]
    summary, warnings = summary_service.compose(
        "", items, content="", participants=[]
    )
    assert "已确定 2 项" in summary
    assert "待确认 1 项" in summary
    assert "行动项 2 项" in summary
    assert "待补" in summary
    assert any("没有给出摘要" in warning for warning in warnings)


def test_chunk_summaries_are_merged_not_dropped():
    """长会议：两段摘要都要保留要点，而不是只留最长的一段。"""
    merged = summary_service.merge_chunk_summaries(
        [
            "先过接口文档；确定周五交付清单",
            "模型抽取下周接入；错误码要单独成表",
        ]
    )
    assert "周五交付" in merged
    assert "下周接入" in merged
    assert "错误码" in merged


def test_count_numbers_matching_items_are_allowed():
    """「3 条结论」这种数量词，只要是本场实际条数，就不该被当成编造删掉。"""
    items = [_item("decision", f"第{i}条结论") for i in range(3)]
    summary, warnings = summary_service.compose(
        "本次形成 3 条结论；另有一条议题待确认。",
        items,
        content="第0条结论。第1条结论。第2条结论。",
        participants=[],
    )
    assert "3 条结论" in summary
    assert not any("找不到依据" in warning for warning in warnings)

def test_chinese_count_matches_digit_in_source():
    """摘要写「3 条」、原文写「三条」，属于同一事实，不该被当成编造删掉。"""
    content = "周老师：这期只做三条链路，其余排到二期。"
    items = [_item("decision", "这期只做三条链路", note="其余排到二期")]
    summary, warnings = summary_service.compose(
        "本期先做 3 条链路，其余排到二期。",
        items,
        content=content,
        participants=["周老师"],
    )
    assert "3 条链路" in summary
    assert not any("找不到依据" in warning for warning in warnings)


def test_item_counts_are_restored_after_clause_removed():
    """编造的那句删掉后，摘要不能只剩结论：待确认 / 行动项数量要补回来。"""
    content = "周老师：接口清单周五前补完。林舟：错误码清单本周给。"
    items = [
        _item("decision", "接口清单周五前补完"),
        _item("open_issue", "错误码清单给不给前端"),
        _item("action", "补接口清单", due="这周五", due_status="明确"),
        _item("action", "整理错误码清单", due_status="明确"),
    ]
    summary, warnings = summary_service.compose(
        "会议确定周五前补接口清单；预算 50 万元由训练营承担。",
        items,
        content=content,
        participants=["周老师", "林舟"],
    )
    assert "预算" not in summary
    assert "待确认 1 项" in summary
    assert "行动项 2 项" in summary
