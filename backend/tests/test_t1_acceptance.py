"""T1 验收：10 条可复现用例。

跑法（在 backend 目录）：
    .\\.venv\\Scripts\\python.exe -m pytest tests -q

前置：`tests/fixtures/*.json` 已由 `scripts/record_fixtures.py` 录制；
`conftest.py` 把 provider 锁到 mock，所以这里**不花钱、不联网、结果稳定**。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.models.minutes import FieldStatus, TraceStatus
from cases import by_key


def _minutes(client: TestClient, meeting_id: str) -> dict:
    response = client.get(f"/api/v1/meetings/{meeting_id}/minutes")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"] == 0, body
    return body["data"]


def _all_items(minutes: dict) -> list[dict]:
    return minutes["decisions"] + minutes["open_issues"] + minutes["action_items"]


# ---------------------------------------------------------------- 1. 正常抽取

def test_normal_meeting_extracts_all_three_lists(extract):
    """正常会议：三类条目都要有，摘要不能空，负责人/时间要落到具体值。"""
    meeting_id, minutes = extract(by_key("normal"))

    assert minutes["extract_status"] in {"ok", "partial"}
    assert minutes["summary"].strip()
    assert len(minutes["decisions"]) >= 2
    assert len(minutes["open_issues"]) >= 1, "「埋点先记着、等一期后再说」应落进待确认"
    assert len(minutes["action_items"]) == 3

    # 三要素：能定位到人的才算「明确」，并且真的写进了 owner 字段
    for action in minutes["action_items"]:
        assert action["owner"], action["text"]
        assert action["owner_status"] == FieldStatus.CONFIRMED
        assert action["due_status"] in {FieldStatus.CONFIRMED, FieldStatus.PENDING}
        assert action["due_date"] or action["due_status"] != FieldStatus.CONFIRMED

    # 相对时间换算：会议 2026-11-24（周二），「下周三之前」必须是 12-02 而不是 11-25
    env = next(a for a in minutes["action_items"] if "联调环境" in a["text"])
    assert env["due_date"] == "2026-12-02", f"下周偏移错了：{env['due_date']}"

    assert minutes["revision_no"] == 1
    assert minutes["prompt_version"]
    assert minutes["model_name"]


# ---------------------------------------------------------------- 2. 建议不升级为结论

def test_suggestions_are_not_decisions(extract):
    """满场「要不…」「是不是…」「可以考虑…」：一条已定结论都不该有。"""
    _, minutes = extract(by_key("suggestion"))

    assert minutes["decisions"] == [], "建议语气被误判成已拍板结论"
    assert len(minutes["open_issues"]) >= 2
    # 允许模型把「这周先把流程跑一遍」当行动项；负责人只有在原句里本人认领才算数，
    # 从参会名单里挑一个人塞进去必须被 resolve_owner 清掉
    for action in minutes["action_items"]:
        if action["owner_status"] == FieldStatus.CONFIRMED:
            quote = action["evidence"]["quote"]
            assert action["owner"] in quote, f"负责人不是原句里认领的：{action['owner']} / {quote}"
        else:
            assert action["owner"] == ""


# ---------------------------------------------------------------- 3/4. 缺要素不脑补

def test_missing_owner_is_marked_not_mentioned(extract):
    """全程没人认领：owner 留空 + 未提及，绝不能从发言人里凑一个。"""
    _, minutes = extract(by_key("missing_owner"))

    assert len(minutes["action_items"]) == 3
    for action in minutes["action_items"]:
        assert action["owner"] == ""
        assert action["owner_status"] == FieldStatus.ABSENT
    # 时间这次是给了的，不应该被一起标成未提及
    assert any(a["due_status"] == FieldStatus.CONFIRMED for a in minutes["action_items"])


def test_missing_due_is_marked_not_mentioned(extract):
    """只认领任务、不说时间：due 留空 + 未提及，不能编「下周」。"""
    _, minutes = extract(by_key("missing_due"))

    assert len(minutes["action_items"]) == 3
    for action in minutes["action_items"]:
        assert action["due"] == ""
        assert action["due_date"] == ""
        assert action["due_status"] == FieldStatus.ABSENT
        assert action["owner_status"] == FieldStatus.CONFIRMED


# ---------------------------------------------------------------- 5. 没有待办就别凑

def test_pure_discussion_has_no_action_items(extract):
    """纯复盘、不安排任务：行动项必须为空，而不是硬凑一条。"""
    _, minutes = extract(by_key("no_todo"))

    assert minutes["action_items"] == []
    assert len(minutes["open_issues"]) >= 1


# ---------------------------------------------------------------- 6. 溯源偏移

def test_evidence_offsets_point_to_real_text(client, extract):
    """evidence 的 start/end 必须是原文真实切片（UTF-16 码元，前端可直接 slice）。"""
    meeting_id, minutes = extract(by_key("normal"))
    transcript = client.get(f"/api/v1/meetings/{meeting_id}").json()["data"]["transcript"]

    traced = [item for item in _all_items(minutes) if item["evidence"]["status"] != TraceStatus.UNRESOLVED]
    assert traced, "所有条目都没有溯源，等于没做这件事"

    for item in traced:
        evidence = item["evidence"]
        assert evidence["quote"], item["text"]
        assert 0 <= evidence["start"] < evidence["end"] <= len(transcript)
        assert transcript[evidence["start"]:evidence["end"]] == evidence["quote"], (
            f"偏移错位：{item['id']} {evidence}"
        )


# ---------------------------------------------------------------- 7/8/9. 输入护栏

def test_blank_transcript_returns_40002(client):
    """全是空白：40002 TEXT_EMPTY，且给出可读文案。"""
    response = client.post(
        "/api/v1/meetings",
        json={"title": "空会议", "held_at": "2026-11-27T10:00:00", "participants": [], "transcript": "   "},
    )
    assert response.status_code == 400, response.text
    body = response.json()
    assert body["code"] == 40002
    assert body["message"]


def test_too_short_transcript_returns_40003(client, create_meeting):
    """低于 50 字：不浪费模型调用，直接 40003。"""
    case = {
        "title": "太短的会",
        "held_at": "2026-11-27T10:00:00",
        "participants": [],
        "transcript": "周老师：今天简单碰一下，先这样。",
    }
    meeting_id = create_meeting(case)
    response = client.post(f"/api/v1/meetings/{meeting_id}/extract", json={"force": True})
    assert response.status_code == 400, response.text
    assert response.json()["code"] == 40003


def test_too_long_transcript_returns_40004(client, create_meeting):
    """超过 10 万字：40004，HTTP 413。"""
    case = {
        "title": "超长会议",
        "held_at": "2026-11-27T10:00:00",
        "participants": [],
        "transcript": "字" * 100_001,
    }
    meeting_id = create_meeting(case)
    response = client.post(f"/api/v1/meetings/{meeting_id}/extract", json={"force": True})
    assert response.status_code == 413, response.text
    assert response.json()["code"] == 40004


# ---------------------------------------------------------------- 10. 人工闭环

def test_edit_persists_across_restart_and_exports(client, extract):
    """改完能落库、留痕、导出——这是「可交付」和「跑个 demo」的分界。"""
    meeting_id, minutes = extract(by_key("missing_owner"))
    item = minutes["action_items"][0]
    revision_before = minutes["revision_no"]

    response = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{item['id']}",
        json={
            "owner": "李思远",
            "text": item["text"] + "（人工补录负责人）",
            "revision_no": revision_before,
        },
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["revision_no"] == revision_before + 1

    patched = next(i for i in updated["action_items"] if i["id"] == item["id"])
    assert patched["owner"] == "李思远"
    assert patched["owner_status"] == FieldStatus.CONFIRMED
    assert "人工补录" in patched["text"]

    # 乐观锁：拿旧 revision 再改必须被拦住
    stale = client.patch(
        f"/api/v1/meetings/{meeting_id}/minutes/items/{item['id']}",
        json={"owner": "陈然", "revision_no": revision_before},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == 40901

    # 换个客户端（模拟进程重启）重新读，改动还在
    with TestClient(client.app) as fresh:
        reloaded = _minutes(fresh, meeting_id)
        assert reloaded["revision_no"] == revision_before + 1
        assert next(i for i in reloaded["action_items"] if i["id"] == item["id"])["owner"] == "李思远"

        audit = fresh.get(f"/api/v1/meetings/{meeting_id}/audit").json()["data"]
        assert any(row["action"] == "edit_item" and row["item_id"] == item["id"] for row in audit)

        markdown = fresh.get(f"/api/v1/meetings/{meeting_id}/export", params={"format": "markdown"})
        assert markdown.status_code == 200
        assert "李思远" in markdown.json()["data"]["content"]

        as_json = fresh.get(f"/api/v1/meetings/{meeting_id}/export", params={"format": "json"})
        payload = json.loads(as_json.json()["data"]["content"])
        assert payload["meeting"]["id"] == meeting_id
        assert any(i["id"] == item["id"] for i in payload["minutes"]["action_items"])


@pytest.mark.parametrize("fmt", ["markdown", "json"])
def test_export_requires_extraction(client, fmt):
    """没生成过纪要就导出：明确报错，而不是吐一份空文件。"""
    response = client.post(
        "/api/v1/meetings",
        json={"title": "还没抽取", "held_at": "2026-11-27T10:00:00", "participants": [], "transcript": "周老师：先说这些。"},
    )
    meeting_id = response.json()["data"]["id"]
    exported = client.get(f"/api/v1/meetings/{meeting_id}/export", params={"format": fmt})
    assert exported.status_code == 404, exported.text
    assert exported.json()["code"] == 40402
